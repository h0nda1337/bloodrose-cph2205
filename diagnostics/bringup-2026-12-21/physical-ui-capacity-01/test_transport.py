"""Offline only. No serial imports, endpoints, USB, phone, network or VM."""
from contextlib import ExitStack
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import ui_volumes as ui

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CONTROL = ROOT / "bootanimation-cpu-pipeline-01/packed-launcher-01"


def check(ok, reason):
    if not ok:
        raise AssertionError(reason)


def sender_module():
    path = ROOT/"kernel14-physical-launcher-01/transport.py"
    ui._pinned(path, "1e43ad6f0fc443311d4729d2e11ffc9435ea50b74cce39d9b8e5229fffbf05a7")
    ui._pinned(ui.BUNDLE/"transport.py", "7dcfaf054a9a5754bac2012dbdafa1d48e07d94458c163708d5a655721dd37a8")
    spec = importlib.util.spec_from_file_location("br_ui_original_sender", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LocalSink:
    """Protocol emulator in memory. Each full image must hash to the expected digest."""
    def __init__(self, selected, fault=""):
        self.volumes = selected
        self.wire = ui.bundle_digest(selected)
        self.total = sum(v.size for v in selected)
        self.index = -1
        self.fault = fault
        self.pending = b""
        self.count = 0

    def read(self, n):
        check(n == 1 and self.pending, "Unexpected read")
        piece, self.pending = self.pending[:1], self.pending[1:]
        return piece

    def want(self):
        v = self.volumes[self.index]
        name = "bootmedia" if self.fault == "wrong_role" else v.name
        self.pending += f"BRVOL/1 WANT {self.index} {name} {v.size} {v.sha}\n".encode()
        self.left = v.size
        self.digest = sha256()

    def write(self, data):
        check(not self.pending and data, "Invalid sequencing")
        if self.index == -1:
            check(data == b"EROVOLUMES\n", "Wrong initial request")
            self.index = 0
            before = self.total + int(self.fault == "wrong_total")
            self.pending = f"BRVOL/1 READY {self.wire} 5 {before}\n".encode()
            self.want()
        elif self.index == 5:
            check(data == f"BRVOL/1 COMMIT {self.wire}\n".encode() and self.count == self.total, "Bad commit")
            self.pending = f"BRVOL/1 STAGED {self.wire} 5 {self.total}\n".encode()
            self.index += 1
        else:
            check(0 < len(data) <= min(128 * 1024, self.left), "Bad chunk size")
            self.left -= len(data)
            self.count += len(data)
            self.digest.update(data)
            if self.left == 0:
                check(self.digest.hexdigest() == self.volumes[self.index].sha, "Payload changed in transfer")
                self.index += 1
                if self.index < 5:
                    self.want()
        return len(data)


def run():
    sender = sender_module()
    check("serial" not in sys.modules, "Unexpected serial module")
    selected = ui.prepare_volumes(ui.GRAPHICS38, ui.GRAPHICS38_SHA)
    record = ui.manifest_for(selected)
    check(record["bundle_bytes"] == 3192381440 and record["bundle_sha256"] ==
          "10b84640e64cd8128140ffaa1ff43be1cc9a23c42a8f2a6472d0a567cb9c0ed1", "VM mismatch")
    negative = []
    def reject(tag, fn, *args):
        try:
            fn(*args)
        except (RuntimeError, ValueError, FileNotFoundError, FileExistsError):
            negative.append(tag)
        else:
            raise AssertionError(tag + " should be rejected")
    with TemporaryDirectory(dir=HERE) as tmp:
        tmp = Path(tmp)
        manifest = tmp/"manifest.json"
        msha = ui.write_manifest(manifest, selected)
        reject("existing manifest", ui.write_manifest, manifest, selected)
        reject("legacy profile", sender.load_manifest, manifest, msha)
        reject("legacy bootmedia input", ui.load_manifest, CONTROL/"manifest.json",
               "b1f2c4e8e0e55ecf571eb93d70a617ad9016d544d143bc592f48d26c321ff78a")
        reject("unsealed manifest", ui.load_manifest, manifest, "0"*64)
        def save(path, contents):
            data = (json.dumps(contents, indent=2) + "\n").encode("ascii")
            path.write_bytes(data)
            return sha256(data).hexdigest()
        compiled = {"manifest_sha256":msha,
                    "provisional_bundle_sha256":record["bundle_sha256"],
                    "provisional_bundle_bytes":record["bundle_bytes"],
                    "pinned_source_sha256":{"volume_pins.h":sha256(ui.pins_header(selected).encode("ascii")).hexdigest()}}
        receipt = tmp/"mock-compile.json"
        rsha = save(receipt, compiled)
        loaded = ui.load_pins(manifest, msha, receipt, rsha)
        check(selected == loaded, "Pinning round-trip failed")
        for k in ("manifest_sha256", "provisional_bundle_sha256", "provisional_bundle_bytes", "pinned_source_sha256"):
            changed = dict(compiled)
            del changed[k]
            reject("receipt " + k, ui.load_pins, manifest, msha, receipt, save(receipt, changed))
        bad = tmp/"negative.json"
        for i,k,value in [(2,"name","bootmedia"),(2,"witness","bootanimation.zip"),(3,"path","../bad.img"),
                          (3,"path","C:/bad.img"),(3,"path","/bad.img"),(3,"path","donor/./bad.img"),
                          (3,"sha256","1"*64),(3,"bytes",False),(0,"path","donor/product_a.img"),
                          (4,"sha256","a"*64),(1,"bytes",4096)]:
            wrong = deepcopy(record)
            wrong["volumes"][i][k] = value
            reject(f"index {i} {k} {str(value)[:13]}", ui.load_manifest, bad, save(bad, wrong))
        wrong = deepcopy(record)
        wrong["volumes"][2:4] = wrong["volumes"][3:1:-1]
        reject("order", ui.load_manifest, bad, save(bad,wrong))
        bad.write_text('{"x":1,"x":1}')
        reject("duplicate keys", ui.load_manifest, bad, sha256(bad.read_bytes()).hexdigest())
        reject("graphics reused product", ui._roles, selected[2].path, selected[2].sha)
        # Real alternative graphics file. Change only slot 3. This test does
        # not approve the older graphics image for the new framework.
        physical = ui.read_verified_json(CONTROL/"manifest.json",
            "b1f2c4e8e0e55ecf571eb93d70a617ad9016d544d143bc592f48d26c321ff78a")["volumes"][3]
        overlay = ui._roles(physical["path"], physical["sha256"])
        check([i for i, (v, w) in enumerate(zip(selected,overlay)) if v != w] == [3], "Unexpected profile delta")
        with overlay[3].path.open("rb") as stream:
            ui.validate_stream(overlay[3],stream)
        alt = tmp/"variant.json"
        tag = ui.write_manifest(alt, overlay)
        check(ui.load_manifest(alt, tag) == overlay and tag != msha, "Graphics variant round-trip")
        reject("stale pins after graphics change", ui.load_pins, alt, tag, receipt, save(receipt, compiled))
        data = tmp/"changed.img"
        data.write_bytes(bytes(4096))
        reject("invalid header", ui.validate_stream, ui.Volume("graphics", data, 4096, sha256(bytes(4096)).hexdigest(),
            "etc/vintf/manifest.xml"), BytesIO(bytes(4096)))
        with selected[3].path.open("rb") as source:
            first = bytearray(source.read(4096))
        expected = ui.Volume("graphics", data, 4096, sha256(first).hexdigest(), "etc/vintf/manifest.xml")
        first[2300] ^= 1
        reject("flipped content", ui.validate_stream, expected, BytesIO(first))
        with ExitStack() as stack:
            inputs = sender.base.open_checked(stack, loaded)
            for bad_reply in ("wrong_role", "wrong_total"):
                reject("simulated " + bad_reply, sender.send_staged_batch, LocalSink(loaded, bad_reply), loaded, inputs)
            sink = LocalSink(loaded)
            result = sender.send_staged_batch(sink, loaded, inputs)
            check(result["staged_bytes"] == sink.count and sink.index == 6 and not sink.pending, "Incomplete simulation")
    check("serial" not in sys.modules, "Serial use forbidden")
    return {"test_only":"In-memory sink, NOT device evidence", "platform":sys.platform,
            "full_image_hash_validation":True, "five_rehashed_on_mock_sink":True,
            "simulated_data_bytes":sink.count, "manifest_sha256":msha, "bundle_sha256":sink.wire,
            "alternate_graphics_only_round_trip": True, "rejections":negative, "test_module_sha256":sha256((HERE/"ui_volumes.py").read_bytes()).hexdigest()}


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
