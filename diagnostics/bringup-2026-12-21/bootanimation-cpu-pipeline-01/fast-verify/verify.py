"""Build and test the isolated ARM64 VM player with Android's one-shot SHA256. No VM or phone."""
from argparse import ArgumentParser
from ctypes import CDLL, POINTER, c_int, c_size_t, c_ubyte
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
APP, ROOT = HERE.parent, HERE.parent.parent
MOVIE = APP / "source-movie"
EROFS = ROOT / "erofs-vndk31-tar-03"
VM = ROOT / "recovery-volume-bundle-01/handoff/ram14/candidate-33-cpu-player"
MEDIA = ROOT / "motorola-bootanimation-media-01/motorola-bootanimation-media.erofs.img"
ARCHIVE = "c2a20030b785594d00f418c8f997029b4989c622a6372bae367209644c63d085"
LENGTH = 101413651
LIBCRYPTO = "52df2e2f8f6025cb4d9d102d5cde04ced7cba8167601f54b4afc2f4d49ebc56d"
BASE = "96e359bea2a085c6a22e9aae0c07b7b27d3fcfb50622034cfba24c4f36c600ab"
GUEST = "1e09855a4e070c127a23a60ef8205055e6060c7e141fad5c7fd089a28ca83371"
PROVENANCE = "2eef01bef26c4429abf6ae0a060b81e2cbd873d91b26e441d83353ceb8e01dd9"
HEADER = "766cc52b76e37d37b67a9a2b51fa23ea42121d161d44bdd87feb663615d9fc81"
FAULTS = "36c1205b6c65bd788b166625c1b125e59a3e537b0ba915153eaf056abaa67192"
READELF = "aarch64-linux-gnu-readelf"


def expect(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verified(path, pin):
    expect(path.resolve() == path and path.is_file(), f"Unexpected source path: {path}")
    blob = path.read_bytes()
    expect(sha256(blob).hexdigest() == pin, f"Changed source: {path}")
    return blob


def run(args, data=None):
    return subprocess.check_output(args, cwd=HERE, timeout=60, input=data).decode()


def validate():
    before = json.loads(verified(APP/"native-01/build.json", BASE))
    verified(APP/"native-01/bootanimation", before["sha256"])
    for name, pin in before["sources"].items():
        verified(APP/name, pin)
    verified(MOVIE/"test_movie.c", "11ec5b878f2a51d84f4fdad512c2d808f115e59dfc07ace33d1edc15b55560b7")
    verified(HERE/"sha256_libcrypto.h", HEADER)
    verified(HERE/"test_faults.c", FAULTS)
    sys.path.insert(0, str(APP))
    import build
    import build_native as native
    expect(build.HERE == APP and native.PINS == before["donor"], "Unexpected build recipe")
    for name, pin in native.PINS.items():
        verified(native.DONOR/name, pin)
    volumes = json.loads(verified(VM/"prepared.json", GUEST))["volumes"]
    chain = json.loads(verified(EROFS/"provenance.json", PROVENANCE))
    pin, = [x["sha256"] for x in chain["exported_evidence"] if x["name"] == "candidate-inventory.json"]
    inventory = json.loads(verified(EROFS/"candidate-inventory.json", pin))
    entry = inventory["entries"]["system/lib64/libcrypto.so"]
    lib = native.DONOR/"libcrypto.so"
    expect(not inventory["errors"] and chain["candidate_sha256"] == volumes["system"]["sha256"]
           and entry["type"] == "regular" and entry["sha256"] == LIBCRYPTO
           and entry["size"] == len(verified(lib, LIBCRYPTO)) and entry["selinux"] == "u:object_r:system_lib_file:s0",
           "Library differs from sealed system inventory")
    info = run([READELF, "-hdW", "--dyn-syms", lib])
    matches = re.findall(r"^\s*\d+:\s+(\w+)\s+(\d+) FUNC\s+GLOBAL DEFAULT\s+\d+ SHA256$", info, re.M)
    expect(matches == [("000000000011c140", "160")] and "AArch64" in info and
           "Library soname: [libcrypto.so]" in info, "Expected the pinned Android SHA256 ABI")
    return build, native, before, volumes


def adapt():
    # Preserve the generated table, full 65-byte comparison, size guards and every frame lookup.
    source = (MOVIE/"movie.c").read_text()
    for before, after in (
        ('#include "movie_sha.inc"', '#include "sha256_libcrypto.h"'),
        ("""    struct hash256 state;
    char actual[65];
    hash_init(&state);
    hash_update(&state, zip, bytes);
    hash_final(&state, actual);""",
         """    char actual[65];
    if (br_crypto_sha256_hex(zip, bytes, actual)) return -1;""")):
        expect(source.count(before) == 1, "Ambiguous source transformation")
        source = source.replace(before, after)
    return source


def original(media):
    # Use the pinned EROFS layout: initial block with an inline tail, then ZIP data.
    expect(media["bytes"] == MEDIA.stat().st_size == 101416960, "Changed media length")
    raw = bytearray(LENGTH)
    body = memoryview(raw)[:media["bytes"] - 4096]
    with MEDIA.open("rb") as stream:
        header = stream.read(4096)
        expect(stream.readinto(body) == len(body) and not stream.read(1), "Truncated EROFS media")
    image = sha256(header)
    image.update(body)
    expect(image.hexdigest() == media["sha256"], "Changed EROFS")
    raw[len(body):] = header[2179-(LENGTH-len(body)):2179]
    expect(len(raw) == LENGTH and sha256(raw).hexdigest() == ARCHIVE, "Changed ZIP")
    return raw


def host(temp, movie, build, raw):
    flags = ["gcc", *build.FLAGS, "-I", HERE, "-I", APP, "-I", MOVIE, "-pthread"]
    sanitizer = [*flags, "-no-pie", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
    run([*sanitizer, movie, MOVIE/"test_movie.c", "-lcrypto", "-o", temp/"test"])
    rows = [list(map(int, line.split())) for line in run([temp/"test"], raw).splitlines()]
    expect(len(rows) == 102 and [row[1] for row in rows] == [*range(61), 100, 101, *range(61,100)],
           "Frame lookup changed")
    run([*sanitizer, movie, APP/"pipeline.c", HERE/"test_faults.c", "-Wl,--wrap=SHA256", "-lcrypto",
         "-o", temp/"faults"])
    faults = run([temp/"faults"], raw).strip()
    expect(faults == "259 digest and return faults rejected before decode or post", "Host fault test failed")

    # The separate timed comparison uses the real host SHA256, without wrapping or sanitizers.
    run([*flags, "-fPIC", "-Dbr_movie_verify=br_scalar_verify", "-Dbr_movie_frame=br_scalar_frame",
         "-c", MOVIE/"movie.c", "-o", temp/"scalar.o"])
    lib = temp/"bench.so"
    run([*flags, "-fPIC", "-shared", "-Wl,-z,now,--no-undefined", temp/"scalar.o", movie, "-lcrypto", "-o", lib])
    bench = CDLL(str(lib))
    methods = {"scalar":bench.br_scalar_verify, "libcrypto":bench.br_movie_verify}
    buf = (c_ubyte*LENGTH).from_buffer(raw)
    for fn in methods.values():
        fn.argtypes, fn.restype = [POINTER(c_ubyte), c_size_t], c_int
        expect(fn(buf,LENGTH) == 0, "Valid ZIP failed warm-up")
    samples = []
    order = list(methods)
    for i in range(6):
        for method in (order if i%2 == 0 else order[::-1]):
            fn = methods[method]
            cpu, tick = process_time_ns(), perf_counter_ns()
            result = fn(buf, LENGTH)
            elapsed, active = perf_counter_ns()-tick, process_time_ns()-cpu
            expect(result == 0, "Valid full ZIP rejected")
            samples.append(dict(pair=i+1, method=method, wall_ns=elapsed, process_ns=active))
    wall, cpu = ({m:round(median(r[clock] for r in samples if r["method"] == m)/1e6, 3)
                  for m in methods} for clock in ("wall_ns","process_ns"))

    eocd = raw.rfind(b"PK\x05\x06")
    central = int.from_bytes(raw[eocd+16:eocd+20], "little")
    edits = dict(first_byte=0, descriptor=raw.find(b"720 1612 30\r\n"), png_data=rows[0][2]+48,
                 middle=LENGTH//2, central_directory=central+46, final_byte=LENGTH-1)
    expect(raw[central:central+4] == b"PK\x01\x02" and len(set(edits.values())) == 6, "Bad mutation sites")
    reject_ns = {}
    for name, index in edits.items():
        expect(0 <= index < LENGTH, "Mutation position out of range")
        raw[index] ^= 1
        tick = perf_counter_ns()
        result = methods["libcrypto"](buf, LENGTH)
        reject_ns[name] = perf_counter_ns() - tick
        raw[index] ^= 1
        expect(result == -1, "ZIP corruption accepted at "+name)
    expect(sha256(raw).hexdigest() == ARCHIVE and methods["libcrypto"](buf, LENGTH) == 0,
           "Recovered host input rejected")
    return dict(scope="Complete ZIP, warm in memory, verification only, no PNG decoding or Android execution.",
                machine=os.uname().machine, host_crypto=run(["openssl","version"]).strip(),
                host_crypto_sha256=digest(Path("/usr/lib/x86_64-linux-gnu/libcrypto.so.3")),
                gcc=run(["gcc","-dumpfullversion"]).strip(), flags=build.FLAGS, tests_with_asan_ubsan=True,
                concurrent_lookups=4*102*8, movie_frames=len(rows), provider_faults=faults,
                rejected_zip_mutations=edits, rejection_wall_ns=reject_ns, valid_after_revert=True,
                samples=samples, median_wall_ms=wall, median_process_ms=cpu,
                median_wall_speedup=round(wall["scalar"]/wall["libcrypto"], 3))


def arm(temp, movie, build, native, before):
    objects = []
    for i,source in enumerate([*build.SOURCES, "surface.cpp"]):
        src = movie if source == "source-movie/movie.c" else APP/source
        obj = temp/f"{i}.o"
        flags = build.FLAGS if source.endswith(".c") else ["-std=c++17", "-fno-rtti", "-fno-exceptions", *build.FLAGS[1:]]
        run(["clang-18","--target=aarch64-linux-android31","--sysroot="+str(build.SYS),
             "-isystem",build.SYS/"usr/include/aarch64-linux-android","-I",HERE,"-I",MOVIE,
             *flags,"-fPIE","-c",src,"-o",obj])
        objects.append(obj)
    elf = temp/"bootanimation"
    deps = [name for name in native.PINS if name != "libbootanimation.so"] + ["libcrypto.so"]
    run(["ld.lld-18","-m","aarch64linux","-pie","--dynamic-linker=/system/bin/linker64",
         "--build-id=sha1","--no-undefined","-z","relro","-z","now","-z","noexecstack",
         build.LIB/"crtbegin_dynamic.o",*objects,*[native.DONOR/name for name in deps],build.LIB/"libc.so",
         build.LIB/"crtend_android.o","-o",elf])
    desc = run([READELF,"-hldW","--dyn-syms",elf])
    linked = re.findall(r"Shared library: \[(.*?)\]", desc)
    expected = before["dependencies"][:-1]+["libcrypto.so","libc.so"]
    expect(linked == expected and re.search(r"FUNC\s+GLOBAL DEFAULT\s+UND SHA256$", desc, re.M)
           and all(s in desc for s in ("AArch64","/system/bin/linker64","AImageDecoder_decodeImage",
               "ANativeWindow_unlockAndPost","createSurfaceE","ProcessState4self","getSurfaceE",
               "ASurfaceTransaction_delete","BIND_NOW","GNU_RELRO"))
           and all(s not in desc for s in ("TEXTREL","RPATH","RUNPATH","__wrap_SHA256"))
           and b"bloodrose_virt\0" in elf.read_bytes() and ARCHIVE.encode() in elf.read_bytes(),
           "Unexpected guest linkage, crypto dependency or guard")
    (temp/"readelf.txt").write_text(desc)
    return dict(sha256=digest(elf), bytes=elf.stat().st_size, output=elf.name, dependencies=linked,
                donor={**native.PINS, "libcrypto.so":LIBCRYPTO}, original_sources=before["sources"],
                generated_movie_sha256=digest(movie), readelf_sha256=digest(temp/"readelf.txt"),
                hardware="bloodrose_virt", guard_property="ro.boot.hardware", max_posts=128,
                ndk_api=31, arm_executed=False)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    out = parser.parse_args().output.absolute()
    expect(out.resolve() == out and out.parent == HERE and not out.exists() and not out.is_symlink(),
           "Choose an unused directory directly in fast-verify")
    build, native, before, volumes = validate()
    with TemporaryDirectory(dir=HERE, prefix="local-build-") as work:
        temp = Path(work)
        os.environ["TMPDIR"] = work
        movie = temp/"movie.c"
        movie.write_text(adapt())
        arm_report = arm(temp, movie, build, native, before)
        host_report = host(temp, movie, build, original(volumes["bootmedia"]))
        report = dict(scope="Host validation and VM-only Android PIE linkage. No guest launch or device operation.",
                      vm33_build_sha256=BASE, vm33_prepared_sha256=GUEST, vm33_system=volumes["system"],
                      system_provenance_sha256=PROVENANCE, media=volumes["bootmedia"], zip_sha256=ARCHIVE,
                      zip_bytes=LENGTH, source_sha256={k:digest(HERE/k) for k in
                          ("verify.py", "sha256_libcrypto.h", "test_faults.c")},
                      host=host_report, **arm_report)
        out.mkdir()
        for name in ("movie.c", "readelf.txt", "bootanimation"):
            (out/name).write_bytes((temp/name).read_bytes())
        (out/"build.json").write_text(json.dumps(report, indent=2)+"\n")
        print("VM-only PIE", report["sha256"], report["bytes"])
        print("Receipt", digest(out/"build.json"))
        print("Median host ms", host_report["median_wall_ms"], "ratio", host_report["median_wall_speedup"])


if __name__ == "__main__":
    main()
