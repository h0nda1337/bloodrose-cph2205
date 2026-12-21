#!/usr/bin/env python3
import ctypes
import hashlib
import importlib.util
import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
BASE = Path("/opt/bloodrose/build/ranchu-bootanimation-scanout-palette-17088453-01/source/goldfish-opengl/system/hwc3")


def main():
    out = HERE / "artifacts-01"
    with tempfile.TemporaryDirectory(prefix="br-cover-test-") as temp:
        libpath = Path(temp) / "test.so"
        subprocess.run(["clang++-19", "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror",
                        "-fPIC", "-shared", "-I" + str(out / "review-source"), "-I" + str(BASE),
                        str(HERE / "test_cover.cpp"), "-o", str(libpath)], check=True)
        verify = ctypes.CDLL(str(libpath)).verify
        verify.argtypes = [ctypes.c_char_p, *([ctypes.c_int] * 4), ctypes.POINTER(ctypes.c_double)]
        verify.restype = ctypes.c_int
        spec = importlib.util.spec_from_file_location("movie", HERE.parent / "motorola-bootanimation-media-01/verify_scanout.py")
        movie = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(movie)
        frames = movie.PngReader()
        times = []
        with movie.movie_archive() as archive:
            members = sorted(x for x in archive.namelist() if x.endswith(".png"))
            assert len(members) == 102
            for i, name in enumerate(members):
                rgba = frames.read(archive.read(name))
                original = hashlib.sha256(rgba).digest()
                def check(width, height, pitch, negative=0):
                    elapsed = ctypes.c_double()
                    rc = verify(rgba, width, height, pitch, negative, ctypes.byref(elapsed))
                    assert rc == 0, (name, width, pitch, negative, rc)
                    return elapsed.value
                times.append(check(1080, 2400, [4320, 4352, 4323][i % 3]))
                check(720, 1612, 2899)
                if i == 0:
                    for code in range(1, 8):
                        check(1080, 2400, 4367, code)
                assert hashlib.sha256(rgba).digest() == original
        info = dict(passed=True, frames=len(members), fullscreen_pixels_compared=1080*2400*len(members),
                    native_pixels_compared=720*1612*len(members), padded_strides=[4320,4352,4323,2899,4367],
                    negative_cases=7, X_padding_and_canaries_intact=True,
                    host_median_milliseconds=round(statistics.median(times), 3),
                    host_max_milliseconds=round(max(times), 3),
                    original_zip_sha256=movie.ZIP_SHA256)
        (out / "host-tests.json").write_text(json.dumps(info, indent=2) + "\n")
        print(json.dumps(info))


if __name__ == "__main__":
    main()
