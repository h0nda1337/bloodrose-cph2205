"""Run sanitizer checks against the compiled diagnostic's exact display and copy methods."""
import argparse
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from render_present import C, E, FILES, HERE, baseline, digest, instrument, replace
from test_vector import lab


def section(source, first, after):
    pos = source.index(first)
    return source[pos:source.index(after, pos)]


def run(root, src, code, *args):
    path = root / "test.cpp"
    path.write_text(code)
    obj, binary = root / "test.o", root / "test"
    subprocess.run(["clang++-19", "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror",
                    "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-fno-omit-frame-pointer",
                    "-I", str(src), "-c", str(path), "-o", str(obj)], check=True)
    subprocess.run(["g++", "-fsanitize=address,undefined", str(obj), "-o", str(binary)], check=True)
    return subprocess.check_output([str(binary), *args], text=True)


def display_test(root, src):
    display = (src / "DrmDisplay.cpp").read_text()
    client = (src / "DrmClient.cpp").read_text()
    production = section(client, "std::tuple<HWC3::Error, std::shared_ptr<DrmBuffer>> DrmClient::createSimpleDrmCopy(",
                         "bool DrmClient::handleHotplug")
    production += section(display, "std::tuple<HWC3::Error, ::android::base::unique_fd> DrmDisplay::flush(",
                          "bool DrmDisplay::onConnect")
    production += section(display, "bool DrmDisplay::onDisconnect", "DrmHotplugChange DrmDisplay::checkAndHandleHotplug")
    (root / "production.generated.inc").write_text(production)
    code = (C / "test_host.cpp").read_text()
    code = replace(code, '#include "RetiredScanout.h"', '''#include "RetiredScanout.h"
#include "FrameCost.h"
#include "PresentCost.h"
#include <cstdio>
#define ALOGI(fmt, ...) do { std::printf(fmt "\\n", __VA_ARGS__); errno=EIO; } while(false)''')
    code = replace(code, "bool copySimpleDrmClientTarget(DrmBuffer& dst){",
                   """bool copySimpleDrmClientTarget(DrmBuffer& dst, ::bloodrose::cost::Record& cost){
        cost.stamp(cost.copyBegin);
        cost.stamp(cost.exteriorBegin);
        cost.stamp(cost.digestBegin);
        cost.stamp(cost.scaleBegin);
        cost.stamp(cost.scaleEnd);
        cost.category = 5;
        cost.id = 100;
        cost.stamp(cost.copyEnd);""")
    code = replace(code, "for(int i=0;i<60;i++)", "for(int i=0;i<160;i++)")
    code = replace(code, "flush(Borrow,Borrow,const std::shared_ptr<DrmBuffer>&);",
                   "flush(Borrow,Borrow,const std::shared_ptr<DrmBuffer>&, const ::bloodrose::cost::Present* = nullptr);")
    output = run(root, src, code)
    lines = output.splitlines()
    if "release scenarios passed" not in lines[-1]:
        raise ValueError("Ownership checks failed")
    seen = []
    if len(lines[:-1])!=238:
        raise ValueError("Expected two log lines for each successful sampled flush")
    for line, second in zip(lines[:-1:2],lines[1:-1:2],strict=True):
        match = re.fullmatch(r"BRHWCOST/1 n=(\d+) id=100 c=5 f=1 ns=(\d+(?:,\d+){10})", line)
        if not match or len(line) >= 320:
            raise ValueError("Trace formatting error")
        if second!=f'BRPRESENT/1 n={match[1]} p=0 w=0 l=0 ns=0,0,0,0,0':
            raise ValueError("Unmeasured direct call should carry no presentation data")
        seen.append(int(match[1]))
        stamps = [int(t) for t in match[2].split(",")]
        if not stamps[0] or sorted(stamps) != stamps:
            raise ValueError("Non-monotonic stream")
    if seen != [7] + list(range(11, 129)):
        raise ValueError(("Expected nine fault gaps, 119 lines and a hard stop", seen))
    return {"pairs_emitted": len(seen), "last_number": seen[-1], "fault_gaps": 9,
            "example_synthetic_log": lines[0], "ownership_test": lines[-1]}


def copy_test(root, src):
    text = (src / "DrmBuffer.cpp").read_text()
    method = section(text, "bool DrmBuffer::copySimpleDrmClientTarget", "}  // namespace aidl")
    (root / "method.generated.inc").write_text(method)
    code = (E / "test_copy.cpp").read_text()
    code = replace(code, "bool copySimpleDrmClientTarget(DrmBuffer& destination);",
                   "bool copySimpleDrmClientTarget(DrmBuffer& destination, ::bloodrose::cost::Record& cost);")
    code = replace(code, "assert(src.copySimpleDrmClientTarget(dst) == success);", """::bloodrose::cost::Record cost;
        cost.begin(true);
        assert(src.copySimpleDrmClientTarget(dst, cost) == success);
        if (success && expectedCalls == 2) {
            assert(cost.copyBegin >= cost.flushBegin && cost.copyEnd >= cost.copyBegin);
            if (decisionLog == "swap_rb_exact_movie_cover") {
                assert(cost.id == 0 && cost.category == 5);
                assert(cost.exteriorBegin >= cost.copyBegin && cost.digestBegin >= cost.exteriorBegin);
                assert(cost.scaleBegin >= cost.digestBegin && cost.scaleEnd >= cost.scaleBegin);
                assert(cost.copyEnd >= cost.scaleEnd);
            } else {
                assert(cost.id == -1 && !cost.scaleBegin && !cost.scaleEnd);
            }
        }""")
    with lab.movie_archive() as movie:
        rgba = lab.PngReader().read(movie.read("part0/poweron_00.png"))
    (root / "panel").write_bytes(lab.source_panel(rgba, 1080, 2400, 4335, 9))
    run(root, src, code, root / "panel")
    return {"frame_zero_id": True, "overlays_rejected": 4, "unknown_pixel_rejected": True,
            "truncation_and_sync_faults_checked": True, "unchanged_source": True}


def main(output):
    if output.parent != HERE or output.exists():
        raise ValueError("Expected a fresh local path")
    build = HERE / "artifacts-01/build.json"
    proof = json.loads(build.read_bytes())
    with TemporaryDirectory(prefix="br-cost-host-") as tmp:
        root = Path(tmp)
        src = root / "hwc3"
        baseline(src)
        instrument(src)
        sources = {name: digest(src / name) for name in FILES}
        if sources != proof["source_sha256"] or any(
                digest(build.parent / "review-source" / name) != pin for name, pin in sources.items()):
            raise ValueError("Host tests would use different sources from the ARM64 build")
        result = {"scope": "Host only. Simulated kernel, display, logs, fences and DMA synchronization.",
                  "sanitizers": ["address", "undefined"], "build_sha256": digest(build),
                  "display": display_test(root, src), "copy": copy_test(root, src)}
    with output.open("x") as out:
        json.dump(result, out, indent=2)
        out.write("\n")
    print(json.dumps(result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    main(parser.parse_args().output.resolve())
