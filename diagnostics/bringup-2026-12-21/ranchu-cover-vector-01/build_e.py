"""Link the fixed two-buffer compositor, changing only its pixel path."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
D = HERE.parent/"ranchu-retired-scanout-fixed-01"
sys.path.insert(0,str(D))
from build_d import BASE, SOURCE, C, render_c, correction, test, replace, digest, needed


def enable_vector(src):
    shutil.copyfile(HERE/"DirectMovieCover.h",src/"DirectMovieCover.h")
    path=src/"DrmBuffer.cpp"
    code=replace(path.read_text(),'#include "BootScanoutPalette.h"','#include "DirectMovieCover.h"')
    start=code.index("        // The private dumb framebuffer")
    end=code.index("        static std::atomic",start)
    code=code[:start]+'''        if (!checked || decision == ContentTint::Layout) {
            decision = ::bloodrose::palette::TintKnownXrgbMovie(
                static_cast<uint8_t*>(destination.mCopyDestinationMap), destination.mCopyDestinationBytes,
                mWidth, mHeight, destination.mPlanePitches[0], destination.mDrmFormat,
                DRM_FORMAT_MOD_LINEAR, fingerprint);
        }
'''+code[end:]
    code=replace(code,"    const bool copied = ::ranchu::simpledrm::AbgrToXrgb(",'''    // Read the client target only inside the original DMA read interval.
    // Separate destination BO, acquired by the two-buffer retirement code.
    using ::bloodrose::palette::ContentTint;
    static const std::string fingerprint =
        ::android::base::GetProperty("ro.system.build.fingerprint", "");
    ContentTint decision = ContentTint::Layout;
    const bool checked = mWidth == 1080 && mHeight == 2400 && mCopySourceMap &&
        mCopySourceOffset < mCopySourceBytes && mCopySourceBytes <= 64ull*1024*1024 &&
        mCopySourceMap != destination.mCopyDestinationMap;
    if (checked) {
        decision = ::bloodrose::palette::direct::DirectTint(
            static_cast<const uint8_t*>(mCopySourceMap) + mCopySourceOffset,
            mCopySourceBytes - mCopySourceOffset, mWidth, mHeight, mCopySourcePitch,
            destination.mDrmFormat, DRM_FORMAT_MOD_LINEAR, fingerprint,
            static_cast<uint8_t*>(destination.mCopyDestinationMap),
            destination.mPlanePitches[0], destination.mCopyDestinationBytes);
    }
    const bool copied = decision == ContentTint::Covered || ::ranchu::simpledrm::AbgrToXrgb(''')
    path.write_text(code)


def imports(elf):
    table=subprocess.check_output(["llvm-readelf-19","--dyn-syms","--wide",elf],text=True)
    return {s.split()[-1] for s in table.splitlines() if " UND " in s and len(s.split())>7}


def build(out,comparison):
    if out.parent!=HERE or out.exists():raise ValueError("Expected fresh local output path")
    bench=json.loads(comparison.read_bytes())
    if (not bench["all_pixels_oracle"] or not bench["all_x_padding_source_bytes_checked"] or
        bench["frames"]!=102 or len(bench["controls"])<4 or
        bench["source_sha256"]["DirectMovieCover.h"]!=digest(HERE/"DirectMovieCover.h")):
        raise ValueError("Host oracle does not match candidate")
    cdir=C/"artifacts-01"
    ddir=D/"artifacts-01"
    if (digest(cdir/"build.json")!="41be165c425b23f83d9e108ca29ad250f27e9c57d4373ff706fc59cc3294fbec" or
        digest(ddir/"build.json")!="0e4a8209ad9cebdc8e9befdf2ff012b8f3768629014a7af590d9fd9c7fa7a748" or
        digest(BASE/"link-01/build.json")!="55186a67a05341287b8f26408fc8b009cb61da4b63f2e5bec459af1d167a42fd"):
        raise ValueError("Unexpected build lineage")
    d=json.loads((ddir/"build.json").read_bytes())
    parent=ddir/d["binary"]
    if digest(parent)!=d["candidate_sha256"]:raise ValueError("Wrong D binary")
    pins=json.loads((cdir/"build.json").read_bytes())["source_sha256"] | d["source_sha256"]
    original=json.loads((BASE/"link-01/build.json").read_bytes())
    with TemporaryDirectory(prefix="br-direct-") as tmp:
        root=Path(tmp)
        src=root/"hwc3"
        render_c(src)
        correction(src)
        for name,pin in pins.items():
            if digest(src/name)!=pin:raise ValueError("Wrong D source "+name)
        enable_vector(src)
        host=test(src,root,True)

        def compile(item):
            cmd=[s.replace(str(SOURCE),str(src)) for s in item["command"]]
            old=Path(cmd[cmd.index("-o")+1])
            obj=root/item["object"]
            if digest(old)!=item["sha256"]: raise ValueError("Unverified recipe")
            cmd[cmd.index("-o")+1]=str(obj)
            subprocess.run(cmd,check=True)
            return old,obj
        link=list(original["command"])
        with ThreadPoolExecutor(max_workers=2) as pool:
            objects=list(pool.map(compile,original["recompiled"]))
        if len(objects)!=28 or "-Wl,--no-undefined" not in link: raise ValueError("Unexpected recipe")
        for old,obj in objects:link[link.index(str(old))]=str(obj)
        binary=root/parent.name
        link[link.index("-o")+1]=str(binary)
        subprocess.run(link,check=True)
        headers=subprocess.check_output(["llvm-readelf-19","-hlW",binary],text=True)
        if (needed(parent)!=needed(binary) or imports(parent)!=imports(binary) or "/system/bin/linker64" not in headers or
            "AArch64" not in headers or any("RWE" in line for line in headers.splitlines() if " LOAD " in line)):
            raise ValueError(("ARM64 ABI/linkage differs from D",imports(parent)^imports(binary)))
        delta=[n for n in pins if digest(src/n)!=pins[n]]
        if delta!=["DrmBuffer.cpp"]:raise ValueError(delta)
        delta.append("DirectMovieCover.h")
        with TemporaryDirectory(dir=HERE,prefix=".pack-") as dest:
            stage=Path(dest)/"result"
            review=stage/"review-source"
            review.mkdir(parents=True)
            for name in delta: shutil.copyfile(src/name,review/name)
            shutil.copyfile(binary,stage/binary.name)
            receipt={"binary":binary.name,"architecture":"AArch64","candidate_sha256":digest(binary),
                     "baseline_sha256":digest(parent),"translation_units":28,"unchanged_dynamic_imports":len(imports(binary)),
                     "unchanged_needed":True,"source_sha256":{name:digest(src/name) for name in delta},
                     "comparison_sha256":digest(comparison),"host_test":host,"device_used":False,"vm_used":False}
            (stage/"build.json").write_text(json.dumps(receipt,indent=2)+"\n")
            stage.rename(out)
    print(json.dumps(receipt))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",required=True,type=Path)
    parser.add_argument("--comparison",required=True,type=Path)
    args=parser.parse_args()
    build(args.output.resolve(),args.comparison)
