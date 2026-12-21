"""Package E/F in WSL, then run the Windows sender on a local hashing sink."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "drm-opaque-copy-01"))
from rehearse_opaque import capture, fixture, prepare_run, profile_data, stream, trailer
from physical_report20 import check, check_capture, read_run
from transport import base, bundle_digest, send_staged_batch


def package(tmp):
    old, before, a = fixture(tmp, "opaque-vector", 20)
    new, after, b = fixture(tmp, "opaque-early", 20)
    reference = json.loads((ROOT / "drm-opaque-copy-01/workflow-verification.json").read_bytes())
    assert old == reference["fixture_20"]
    assert old["policy_sha256"] == new["policy_sha256"] and old["kernel_sha256"] == new["kernel_sha256"]
    assert before["inherited_sections"] == after["inherited_sections"] and before["cmdline_delta"] == after["cmdline_delta"]
    assert a.keys() == b.keys() and all(a[name][0] == b[name][0] for name in a)
    delta = sorted(name for name in a if a[name] != b[name])
    assert delta == ["fixtures/self.pin", "init"]
    return {"fixture_E": old, "fixture_F": new, "ramdisk_delta": delta, "verified_by_installer_checks": True}


class HashSink:
    """Emulate only the peer protocol. All five real files pass through the sender."""
    def __init__(self, volumes):
        self.volumes = volumes
        self.digest = bundle_digest(volumes)
        self.total = sum(v.size for v in volumes)
        self.index = -1
        self.received = 0
        self.parts = 0
        self.reply = BytesIO()
        self.tx = BytesIO()

    def read(self, n):
        data = self.reply.read(n)
        if not data:
            raise OSError("Synthetic port exhausted")
        return data

    def want(self):
        v = self.volumes[self.index]
        return f"BRVOL/1 WANT {self.index} {v.name} {v.size} {v.sha}\n"

    def write(self, data):
        if self.index == -1:
            assert data == base.COMMAND
            self.index = 0
            self.remaining = self.volumes[0].size
            self.hash = sha256()
            self.reply = BytesIO((f"BRVOL/1 READY {self.digest} 5 {self.total}\n" + self.want()).encode())
        elif self.index < 5:
            n = min(65537, len(data))
            assert self.remaining >= n
            self.hash.update(data[:n])
            self.remaining -= n
            self.received += n
            self.parts += 1
            if not self.remaining:
                assert self.hash.hexdigest() == self.volumes[self.index].sha
                self.index += 1
                if self.index < 5:
                    self.hash = sha256()
                    self.remaining = self.volumes[self.index].size
                    self.reply = BytesIO(self.want().encode())
            return n
        elif self.index == 5:
            assert data == f"BRVOL/1 COMMIT {self.digest}\n".encode()
            assert self.received == self.total
            self.index += 1
            self.reply = BytesIO(f"BRVOL/1 STAGED {self.digest} 5 {self.total}\n".encode()
                                 + b"BRDISPLAY/2 BEGIN kernel=20\nBRDISPLAY/2 STATE outcome=applied-stable\n"
                                 + b"BRDISPLAY/2 CONTINUE\n" + stream(128, "full") + trailer(128))
        else:
            return self.tx.write(data)
        return len(data)


def transport_test(run):
    before, old = profile_data("opaque-vector")
    after, new = profile_data("opaque-early")
    assert [k for k in old if old[k] != new[k]] == ["bootmedia"]
    assert before["display_report"] == after["display_report"]
    assert before["policy_sha256"] == after["policy_sha256"]
    prior = before["pinned_source_sha256"]
    sources = after["pinned_source_sha256"]
    assert sources.keys() == prior.keys() and [k for k in prior if prior[k] != sources[k]] == ["volume_pins.h"]
    total = after["provisional_bundle_bytes"]
    assert total == 1877209088 and total < 2**31
    folder = prepare_run.profile("opaque-early")[0] / "source"
    assert "VOLUME_BUNDLE_BYTES / 1024 + UINT64_C(1024) * 1024" in (folder / "ram_volumes.h").read_text()
    assert "uint64_t remaining = pin->size" in (folder / "ram_volumes.h").read_text()
    assert "VOLUME_BUNDLE_BYTES + UINT64_C(32) * 1024 * 1024" in (folder / "handoff/ram14/physical_ram14.c").read_text()
    main = (folder / "handoff/ram14/physical_main.h").read_text()
    assert "lab_deadline += 240000;" in main and "deadline.tv_sec += 390;" in main
    proof = {"volume_sha256": new, "changed_volume": "bootmedia", "launcher_source_delta": ["volume_pins.h"],
             "bundle_bytes": total, "delta_bytes": total - before["provisional_bundle_bytes"],
             "minimum_rootfs_available_bytes": total + 32 * 1024**2,
             "minimum_memavailable_kib": total // 1024 + 1024**2,
             "stage_deadline_s": 240, "sender_deadline_s": 200, "supervisor_deadline_s": 390}

    def stage(preflight, volumes, after_staged):
        assert {v.name: v.sha for v in volumes} == new
        link = HashSink(volumes)
        with ExitStack() as stack:
            inputs = base.open_checked(stack, volumes)
            staged = send_staged_batch(link, volumes, inputs)
        assert staged["passed"] and staged["staged_bytes"] == link.received == total
        proof.update(real_bytes_hashed_at_sink=link.received, simulated_partial_writes=link.parts)
        after_staged(link, staged)
        assert link.tx.getvalue() == b"BRDISPLAY/2 READY\nBRDISPLAY/2 ACK\n" and not link.reply.read()
        return staged

    with patch.object(capture, "capture_staged", stage):
        assert prepare_run.collect(run) == 0
    cap = run / "capture"
    result, samples = check_capture(cap, 20, *read_run(cap))
    assert result["timing_source"] == "br_opaque_frame" and len(samples) == 127
    proof["synthetic_paired_intervals"] = len(samples)
    return proof


def regression():
    report = json.loads((ROOT / "drm-opaque-copy-01/physical-e-01.json").read_bytes())
    path = ROOT / report["candidate"]["source"]
    assert check(path, 20)[0] == report["candidate"]
    try:
        check(path, 20, "opaque-early")
    except ValueError as exc:
        assert "Inconsistent physical" in str(exc)
    else:
        raise AssertionError("Accepted E evidence for F")
    return {"existing_E_report_reproduced": True, "E_as_F_rejected": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    output = parser.parse_args().output.resolve()
    if output.parent != HERE or output.exists() or not __debug__:
        parser.error("Choose a fresh output here with assertions enabled")
    with TemporaryDirectory(dir=HERE) as temp:
        tmp = Path(temp)
        if sys.platform == "win32":
            code = ("from pathlib import Path\nimport sys\np=Path(sys.argv[1]).resolve()\n"
                    "sys.path.insert(0,str(p.parent))\nfrom rehearse_early import package,json\n"
                    "print(json.dumps(package(p)))\n")
            proof = json.loads(subprocess.check_output(["wsl", "-d", "BloodRose-Ubuntu-24.04", "--",
                "python3", "-B", "-", tmp.relative_to(Path.cwd()).as_posix()], text=True, input=code))
        else:
            proof = package(tmp)
        proof.update(transport_test(tmp / "opaque-early"))
        proof.update(regression())
    proof.update(host=sys.platform, simulated_transport=True, physical_execution=False)
    with output.open("x") as out:
        json.dump(proof, out, indent=2)
        out.write("\n")
    print(json.dumps(proof, indent=2))
