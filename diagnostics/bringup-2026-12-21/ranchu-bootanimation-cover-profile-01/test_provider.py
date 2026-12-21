"""Exercise the real fallback on missing symbols and digest-operation failures."""
import argparse
import ctypes as C
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from profile import compile_library, movie_archive, PngReader

CASES = ["missing-symbols", "allocation-failure", "init-failure", "update-failure", "final-failure", "short-final"]


def exercise(library):
    module = C.CDLL(library)
    module.verify.argtypes = [C.c_char_p, *([C.c_int] * 4), C.POINTER(C.c_double)]
    module.used_provider.restype = C.c_bool
    reader = PngReader()
    with movie_archive() as movie:
        names = sorted(n for n in movie.namelist() if n.endswith(".png"))
        for i in (0, 51, 101):
            frame = reader.read(movie.read(names[i]))
            for negative in (0, 1, 2):
                elapsed = C.c_double()
                assert not module.verify(frame, 1080, 2400, 4353, negative, C.byref(elapsed))
                assert not module.used_provider()


def test(output):
    with TemporaryDirectory(prefix="br-provider-failure-") as temp:
        base = Path(temp)
        lib = compile_library(base, "candidate", True)
        for index, case in enumerate(CASES):
            fake = base / case
            fake.mkdir()
            code = fake / "provider.c"
            code.write_text("#include <stddef.h>\n" + ("int no_digest_api;\n" if not index else """
static int rows;
void* EVP_MD_CTX_new(void) { rows = 0; return CASE == 1 ? NULL : &rows; }
void EVP_MD_CTX_free(void* context) { (void)context; }
const void* EVP_sha256(void) { return &rows; }
int EVP_DigestInit_ex(void* ctx, const void* md, void* engine) { return CASE != 2 && ctx && md && !engine; }
int EVP_DigestUpdate(void* ctx, const void* rgb, size_t size) {
    return ctx && rgb && size && !(CASE == 3 && ++rows == 577);
}
int EVP_DigestFinal_ex(void* ctx, unsigned char* out, unsigned* length) {
    *length = CASE == 5 ? 31 : 32;
    return ctx && out && CASE != 4;
}
"""))
            subprocess.run(["cc", "-std=c11", "-O2", f"-DCASE={index}", "-fPIC", "-shared",
                            code, "-o", fake / "libcrypto.so"], check=True)
            # Change library search for this child only, immediately before loading
            # the filter. The Python parent has already imported its own hashlib.
            subprocess.run([sys.executable, "-B", __file__, "--child", lib._name],
                           env=dict(os.environ, LD_LIBRARY_PATH=str(fake)), check=True)
    result = {"passed": True, "cases": CASES, "frames_per_case": 3, "checks": [
        "known frames rendered to the independent C++ reference", "one changed donor pixel rejected",
        "one changed exterior pixel rejected", "padding and fourth byte preserved"]}
    with output.open("x") as file:
        json.dump(result, file, indent=2)
        file.write("\n")
    print(json.dumps(result))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output", type=Path)
    mode.add_argument("--child")
    args = p.parse_args()
    exercise(args.child) if args.child else test(args.output)
