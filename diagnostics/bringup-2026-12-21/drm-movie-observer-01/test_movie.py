"""Synthetic Linux round trip. No device paths are opened."""
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from render_observer import render, HERE
from movie_receive import receive_with_movies, receive_phases, decode_movie
sys.path.insert(0, str(HERE.parent / "drm-opaque-copy-01"))
from opaque_receive import decode_opaque


class Replay(BytesIO):
    def read(self, n):
        data = super().read(n)
        if not data:
            raise OSError("simulated disconnect")
        return data


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory(dir=HERE)
        cls.addClassCleanup(tmp.cleanup)
        cls.home = Path(tmp.name)
        (cls.home / "observer.h").write_bytes(render())
        (cls.home / "fixture.c").write_bytes((HERE / "test_send.c").read_bytes())
        subprocess.run(["gcc", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                        "-std=c11", "-O1", "-fsanitize=undefined,address", "-no-pie",
                        "-fno-sanitize-recover=all", "fixture.c", "-o", "fixture"],
                       cwd=cls.home, env=dict(os.environ, TMPDIR=str(cls.home)), check=True)

    def wire(self, name):
        return subprocess.check_output([self.home / "fixture", name], cwd=self.home)

    def replay(self, raw, legacy=False):
        with TemporaryDirectory(dir=self.home) as tmp:
            root = Path(tmp)
            reader = receive_phases if legacy else receive_with_movies
            with (root / "cadence.jsonl").open("x") as stream:
                result = reader(Replay(raw), stream, root, decode_record=decode_opaque)
            return result, {p.name: p.read_bytes() for p in root.iterdir()}

    def test_compatibility(self):
        for case, size in (("full", 128), ("partial", 8)):
            raw = self.wire(case)
            phase, trailer = raw.split(b"BRMOVIE/1 ")
            old, baseline = self.replay(phase, True)
            self.assertEqual((old, baseline), self.replay(raw, True))
            (new, movie), files = self.replay(raw)
            self.assertEqual(new, old)
            self.assertEqual(old["status"], "measured")
            self.assertEqual(baseline["phase-wire.bin"], phase)
            for file, data in baseline.items():
                self.assertEqual(files[file], data)
            self.assertEqual(files["movie-wire.bin"], b"BRMOVIE/1 " + trailer)
            self.assertEqual(json.loads(files["movies.json"]), movie)
            self.assertEqual(movie["status"], "observed")
            rows = movie["rows"]
            self.assertEqual(len(rows), size)
            self.assertEqual(rows[0]["kind"], "unknown")
            self.assertEqual(rows[1]["movie"], "part0/poweron_00.png")
            if size == 128:
                self.assertEqual(rows[62]["movie"], "part1/poweron_100.png")
                self.assertEqual(rows[103]["kind"], "sampled-black")
                self.assertEqual(len({r["movie"] for r in rows if r["movie"]}), 102)

    def test_bad_snapshot(self):
        for case in ("magic", "count", "time", "short", "tag", "tail"):
            (phase, movie), files = self.replay(self.wire(case))
            self.assertEqual(phase["status"], "measured")
            self.assertEqual(movie["status"], "unavailable")
            self.assertEqual(files["movie-wire.bin"], b"BRMOVIE/1 unavailable\n")

    def test_not_authorized(self):
        for case in ("label", "permissive", "phase"):
            raw = self.wire(case)
            self.assertNotIn(b"BRMOVIE", raw)
            (_, movie), files = self.replay(raw)
            self.assertEqual(movie["status"], "no-eligible-trailer")
            self.assertNotIn("movie-wire.bin", files)

    def test_bad_wire(self):
        raw = self.wire("partial")
        phase = raw[:raw.index(b"BRMOVIE/1 ")]
        valid = raw[len(phase):]
        for bad in (b"", valid[:-1], valid.replace(b" 8 ", b" 7 "),
                    valid.replace(b" 0 ", b" 104 "), valid.replace(b" 0 ", b" 00 "),
                    valid.replace(b" 0 ", b" "), valid.replace(b" 8 ", b" 8 9 ")):
            with self.assertRaises(ValueError):
                decode_movie(phase, bad)
            (base, movie), files = self.replay(phase + bad)
            self.assertEqual(files["phase-wire.bin"], phase)
            self.assertEqual(base["status"], "measured")
            self.assertEqual(movie["status"], "invalid-or-incomplete")

    def test_tag_requires_a_full_copy(self):
        wire = self.wire("partial")
        phase = wire[:wire.index(b"BRMOVIE/1 ")]
        for invalid in (b"0,0", b"3500000,2"):
            with self.assertRaisesRegex(ValueError, "full-frame"):
                decode_movie(phase.replace(b"3500000,1", invalid), wire[len(phase):])


if __name__ == "__main__":
    unittest.main(verbosity=2)
