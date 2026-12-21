"""Offline replay only. Uses a memory sink for all image bytes and synthetic telemetry."""
from base64 import b64encode
from contextlib import ExitStack, redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from zlib import crc32

sys.dont_write_bytecode = True
import receive25 as rx
from receive25 import HERE, ROOT, r, transport

SINK_SHA = "06ba441033592b982b434d032c36922e7fe68acaac8e6b39ef0456e42c3c9d68"
r.read(ROOT / "physical-ui-capacity-01/test_transport.py", SINK_SHA)
with r.paths():
    sys.path[:0] = [str(ROOT / "physical-ui-capacity-01"), str(ROOT / "probe-source")]
    import test_transport
    import receive_diagnostic as gadget
    from receive import BEGIN
    r.need(Path(test_transport.__file__).resolve() == ROOT / "physical-ui-capacity-01/test_transport.py" and
           Path(gadget.__file__).resolve() == ROOT / "probe-source/receive_diagnostic.py", "Wrong test helpers")


class Notice(StringIO):
    flushed = False

    def flush(self):
        super().flush()
        self.flushed = True


class Replay:
    def __init__(self, data, log, marker):
        self.rx = BytesIO(data)
        self.tx = BytesIO()
        self.log = log
        self.marker = marker

    def read(self, n):
        if not self.log.flushed or self.log.getvalue() != self.marker + "\n":
            raise AssertionError("No flushed STAGED before first display read")
        chunk = self.rx.read(n)
        if not chunk:
            raise OSError("End of synthetic wire")
        return chunk

    def write(self, data):
        return self.tx.write(data)


def telemetry():
    prefix = b"BRDISPLAY/2 BEGIN kernel=25\nBRDISPLAY/2 STATE outcome=applied-stable\nBRDISPLAY/2 CONTINUE\n"
    phase = BEGIN + b"BRCAD/1 ENFORCING from_ns=90000000\n"
    for i in range(0, 128, 8):
        times = [str(100000000 + j * 50000000).encode() for j in range(i, i+8)]
        phase += f"BRCAD/1 S {i} ".encode() + b" ".join(times) + b"\n"
    phase += b"BRCAD/1 END reason=full count=128\nBRBLIT/1 128 6450000000" + b" 3700000,1"*128 + b"\n"
    labels = [103, *range(1, 103), *range(62, 87)]
    movie = b"BRMOVIE/1 128 6450000000 " + b" ".join(str(i).encode() for i in labels) + b"\n"
    raw = struct.pack("<IIQ", 0x31504342, 128, 6450000000)
    for i in range(128):
        raw += struct.pack("<QIIIBB", 99999000+i*50000000, 255, 1+i%12, 900, i%8, int(i == 9))
    cpu = b"BRCPU/1 128 6450000000 " + b64encode(raw) + f" {crc32(raw):08x}\n".encode()
    return prefix, phase, movie, cpu


def run():
    # Keep this test independent of any valid live run directory or package.
    r.need("serial" not in sys.modules, "This test must run offline in a fresh Python process")
    before = sys.path[:]
    compiled, selected = rx.profile25()
    negative = []

    def reject(name, func, *args):
        try:
            func(*args)
        except (ValueError, RuntimeError, FileExistsError):
            negative.append(name)
        else:
            raise AssertionError("Accepted " + name)

    # Test only the static metadata contract. No image or deployable record is made.
    build = dict(candidate_sha256="1"*64, kernel_build=25, kernel_sha256=r.IMAGE_SHA, trial=r.PROFILE.trial,
                 init_sha256=r.ELF25, candidate_size_bytes=r.pack.PARTITION_SIZE, retained_image=True,
                 stock_avb_properties_verified=True, ramdisk_round_trip=True, dt_preserved=True,
                 protected_header_matches_requested=True, oem_signature=False, physical_execution_verified=False)
    build_sha = sha256(json.dumps(build).encode()).hexdigest()
    summary = dict(arm="ui-25", candidate_sha256=build["candidate_sha256"], kernel_sha256=r.IMAGE_SHA,
                   policy_sha256=compiled["policy_sha256"], build_sha256=build_sha,
                   compile_receipt_sha256=r.COMPILE25, volume_manifest_sha256=r.MANIFEST25,
                   manifest="physical-ui-candidate-25/launcher-01/manifest.json")
    rx._check_summary(summary, build, build_sha, compiled)
    for key in summary:
        reject("summary." + key, rx._check_summary, summary | {key: "wrong"}, build, build_sha, compiled)
    for key, value in dict(kernel_build=22, retained_image=False, fixture_only=True,
                           kernel_sha256="0"*64, init_sha256="0"*64).items():
        reject("build." + key, rx._check_summary, summary, build | {key: value}, build_sha, compiled)
    fake = SimpleNamespace(vid=0x1d6b, pid=0x0104, serial_number=gadget.USB_IDENTITY)
    r.need(gadget.matching_port([fake]) is fake, "Expected matching port")
    for key in ("serial_number", "vid", "pid"):
        other = SimpleNamespace(**(vars(fake) | {key: None}))
        r.need(gadget.matching_port([other]) is None, "Unrelated port accepted")
        negative.append("port." + key)
    reject("ambiguous port", gadget.matching_port, [fake, fake])
    with ExitStack() as stack:
        inputs = transport.base.open_checked(stack, selected)
        for fault in ("wrong_role", "wrong_total"):
            sink = test_transport.LocalSink(selected, fault)
            reject(fault, transport.send_staged_batch, sink, selected, inputs)
            r.need(sink.count == 0, "Unverified volume request received a payload")
        sink = test_transport.LocalSink(selected)
        staged = transport.send_staged_batch(sink, selected, inputs)
        r.need(sink.count == rx.BUNDLE_BYTES and sink.index == 6 and not sink.pending, "Incomplete sink")

    prefix, phase, movie, cpu = telemetry()
    with TemporaryDirectory(dir=HERE, prefix=".replay-") as folder:
        tmp = Path(folder)
        invalid = tmp / "invalid.json"
        invalid.write_bytes(b'{"model":"CPH2205","model":"other"}')
        reject("duplicate JSON key", rx._read_json, invalid)
        (tmp/"preflight.json").write_bytes(r.PREFLIGHT.read_bytes())
        reject("historical preflight", rx.validate25, tmp)
        r.need(not (tmp/"capture").exists(), "Offline validation wrote a capture")
        example = json.loads(r.PREFLIGHT.read_bytes())
        for key, value in dict(model="other", serial="other", normal_boot_completed=0,
                               battery_percent=19, observed_utc="2001").items():
            invalid.write_text(json.dumps(example | {key: value}), encoding="utf-8")
            reject("preflight." + key, r.assets.read_host_preflight, invalid)

        def replay(name, wire, result, receipt=staged):
            log = Notice()
            conn = Replay(wire, log, staged["marker"])
            dest = tmp / name
            with redirect_stdout(log):
                status = rx._record(dest, compiled, selected, build_sha, build["candidate_sha256"],
                                    lambda observe: observe(conn, receipt))
            report = json.loads((dest / "run.json").read_bytes())
            r.need(status == result and report["kernel_build"] == 25 and
                   report["cpu_measurable"] == (result == 0), "Incorrect replay verdict " + name)
            if result:
                negative.append(name)
            return dest, report, conn, log

        full = prefix + phase + movie + cpu
        out, report, conn, notice = replay("valid", full, 0)
        r.need(not conn.rx.read() and conn.tx.getvalue() == b"BRDISPLAY/2 READY\nBRDISPLAY/2 ACK\n",
               "Incomplete display acknowledgement")
        r.need(not report["error"] and report["staged"] and report["known_movie_samples"] == 127 and
               report["valid_cpu_samples"] == 127 and report["phase_measurable"] and report["movie_measurable"],
               "Unexpected valid telemetry")
        decoded = rx.cpu_receive.read_capture(out)
        r.need(decoded["rows"][9]["sample"] is None and len(decoded["rows"]) == 128 and
               json.loads((out/"phases.json").read_bytes())["kernel_build"] == 25, "CPU/phase alignment")
        for name, wire in (("phase", phase), ("movie", movie), ("cpu", cpu)):
            r.need((out / (name+"-wire.bin")).read_bytes() == wire, "Wire bytes changed")
        reject("capture overwrite", replay, "valid", full, 0)
        for kernel in (22, 24, 26):
            _, status, bad, _ = replay("kernel-" + str(kernel),
                                       full.replace(b"kernel=25", f"kernel={kernel}".encode()), 1)
            r.need(not bad.tx.getvalue() and status["error"] == "Expected #25 panel handoff",
                   "Acknowledged wrong kernel")
        _, status, bad, notice = replay("wrong-stage", full, 1, staged | {"mounted": 4})
        r.need(not status["staged"] and not bad.tx.getvalue() and not notice.getvalue(), "Invalid STAGED passed")
        _, status, _, _ = replay("corrupt-cpu", full[:-9]+b"xxxxxxxx\n", 1)
        r.need(status["cpu_status"] == "invalid-or-incomplete", "Invalid CRC accepted")
        _, status, _, _ = replay("disconnect", prefix, 1)
        r.need(not status["measurable"], "Truncation accepted")
        _, status, _, _ = replay("unknown-movie", prefix+phase+
                                b"BRMOVIE/1 128 6450000000"+b" 0"*128+b"\n"+cpu, 1)
        r.need(status["valid_cpu_samples"] == 127 and not status["movie_measurable"],
               "Unknown movie tags misreported as animation")
    r.need(not tmp.exists() and "serial" not in sys.modules and sys.path == before,
           "Replay changed environment or left temporary output")
    return dict(scope="Offline memory replay only", recovery_created=False, live_package_checked=False,
                physical_execution=False, serial_imported=False, sys_path_restored=True, kernel_build=25,
                kernel_sha256=r.IMAGE_SHA, compile_sha256=r.COMPILE25, manifest_sha256=r.MANIFEST25,
                bundle_sha256=rx.BUNDLE_SHA, bundle_bytes=sink.count, volumes_rehashed=len(selected),
                marker_flushed_before_display=True, known_movie_samples=report["known_movie_samples"],
                valid_cpu_samples=report["valid_cpu_samples"], negative_checks=negative,
                hashes={file.name: sha256(file.read_bytes()).hexdigest() for file in
                        (HERE / "receive25.py", HERE / "test_receive25.py")}, sink_sha256=SINK_SHA)


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
