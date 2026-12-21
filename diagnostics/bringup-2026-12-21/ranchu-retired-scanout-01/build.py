"""Test the exact generated ownership paths and rebuild all 28 ARM64 translation units."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from render import HERE, PROFILE, SOURCE, render

BASE = SOURCE.parents[3]

def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def host_test(hwc, temp):
    client=(hwc/"DrmClient.cpp").read_text()
    first=client.index("std::tuple<HWC3::Error, std::shared_ptr<DrmBuffer>> DrmClient::createSimpleDrmCopy(")
    last=client.index("bool DrmClient::handleHotplug()",first)
    display=(hwc/"DrmDisplay.cpp").read_text()
    first_flush=display.index("std::tuple<HWC3::Error, ::android::base::unique_fd> DrmDisplay::flush(")
    last_flush=display.index("bool DrmDisplay::onConnect",first_flush)
    first_off=display.index("bool DrmDisplay::onDisconnect",last_flush)
    last_off=display.index("DrmHotplugChange DrmDisplay::checkAndHandleHotplug",first_off)
    methods=client[first:last]+display[first_flush:last_flush]+display[first_off:last_off]
    (temp/"production.generated.inc").write_text(methods)
    test=temp/"host-test"
    subprocess.run(["g++","-std=c++17","-Wall","-Wextra","-Werror","-O1","-g",
                    "-fsanitize=address,undefined","-fno-omit-frame-pointer",
                    "-I",str(hwc),"-I",str(temp),str(HERE/"test_host.cpp"),"-o",str(test)],check=True)
    return subprocess.check_output([str(test)],text=True).strip()


def needed(elf):
    table=subprocess.check_output(["llvm-readelf-19","-dW",str(elf)],text=True)
    return [x.split("Shared library: ")[1] for x in table.splitlines() if "(NEEDED)" in x]


def build(output,host_only):
    if digest(PROFILE/"build.json")!="08b11a4bf281701c801acd85dffb1819c439fe0ca9a5178620378352fc03fee7" or \
       digest(BASE/"link-01/build.json")!="55186a67a05341287b8f26408fc8b009cb61da4b63f2e5bec459af1d167a42fd":
        raise ValueError("Unexpected ARM64 source and link profile")
    profile=json.loads((PROFILE/"build.json").read_bytes())
    original=json.loads((BASE/"link-01/build.json").read_bytes())
    for name,pin in profile["source_sha256"].items():
        if digest(PROFILE/"review-source"/name)!=pin: raise ValueError(f"Wrong baseline source: {name}")
    binary=profile["binary"]
    parent=PROFILE/binary
    if digest(parent)!=profile["candidate_sha256"]: raise ValueError("Unexpected HWC baseline")
    if output and (output.parent!=HERE or output.exists()): raise ValueError("Expected a new candidate directory")
    with TemporaryDirectory(prefix="br-scanout-pair-") as work:
        temp=Path(work)
        hwc=temp/"hwc3"
        changed=render(hwc)
        checked=host_test(hwc,temp)
        print(checked,flush=True)
        if host_only: return
        (temp/"objects").mkdir()
        def compile(report):
            cmd=list(report["command"])
            name=report["object"]
            old=Path(cmd[cmd.index("-o")+1])
            if digest(old)!=report["sha256"]: raise ValueError("Old object differs: "+name)
            src=Path(cmd[cmd.index("-c")+1])
            if src.parent!=SOURCE: raise ValueError("Unsupported external compilation unit")
            obj=temp/"objects"/name
            cmd=[arg.replace(str(SOURCE),str(hwc)) for arg in cmd]
            cmd[cmd.index("-o")+1]=str(obj)
            subprocess.run(cmd,check=True)
            return {"name":name,"object_sha256":digest(obj),"old":str(old),"new":str(obj)}
        with ThreadPoolExecutor(max_workers=2) as pool:
            compiled=list(pool.map(compile,original["recompiled"]))
        if len(compiled)!=28: raise ValueError("Missing composer translation units")
        link=list(original["command"])
        for item in compiled:
            link[link.index(item["old"])]=item["new"]
        candidate=temp/binary
        link[link.index("-o")+1]=str(candidate)
        if "-Wl,--no-undefined" not in link: raise ValueError("Unexpected linkage policy")
        subprocess.run(link,check=True)
        headers=subprocess.check_output(["llvm-readelf-19","-hlW",candidate],text=True)
        if (needed(candidate)!=needed(parent) or "/system/bin/linker64" not in headers or "AArch64" not in headers or
                any("RWE" in line for line in headers.splitlines() if " LOAD " in line)):
            raise ValueError("Unexpected ARM64 headers/dependencies")
        import tempfile
        with tempfile.TemporaryDirectory(dir=HERE,prefix=".publish-") as tmp:
            private=Path(tmp)/"result"
            review=private/"review-source"
            review.mkdir(parents=True)
            for name in changed:
                shutil.copy2(hwc/name,review/name)
            shutil.copy2(candidate,private/binary)
            report={"baseline_sha256":digest(parent),"candidate_sha256":digest(candidate),"binary":binary,
                    "architecture":"AArch64","translation_units":len(compiled),"same_dynamic_dependencies":True,
                    "physical_execution":False,"vm_execution":False,"host_test":checked,
                    "host_test_driver":"actual allocation, release, flush, disconnect C++ with mocked DRM and fences, real FDs/mmap, ASan+UBSan",
                    "source_sha256":{n:digest(review/n) for n in changed},
                    "android_object_sha256":{i["name"]:i["object_sha256"] for i in compiled}}
            (private/"build.json").write_text(json.dumps(report,indent=2)+"\n")
            private.rename(output)
        print(report["candidate_sha256"])


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--host-only",action="store_true")
    modes.add_argument("--output",type=Path)
    args=parser.parse_args()
    build(args.output.resolve() if args.output else None,args.host_only)
