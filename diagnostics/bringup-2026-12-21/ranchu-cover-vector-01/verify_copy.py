"""Sanitizer checks on the exact generated DrmBuffer entry, using one real input."""
import argparse
import hashlib
import json
import subprocess
from tempfile import TemporaryDirectory
from test_vector import lab, HERE, Path


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def verify(output):
    art=HERE/"artifacts-01"
    build=json.loads((art/"build.json").read_bytes())
    for name,expected in build["source_sha256"].items():
        if digest(art/"review-source"/name)!=expected:raise ValueError(name)
    src=(art/"review-source"/"DrmBuffer.cpp").read_text()
    method=src[src.index("bool DrmBuffer::copySimpleDrmClientTarget"):src.index("}  // namespace aidl")]
    with TemporaryDirectory(prefix="br-vector-copy-") as temp, lab.movie_archive() as movie:
        root=Path(temp)
        (root/"method.generated.inc").write_text(method)
        rgba=lab.PngReader().read(movie.read("part0/poweron_00.png"))
        (root/"input").write_bytes(lab.source_panel(rgba,1080,2400,4335,9))
        binary=root/"test"
        subprocess.run(["clang++-19","-std=c++17","-O1","-Wall","-Werror","-Wextra",
                        "-fsanitize=address,undefined","-fno-sanitize-recover=all","-fno-omit-frame-pointer",
                        "-I",str(root),"-I",str(art/"review-source"),"-I",str(lab.REVIEW),
                        "-I",str(lab.COMMON),"-I",str(lab.COPY),"-c",str(HERE/"test_copy.cpp"),"-o",str(root/"test.o")],check=True)
        subprocess.run(["g++","-fsanitize=address,undefined",str(root/"test.o"),"-o",str(binary)],check=True)
        subprocess.run([binary,root/"input"],check=True)
    report={"scope":"host only, simulated dma-buf ioctl","passed":True,"sanitizers":["address","undefined"],
            "method_sha256":hashlib.sha256(method.encode()).hexdigest(),"build_sha256":digest(art/"build.json"),
            "cases":["actual Motorola 00","sync start failure","sync end failure","short input","short output",
                     "non-copy import","overlays at four exterior boundaries","unknown movie pixel"]}
    with output.open("x") as out:json.dump(report,out,indent=2)
    print(json.dumps(report))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",required=True,type=Path)
    verify(parser.parse_args().output)
