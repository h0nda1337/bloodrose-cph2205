"""Compare the two pinned ListenerStats wire implementations using local, read-only images."""
from pathlib import Path
import json, hashlib, os, subprocess, tempfile, re
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
IMAGES = {
    "moto": ("erofs-vndk31-tar-03/system_a-vndk31-experimental.erofs.img", "system/lib64/libgui.so", "28a7273c56ee603c49cece46d1d6bb14b7d67eb05864e3c832b5cccd68bc34db"),
    "cf": ("software-egl-cuttlefish-01/surfaceflinger-private-libgui-ab-fixture-02/surfaceflinger-private-libgui.erofs.img", "hw/bloodrose-libgui.so", "7acddb1763164ab77f6470fff3c229e390961020414230676e82e14cd8d9f986"),
}
TARGET = re.compile(r"(::(?:SurfaceStats|ListenerStats|TransactionStats|CallbackId|ReleaseCallbackId|FrameEventHistoryStats|DisplayedFrameStats|FrameEventHistoryDelta|FrameEventsDelta|FenceTime::Snapshot|CompositorTiming|FrameTimelineInfo|FrameStats)::(?:readFromParcel|writeToParcel|flatten|unflatten|getFlattenedSize)|::BnTransactionCompletedListener::onTransact)")

def main():
    assert os.readlink("/proc/1/ns/mnt") != os.readlink("/proc/self/ns/mnt")
    dest = Path("/tmp/br-callback-abi-01")
    dest.mkdir(exist_ok=True)
    for role, (image, member, sha) in IMAGES.items():
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run(["mount","-o","ro,loop","-t","erofs",ROOT / image,folder],check=True)
            try:
                lib = Path(folder)/member
                assert hashlib.sha256(lib.read_bytes()).hexdigest() == sha
                symbols = subprocess.check_output(["llvm-nm-19","-DC","-S","--defined-only",lib],text=True)
                (dest / (role+".symbols")).write_text(symbols)
                for row in symbols.splitlines():
                    m=re.match(r"^(\w+)\s+(\w+)\s+. (.+)",row)
                    if not m or not TARGET.search(m[3]):
                        continue
                    start,size=int(m[1],16),int(m[2],16)
                    name=m[3].split("(")[0].replace("android::","").replace("::","_")
                    out=subprocess.check_output(["llvm-objdump-19","--no-show-raw-insn","-dC","--start-address="+str(start),"--stop-address="+str(start+size),lib],text=True)
                    (dest / (role+"-"+name+".asm")).write_text(out)
            finally: subprocess.run(["umount",folder],check=True)

if __name__ == "__main__":
    main()
