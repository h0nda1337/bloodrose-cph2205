"""Rebuild only the physical full-bleed composer, keeping all four other stream volumes."""
import argparse
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from launcher import BASE, BASE_MANIFEST, HERE, ROOT, read_pinned, load_manifest, bundle_digest
sys.path.insert(0,str(ROOT/"software-hwc-cuttlefish-01"))
from build_simpledrm_overlay import COMPOSER, replacement
from build_vendor_overlay import hash_file, load_tool, readonly_erofs

NEW="bc8e24bace8b1b46fc3d9b352c15f4ca3777977a4b2e88b748ca6dd84e8603cd"
OLD="4bd6930bf127aa1821623411d9e58782993b1db0e889595c6835fb0e415ed237"


def build(output,*,manifest_file=BASE/"manifest.json",manifest_pin=BASE_MANIFEST,
          candidate=ROOT/"ranchu-bootanimation-cover-profile-01/artifacts-01",
          candidate_receipt="08b11a4bf281701c801acd85dffb1819c439fe0ca9a5178620378352fc03fee7",
          old_elf=OLD,new_elf=NEW):
    if (os.geteuid() or os.readlink("/proc/self/ns/mnt")==os.readlink("/proc/1/ns/mnt") or
            output.exists() or output.parent!=HERE):
        raise ValueError("Use a private WSL mount namespace and a new local output directory")
    baseline=load_manifest(manifest_file,manifest_pin)
    original=next(v for v in baseline if v.name=="graphics")
    if hash_file(original.path)!=original.sha:
        raise ValueError("Graphics EROFS differs from the deployed baseline")
    proof=json.loads(read_pinned(candidate/"build.json",candidate_receipt))
    if proof["candidate_sha256"]!=new_elf or proof["baseline_sha256"]!=old_elf:
        raise ValueError("Composer build receipt differs")
    elf=candidate/Path(COMPOSER).name
    replacement(elf,new_elf)
    inventory=load_tool("inventory_erofs")
    tar=load_tool("rebuild_erofs_vndk31_tar")
    with TemporaryDirectory(prefix="br-cadence-vendor-") as temp:
        work=Path(temp)
        archive=work/"vendor.tar"
        image=work/original.path.name
        with readonly_erofs(original.path, work/"baseline") as mount:
            expected=inventory.inventory(mount)
            before=expected["entries"][COMPOSER]
            if (not expected["complete"] or expected["hardlink_groups"] or before["nlink"]!=1 or
                    before["sha256"]!=old_elf or before["selinux"]!="u:object_r:hal_graphics_composer_default_exec:s0"):
                raise ValueError("Unexpected composer in the mounted physical baseline")
            expected["entries"][COMPOSER]=before|{"sha256":new_elf,"size":elf.stat().st_size}
            with archive.open("xb") as stream:
                tar.write_tar(stream,expected["entries"],lambda name:elf if name==COMPOSER else mount/name)
        subprocess.run(["mkfs.erofs","--tar=f","--preserve-mtime","-b4096","-zlz4hc,9","-C4096",
                        "-T1230768000","-U480f5857-60df-5c79-b734-7cea5e2e2d95","-E^xattr-name-filter",
                        image,archive],check=True,capture_output=True)
        subprocess.run(["fsck.erofs","--extract",image],check=True,capture_output=True)
        with readonly_erofs(image,work/"rebuilt") as mount:
            result=inventory.compare(expected,inventory.inventory(mount))
        if not result["verified"]: raise ValueError(f"EROFS inventory differs: {result}")
        changed=replace(original,path=output/image.name,size=image.stat().st_size,sha=hash_file(image))
        volumes=tuple(changed if v.name=="graphics" else v for v in baseline)
        manifest={"bundle_sha256":bundle_digest(volumes),"bundle_bytes":sum(v.size for v in volumes),
                  "volumes":[{"name":v.name,"path":v.path.relative_to(ROOT).as_posix(),"bytes":v.size,
                              "sha256":v.sha,"witness":v.witness} for v in volumes]}
        with TemporaryDirectory(dir=HERE) as tmp:
            stage=Path(tmp)/"result"
            stage.mkdir()
            shutil.copyfile(image,stage/image.name)
            (stage/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
            proof={"baseline_graphics_sha256":original.sha,"graphics_sha256":changed.sha,"graphics_bytes":changed.size,
                   "baseline_composer_sha256":old_elf,"composer_sha256":new_elf,"changed_file":COMPOSER,
                   "entries_checked":len(expected["entries"]),"fsck_verified":True,"comparison":result,
                   "manifest_sha256":hash_file(stage/"manifest.json"),"bundle_sha256":manifest["bundle_sha256"],
                   "identical_volumes":[v.name for v in baseline if v.name!="graphics"]}
            (stage/"verification.json").write_text(json.dumps(proof,indent=2)+"\n")
            stage.rename(output)
        print(json.dumps(proof,indent=2))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,required=True)
    build(p.parse_args().output.resolve())
