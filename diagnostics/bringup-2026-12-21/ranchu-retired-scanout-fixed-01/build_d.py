"""Retain C's sealed pool and validate the exact public DrmClient entry in both revisions."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent
C=HERE.parent/"ranchu-retired-scanout-01"
sys.path.insert(0,str(C))
from render import SOURCE,PROFILE,replace,render as render_c
from build import BASE,needed

C_SHA="c8c8de9f2812c8750580c6d121e82f369f6742e405acec6a577e853769bf240a"
def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def correction(hwc):
    src=hwc/"DrmClient.cpp"
    text=src.read_text()
    before="    if (!buffer->mDrmFramebuffer) {"
    after="""    // Owned simpledrm inputs are source-only until this display selects a
    // writable destination in flush. Ordinary DRM imports already own an FB.
    uint64_t sourceEnd = 0;
    const bool deferred = buffer && mSimpleDrm && buffer->mSimpleDrmCopy &&
        &buffer->mDrmClient == this && buffer->mDrmFormat == DRM_FORMAT_XRGB8888 &&
        !buffer->mDrmFramebuffer && !buffer->mPlaneHandles[0] &&
        !buffer->mCopyDestinationMap && !buffer->mCopyDestinationBytes &&
        buffer->mCopySourceFd.ok() && buffer->mCopySourceMap &&
        ::ranchu::simpledrm::CheckedSpan(buffer->mWidth, buffer->mHeight,
            buffer->mCopySourcePitch, buffer->mCopySourceOffset, &sourceEnd) &&
        sourceEnd == buffer->mCopySourceBytes;
    const bool imported = buffer && !buffer->mSimpleDrmCopy &&
        buffer->mDrmFramebuffer.value_or(0) != 0;
    if (!deferred && !imported) {"""
    src.write_text(replace(text,before,after))


def test(hwc,temp,fixed):
    client=(hwc/"DrmClient.cpp").read_text()
    display=(hwc/"DrmDisplay.cpp").read_text()
    def extract(text,start,end):
        pos=text.index(start)
        return text[pos:text.index(end,pos)]
    methods=extract(client,"std::tuple<HWC3::Error, std::shared_ptr<DrmBuffer>> DrmClient::createSimpleDrmCopy",
                    "bool DrmClient::handleHotplug")
    methods+=extract(display,"std::tuple<HWC3::Error, ::android::base::unique_fd> DrmDisplay::flush","bool DrmDisplay::onConnect")
    methods+=extract(display,"bool DrmDisplay::onDisconnect","DrmHotplugChange DrmDisplay::checkAndHandleHotplug")
    methods+=extract(client,"std::tuple<HWC3::Error, ::android::base::unique_fd> DrmClient::flushToDisplay","std::optional<std::vector<uint8_t>> DrmClient::getEdid")
    (temp/"production.generated.inc").write_text(methods)
    source=(C/"test_host.cpp").read_text()
    source=replace(source,'#define ALOGE', '''#include <shared_mutex>
#include <vector>
using AutoReadLock = std::shared_lock<std::shared_mutex>;
#define ATRACE_CALL() ((void)0)
#define ALOGE''')
    source=replace(source,'struct Borrow {\n    int fd;', '''struct Borrow {
    int fd;
    Borrow(int value):fd(value){}
    Borrow(const FD& value):fd(value.get()){}''')
    source=replace(source,'struct DrmClient {\n    FD mFd', '''struct DrmDisplay;
struct DrmClient {
    std::tuple<HWC3::Error,FD> flushToDisplay(int,const std::shared_ptr<DrmBuffer>&,Borrow);
    bool mSimpleDrm=true;
    std::shared_mutex mDisplaysMutex;
    std::vector<DrmDisplay*> mDisplays;
    FD mFd''')
    source=replace(source,"Borrow drm{client.mFd.get()};","Borrow drm{client.mFd.get()};\n        client.mDisplays.push_back(&display);")
    source=replace(source,"display.flush(drm,{client.mFd.get()},src)","client.flushToDisplay(0,src,{client.mFd.get()})")
    controls="""        auto invalid=std::make_shared<DrmBuffer>(client);
        submit(invalid,false);
        invalid->mDrmFramebuffer=0;submit(invalid,false);invalid->mDrmFramebuffer.reset();
        invalid->mSimpleDrmCopy=true;submit(invalid,false);
        submit(std::shared_ptr<DrmBuffer>{},false);
        const auto sourceBytes=a->mCopySourceBytes;
        a->mCopySourceBytes--;submit(a,false);a->mCopySourceBytes=sourceBytes;
        a->mCopySourceOffset++;submit(a,false);a->mCopySourceOffset--;
        a->mCopySourcePitch--;submit(a,false);a->mCopySourcePitch++;
        a->mCopyDestinationBytes=1;submit(a,false);a->mCopyDestinationBytes=0;
        a->mDrmFormat++;submit(a,false);a->mDrmFormat--;
        client.mSimpleDrm=false;submit(a,false);client.mSimpleDrm=true;
        auto sourceMap=a->mCopySourceMap;
        a->mCopySourceMap=nullptr;submit(a,false);a->mCopySourceMap=sourceMap;
        const auto sourceFd=a->mCopySourceFd.fd;
        a->mCopySourceFd.fd=-1;submit(a,false);a->mCopySourceFd.fd=sourceFd;
        assert(!successfulCreates && !copies && !commits);
"""
    old="""        submit(a,false);assert(!successfulCreates && !copies && !commits);
        std::cout<<"C reproduces public-entry rejection before first display flush\\n"; return 0;
"""
    source=replace(source,'        auto count=fdCount();',(controls if fixed else old)+'        auto count=fdCount();')
    source=replace(source,"release scenarios passed; peak","public-entry release and rejection scenarios passed; peak")
    host=temp/"test.cpp"
    host.write_text(source)
    binpath=temp/"host"
    subprocess.run(["g++","-std=c++17","-O1","-g","-Wall","-Wextra","-Werror","-fsanitize=address,undefined",
                    "-fno-omit-frame-pointer","-I",str(hwc),"-I",str(temp),host,"-o",binpath],check=True)
    return subprocess.check_output([binpath],text=True).strip()


def main(out):
    if out.parent!=HERE or out.exists():raise ValueError("Expected new output directory")
    cdir=C/"artifacts-01"
    if digest(cdir/"build.json")!="41be165c425b23f83d9e108ca29ad250f27e9c57d4373ff706fc59cc3294fbec":
        raise ValueError("Unexpected C receipt")
    creceipt=json.loads((cdir/"build.json").read_bytes())
    parent=cdir/creceipt["binary"]
    if digest(parent)!=C_SHA:raise ValueError("Wrong C ELF")
    original=json.loads((BASE/"link-01/build.json").read_bytes())
    with TemporaryDirectory(prefix="br-public-flush-") as tmp:
        root=Path(tmp)
        src=root/"hwc3"
        files=render_c(src)
        for name,pin in creceipt["source_sha256"].items():
            if digest(src/name)!=pin or digest(cdir/"review-source"/name)!=pin:
                raise ValueError("Wrong C source "+name)
        before=test(src,root,False)
        correction(src)
        after=test(src,root,True)
        print(before,after,sep="\n",flush=True)
        def compile(item):
            cmd=[s.replace(str(SOURCE),str(src)) for s in item["command"]]
            old=Path(cmd[cmd.index("-o")+1]); obj=root/item["object"]
            if digest(old)!=item["sha256"]: raise ValueError("Unverified recipe")
            cmd[cmd.index("-o")+1]=str(obj)
            proc=subprocess.run(cmd,text=True,stderr=subprocess.PIPE)
            if proc.returncode:raise ValueError(proc.stderr)
            return old,obj
        link=list(original["command"])
        with ThreadPoolExecutor(max_workers=2) as pool:
            objects=list(pool.map(compile,original["recompiled"]))
        if len(objects)!=28 or "-Wl,--no-undefined" not in link: raise ValueError("Unexpected recipe")
        for old,obj in objects:link[link.index(str(old))]=str(obj)
        binary=root/parent.name
        link[link.index("-o")+1]=str(binary)
        subprocess.run(link,check=True)
        def imports(elf):
            table=subprocess.check_output(["llvm-readelf-19","--dyn-syms","--wide",elf],text=True)
            return {s.split()[-1] for s in table.splitlines() if " UND " in s and len(s.split())>7}
        headers=subprocess.check_output(["llvm-readelf-19","-hlW",binary],text=True)
        if (needed(parent)!=needed(binary) or imports(parent)!=imports(binary) or "/system/bin/linker64" not in headers or
            "AArch64" not in headers or any("RWE" in line for line in headers.splitlines() if " LOAD " in line)):
            raise ValueError("ARM64 ABI/linkage differs from C")
        delta=[n for n in files if digest(src/n)!=creceipt["source_sha256"][n]]
        if delta!=["DrmClient.cpp"]:raise ValueError(delta)
        with TemporaryDirectory(dir=HERE,prefix=".pack-") as dest:
            stage=Path(dest)/"result"
            review=stage/"review-source"; review.mkdir(parents=True)
            shutil.copyfile(src/"DrmClient.cpp",review/"DrmClient.cpp")
            shutil.copyfile(binary,stage/binary.name)
            receipt={"binary":binary.name,"architecture":"AArch64","candidate_sha256":digest(binary),"baseline_sha256":C_SHA,
                     "translation_units":28,"unchanged_dynamic_imports":len(imports(binary)),"unchanged_needed":True,
                     "source_delta":delta,"source_sha256":{"DrmClient.cpp":digest(src/"DrmClient.cpp")},
                     "c_negative_control":before,"d_host_result":after,"all_submits_call":"DrmClient::flushToDisplay",
                     "device_used":False,"vm_used":False}
            (stage/"build.json").write_text(json.dumps(receipt,indent=2)+"\n")
            stage.rename(out)
    print(json.dumps(receipt))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",required=True,type=Path)
    main(parser.parse_args().output.resolve())
