"""Exercise the #22 sender and receiver locally without a guest or device."""
import base64
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zlib import crc32

from render_cpu_observer import HERE, render
from cpu_receive import (decode_cpu, decode_cpu_phases, read_capture, receive_with_cpu,
                         receive_with_movies, decode_movie_phases, LIMIT)
sys.path.insert(0, str(HERE.parent / "drm-cpu-probe-01"))
import check_cpu


class Replay(BytesIO):
    def read(self, n):
        data = super().read(n)
        if not data:
            raise OSError("synthetic disconnection")
        return data


class TestCPU(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory(dir=HERE)
        cls.addClassCleanup(tmp.cleanup)
        cls.home = Path(tmp.name)
        (cls.home / "observer.h").write_bytes(render())
        subprocess.run(["gcc", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                        "-std=c11", "-O1", "-fsanitize=undefined,address", "-no-pie",
                        "-fno-sanitize-recover=all", "-I", str(cls.home),
                        str(HERE / "test_cpu_send.c"), "-o", "fixture"],
                       cwd=cls.home, env=dict(os.environ, TMPDIR=str(cls.home)), check=True)

    def wire(self, mode):
        return subprocess.check_output([self.home / "fixture", mode], cwd=self.home)

    def replay(self, wire, old=False):
        with TemporaryDirectory(dir=self.home) as tmp:
            root = Path(tmp)
            with (root / "cadence.jsonl").open("x") as out:
                call = receive_with_movies if old else receive_with_cpu
                result = call(Replay(wire), out, root, decode_record=decode_cpu_phases)
            files = {p.name: p.read_bytes() for p in root.iterdir()}
            if not old:
                self.assertEqual(json.loads(files["cpu.json"]), result[2])
                if result[2]["status"] in ("observed", "unavailable"):
                    self.assertEqual(read_capture(root), result[2])
                    (root / "cpu.json").write_bytes(b"{}")
                    with self.assertRaises(ValueError):
                        read_capture(root)
            return result, files

    def test_sizes_and_compatibility(self):
        for case, size in (("full", 128), ("fragment", 128), ("partial", 8), ("two", 2), ("three", 3)):
            with self.subTest(case=case):
                raw = self.wire(case)
                phases, legacy = self.replay(raw, old=True)
                self.assertEqual((phases, legacy), self.replay(raw[:raw.index(b"BRCPU/1 ")], old=True))
                (phase, movie, cpu), files = self.replay(raw)
                self.assertEqual(phases, (phase, movie))
                self.assertEqual(phase["kernel_build"], 22)
                self.assertEqual(phase["phase_source"], "br_opaque_frame")
                self.assertEqual((phase["status"], movie["status"]), ("measured", "observed"))
                for filename, data in legacy.items():
                    self.assertEqual(files[filename], data)
                self.assertEqual(cpu["status"], "observed")
                self.assertEqual(cpu["valid_samples"], size)
                self.assertEqual([r["index"] for r in cpu["rows"]], list(range(size)))
                self.assertEqual(cpu["cpu_wire_sha256"], sha256(files["cpu-wire.bin"]).hexdigest())
                self.assertLess(len(files["cpu-wire.bin"]), LIMIT)
                # Independent reference decoder of the actual kernel ABI.
                packed = base64.b64decode(files["cpu-wire.bin"].split()[3])
                expanded = packed[:16] + b"".join(
                    packed[i:i+22] + b"\0\0" for i in range(16, len(packed), 22))
                expected = check_cpu.decode(expanded.ljust(3088, b"\0"),
                    [row["completion_ns"] for row in movie["rows"]])
                for i, row in enumerate(cpu["rows"]):
                    self.assertEqual(row["sample"], expected[i]["sample"])
                    self.assertEqual(row["sample"]["core"], i % 32)
                    self.assertEqual(row["sample"]["runnable"], 3+i)
                    self.assertEqual(row["sample"]["span_ns"], 500)
                    self.assertEqual(row["completion_ns"], row["sample"]["start_ns"]+1000)

    def test_barrier(self):
        for mode, start, good in (("prior", 1, 7), ("cross", 0, 7)):
            (_, movie, cpu), _ = self.replay(self.wire(mode))
            self.assertEqual(cpu["rows"][0]["index"], start)
            self.assertEqual(cpu["valid_samples"], good)
            self.assertEqual([(r["index"], r["completion_ns"]) for r in movie["rows"]],
                             [(r["index"], r["completion_ns"]) for r in cpu["rows"]])
            if mode == "cross":
                self.assertTrue(cpu["rows"][0]["crosses_barrier"])
                self.assertIsNone(cpu["rows"][0]["sample"])

    def test_exclusions(self):
        (_, _, cpu), _ = self.replay(self.wire("flags"))
        self.assertEqual([r["issues"] for r in cpu["rows"]], [1,2,4,8,16,31,0,0])
        self.assertTrue(all(r["sample"] is None for r in cpu["rows"][:6]))
        self.assertEqual(cpu["valid_samples"], 2)

    def test_no_permission_or_missing_earlier_record(self):
        for mode in ("permissive", "label", "phase", "movie", "usb-movie"):
            with self.subTest(mode=mode):
                raw = self.wire(mode)
                self.assertNotIn(b"BRCPU/1", raw)
                (_, _, cpu), files = self.replay(raw)
                self.assertEqual(cpu["status"], "no-eligible-trailer")
                self.assertNotIn("cpu-wire.bin", files)

    def test_failed_snapshot(self):
        for mode in ("lost-label", "late-label", "changed", "stale", "disabled", "magic", "count",
                     "time", "short", "read", "reserved", "invalid-bit", "tail", "core", "no-online",
                     "span", "start", "runnable", "prior-time", "past-end", "overflow"):
            with self.subTest(mode=mode):
                (phase, movie, cpu), files = self.replay(self.wire(mode))
                self.assertEqual((phase["status"], movie["status"]), ("measured", "observed"))
                self.assertEqual(cpu["status"], "unavailable")
                self.assertEqual(files["cpu-wire.bin"], b"BRCPU/1 unavailable\n")

    def test_broken_transfer(self):
        (phase, movie, cpu), _ = self.replay(self.wire("usb-cpu"))
        self.assertEqual((phase["status"], movie["status"]), ("measured", "observed"))
        self.assertEqual(cpu["status"], "invalid-or-incomplete")

    def test_bad_wire(self):
        raw = self.wire("partial")
        first = raw[:raw.index(b"BRMOVIE/1 ")]
        start = raw.index(b"BRCPU/1 ")
        second = raw[len(first):start]
        valid = raw[start:]
        header = b" ".join(valid.split()[:3]) + b" "
        body = base64.b64decode(valid.split()[3])
        def mutate(offset, value):
            changed = bytearray(body)
            changed[offset:offset+len(value)] = value
            return header + base64.b64encode(changed) + f" {crc32(changed):08x}\n".encode()
        for bad in (b"", valid[:-1], b"x" * LIMIT + b"\n", valid.replace(b" 8 ", b" 7 "),
                    valid.replace(b"BRCPU/1", b"BRCPU/2"), valid.replace(header, header + b"!"),
                    valid.replace(header, header[:-1] + b"1 "), valid[:-2] + b"Z\n",
                    mutate(0, b"\0"), mutate(4, b"\x09"), mutate(8, bytes(8)), mutate(16, bytes(8)),
                    mutate(24, bytes(4)), mutate(28, bytes(4)), mutate(32, bytes(4)),
                    mutate(36, b"\x20"), mutate(37, b"\x20")):
            with self.subTest(bad=bad[:40]):
                with self.assertRaises(ValueError):
                    decode_cpu(first, second, bad)
                (phase, movie, cpu), files = self.replay(first+second+bad)
                self.assertEqual(files["phase-wire.bin"], first)
                self.assertEqual(files["movie-wire.bin"], second)
                self.assertEqual((phase["status"], movie["status"]), ("measured", "observed"))
                self.assertEqual(cpu["status"], "invalid-or-incomplete")
        with self.assertRaises(ValueError):
            decode_cpu(first, b"BRMOVIE/1 unavailable\n", valid)
        with self.assertRaises(ValueError):
            decode_cpu(first, second.replace(b" 8 ", b" 7 "), valid)
        with self.assertRaises(ValueError):
            receive_with_cpu(None, None, None, decode_record=decode_movie_phases)


if __name__ == "__main__":
    unittest.main(verbosity=2)
