#!/usr/bin/env python3
"""Add pinned RROs to a disposable preview EROFS, or replace only the composer."""
import argparse
from contextlib import contextmanager
from hashlib import file_digest, sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
COMPOSER = "bin/hw/android.hardware.graphics.composer3-service.ranchu"
BASES = {"vm": ("ui-keymint-profile-01", "42abdfb71945083f1f5549c5b0fc79c42fadc9934d7a92f86668950593389f6c"),
         "physical": ("physical-ui-keymint-25", "37f3db804e5024c357ac5595168636bd865127613818e440677adb2921dd88ec")}
UUID = {"vm":"29907220-1a10-55e5-8465-c0934a29ea1a", "physical":"04a11be4-5527-5197-9e1d-6e9b83ec4a9e"}
HELPERS = {
    "ui-keymint-profile-01/build.py": "5a6707dd0cb4119a6712d506a3d3f086a4b51e0e559a16a37487ee9ab7c658be",
    "physical-ui-keymint-25/build.py": "89ce82213cd81fa2b7d054e7ef25235c650844c067288bab586e049d0ec95960",
    "physical-ui-capacity-01/ui_volumes.py": "42102eb8de6195ef3e855d8ba1eb1af074fdbda82ce116f28b9228956b1de20f"
}


def require(value, message):
    if not value:
        raise ValueError(message)


def digest(p):
    require(p.is_file() and p.resolve(strict=True)==p, "Unexpected path " + str(p))
    with p.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


for name, pin in HELPERS.items():
    require(digest(ROOT / name) == pin, "Unexpected helper " + name)
spec = spec_from_file_location("keymint_recipe", ROOT / "ui-keymint-profile-01/build.py")
vm = module_from_spec(spec)
spec.loader.exec_module(vm)
sys.path.insert(0, str(ROOT / "physical-ui-capacity-01"))
import ui_volumes as ui


def check_namespace():
    require(os.geteuid() == 0 and "microsoft" in os.uname().release.lower() and os.nice(0)==19
            and os.readlink("/proc/self/ns/mnt") != os.readlink("/proc/1/ns/mnt"),
            "Run in private WSL mount namespace with nice 19")
    os.environ.update(TMPDIR=str(HERE), LC_ALL="C")


@contextmanager
def mounted(image, pin):
    require(digest(image)==pin, "Input EROFS SHA-256 mismatch")
    subprocess.run(["fsck.erofs", "--extract", image], check=True, stdout=subprocess.DEVNULL)
    with TemporaryDirectory(dir=HERE) as d:
        subprocess.run(["mount","-n","-t","erofs","-o","ro,loop,nodev,noexec,nosuid",image,d],check=True)
        try:
            safe = os.ST_RDONLY | os.ST_NOSUID | os.ST_NODEV | os.ST_NOEXEC
            require(os.statvfs(d).f_flag & safe == safe, "Unsafe EROFS mount")
            yield Path(d)
        finally:
            subprocess.run(["umount","-n",d],check=True)


def inputs(profile):
    name,pin=BASES[profile]
    folder=ROOT/name/"overlay"
    parent=vm.record(folder/vm.REPORT,pin)
    proof=vm.record(vm.AUDIT,vm.AUDIT_PIN)
    km=parent["keymint_hal"]
    require(parent["verified"] and parent["fsck_verified"] and parent["comparison"]["verified"]
            and parent["image"]==vm.IMAGE and parent["builder_sha256"]==HELPERS[name+"/build.py"]
            and parent["vm_only"]==(profile=="vm") and parent["tmpfs_required"]
            and parent["entries_checked"]==len(parent["inventory"])==109
            and parent["image_bytes"]==(folder/vm.IMAGE).stat().st_size
            and parent["volumes"]["graphics"]==dict(sha256=parent["image_sha256"],bytes=parent["image_bytes"])
            and parent["sdk_sha256"]==proof["sdk_sha256"] and km["audit_sha256"]==vm.AUDIT_PIN
            and km["evidence"]==proof["evidence"] and km["evidence"]["implementation"]=="PureSoftKeymasterContext"
            and km["evidence"]["static_level_name"]=="SOFTWARE" and km["evidence"]["static_level"]==0
            and km["service"]==vm.SERVICE and not km["gatekeeper_included"] and len(km["entries"])==17
            and all(parent["inventory"][k]==v for k,v in km["entries"].items()), "Wrong KeyMint base")
    if profile=="physical":
        policy=parent["physical_selinux"]
        require(parent["disposable_data_required"] and parent["offline_required"] and not parent["accounts_allowed"]
                and not parent["real_credentials_allowed"] and len(policy["checked_keymint"])==17
                and all(policy["checked_keymint"].values())
                and digest(ROOT/"drm-cadence-01/policy-01/cadence.policy30")==policy["policy_sha256"],
                "Physical preview guard changed")
    meta=parent["inventory"][COMPOSER]
    require(meta["type"]=="regular" and (meta["uid"],meta["gid"],meta["mode"],meta["nlink"])==(0,2000,"0755",1)
            and meta["selinux"]=="u:object_r:hal_graphics_composer_default_exec:s0" and not meta["capability_present"]
            and meta["sha256"]==parent["composer_sha256"]==parent["replacements"][COMPOSER]["new_sha256"],
            "Wrong source composer")
    return folder/vm.IMAGE,parent,proof


def elf(path, pin):
    require(re.fullmatch("[0-9a-f]{64}",pin) and path.is_absolute() and path.is_relative_to(ROOT)
            and path.resolve(strict=True)==path and path.is_file() and 65536<=path.stat().st_size<=32*1024**2
            and digest(path)==pin, "Unexpected replacement ELF path, size or pin")
    data=path.read_bytes()
    require(data[:6]==b"\x7fELF\x02\x01" and data[16:20]==b"\x03\x00\xb7\x00", "Expected ARM64 LE PIE")
    desc=subprocess.check_output(["readelf","-Wld",path],text=True)
    interp=re.findall(r"Requesting program interpreter: ([^\]]+)\]",desc)
    deps=re.findall(r"Shared library: \[([^\]]+)\]",desc)
    require(interp==["/system/bin/linker64"] and deps and not any(t in desc for t in ("(TEXTREL)", "(RPATH)", "(RUNPATH)")),
            "Unexpected Android interpreter or dynamic flags")
    return dict(sha256=pin,size=len(data)),deps


def delta(old, new, expected):
    vm.check_tree(old,109)
    vm.check_tree(new,109)
    require(new["entries"] == old["entries"] | {COMPOSER:expected}
            and old["entries"][COMPOSER]["sha256"]!=expected["sha256"], "Unexpected inventory change")
    comparison=vm.compare(old | {"entries":new["entries"]},new)
    change=vm.compare(old,new)
    require(comparison["verified"] and not change["added"] and not change["removed"]
            and change["hardlink_groups_preserved"] and [row["path"] for row in change["mismatches"]]==[COMPOSER]
            and set(change["mismatches"][0]["fields"]) in ({"sha256"},{"sha256","size"}),
            "Unexpected comparison")
    return comparison, dict(verified=True,changed=[COMPOSER],exact_other_entries=108,
            metadata_preserved=True,changed_fields=change["mismatches"][0]["fields"])


SIGN = ROOT/"ui-setup-palette-01"/"signed"
TEMPLATE = "overlay/unisoc_overlay_power_qogirl6.apk"


def parse_apks(folder, pin):
    manifest = folder/"manifest.json"
    require(folder.resolve(strict=True)==folder and folder.is_dir() and re.fullmatch("[0-9a-f]{64}",pin)
            and manifest.stat().st_size <= 65536 and digest(manifest)==pin, "Unexpected RRO manifest")
    doc = ui.read_verified_json(manifest,pin)
    files = doc["files"]
    require(type(files)==dict and files and len({n.casefold() for n in files})==len(files),
            "Empty or duplicate APK inventory")
    require({n.name for n in folder.iterdir() if n.suffix.lower()==".apk"} == set(files),
            "APK inventory mismatch")
    found = {}
    for n,sha in files.items():
        require(re.fullmatch(r"BloodRose[A-Za-z]*\.apk",n) and len(n)<=255
                and type(sha)==str and re.fullmatch("[0-9a-f]{64}",sha), "Unexpected overlay name or digest")
        src = folder/n
        require(src.is_file() and src.stat().st_size > 0 and digest(src)==sha, "Unexpected RRO bytes")
        found["overlay/"+n] = src
    return found, dict(manifest_sha256=pin, files=files, template=TEMPLATE)


def rro_inventory(entries, paths, info):
    model = entries[TEMPLATE]
    require(model["type"]=="regular" and (model["uid"],model["gid"],model["mode"],model["nlink"])==(0,0,"0644",1)
            and model["mtime_ns"]==1230768000000000000 and not model["capability_present"]
            and list(model["xattrs"])==["security.selinux"]
            and model["selinux"]==entries["overlay"]["selinux"]=="u:object_r:vendor_overlay_file:s0",
            "Unexpected vendor RRO metadata")
    wanted=entries.copy()
    for key,path in paths.items():
        require(key not in entries and key=="overlay/"+path.name,"Overlapping entry")
        wanted[key]=model | dict(size=path.stat().st_size,sha256=info["files"][path.name])
    size=entries["overlay"]["size"] + sum(12+len(p.name) for p in paths.values())
    require(size<4096,"Too many overlays for a single directory block")
    wanted["overlay"]=entries["overlay"] | dict(size=size)
    return wanted


def rro_delta(old, new, wanted, paths):
    vm.check_tree(new,109+len(paths))
    comp=vm.compare(old | {"entries":wanted},new)
    change=vm.compare(old,new)
    require(comp["verified"] and new["entries"]==wanted and change["added"]==sorted(paths)
            and change["hardlink_groups_preserved"] and not change["mismatches"] and not change["removed"],
            "Only the signed RRO entries and overlay directory length may differ")
    lengths=[obj["entries"]["overlay"]["size"] for obj in (old,new)]
    change.update(verified=True,unchanged_original_files=True,changed_encoded_sizes={"overlay":lengths})
    return comp,change


def assemble(work, image, profile, path, pin, verify, uuid, rro_path=None):
    src,parent,proof=inputs(profile)
    if rro_path:
        paths,info=parse_apks(rro_path,pin)
    else:
        target,deps=elf(path,pin)
        paths={COMPOSER:path}
        info=None
    archive=work/"vendor.tar"
    with mounted(src,parent["image_sha256"]) as original:
        old=vm.inventory(original)
        vm.check_tree(old,109)
        vm.endpoints(original,proof,True)
        require(old["entries"]==parent["inventory"], "Unexpected source inventory")
        control,orig_deps=elf(original/COMPOSER,parent["composer_sha256"])
        if rro_path:
            wanted=rro_inventory(old["entries"],paths,info)
            deps=orig_deps
        else:
            if uuid == UUID[profile]:
                require(deps==orig_deps, "Composer dependencies changed")
            else:
                # The archived physical build uses libdl, unlike its VM counterpart.
                peer=next(k for k in BASES if k!=profile)
                require(uuid==UUID[peer] and pin==inputs(peer)[1]["composer_sha256"]
                        and set(deps)^set(orig_deps)=={"libdl.so"}, "Not the archived peer")
            require(target["sha256"]!=control["sha256"], "No replacement")
            replacement=old["entries"][COMPOSER] | target
            wanted=old["entries"] | {COMPOSER:replacement}
        if not verify:
            with archive.open("xb") as stream:
                vm.write_tar(stream,wanted,lambda n: paths.get(n, original/n))
    if not verify:
        subprocess.run(["mkfs.erofs","--tar=f","-b4096","-zlz4hc,9","-C4096","--preserve-mtime","-U"+uuid,
                        "-E^xattr-name-filter",image,archive],check=True,stdout=subprocess.DEVNULL,
                       env=dict(os.environ,SOURCE_DATE_EPOCH="1702768060"))
    sha=digest(image)
    with mounted(image,sha) as output:
        new=vm.inventory(output)
        vm.endpoints(output,proof,True)
        if rro_path:
            exact,change=rro_delta(old,new,wanted,paths)
            require(parse_apks(rro_path,pin)==(paths,info),"RRO manifest changed")
            require(elf(output/COMPOSER,control["sha256"])==(control,deps),"Original composer changed")
        else:
            exact,change=delta(old,new,replacement)
            require(elf(output/COMPOSER,pin)==(target,deps) and digest(path)==pin,"Unexpected installed ELF")
    require(digest(src)==parent["image_sha256"],"Source changed during build")
    return parent,sha,new["entries"],exact,change,deps,info


def encoded(obj):
    return (json.dumps(obj,indent=2)+"\n").encode("ascii")


def bundle(parent,image,sha,final_path):
    info=vm.volumes(parent,image,image.stat().st_size,sha)
    volumes=ui.prepare_volumes(image,sha)
    manifest=ui.manifest_for(volumes)
    require(info["bundle_sha256"]==manifest["bundle_sha256"] and info["bundle_bytes"]==manifest["bundle_bytes"]
            and [v.name for v in volumes if parent["volumes"][v.name]!=info["volumes"][v.name]]==["graphics"]
            and info["volumes"]=={v.name:dict(sha256=v.sha,bytes=v.size) for v in volumes}, "Bundle mismatch")
    manifest["volumes"][3]["path"]=final_path.relative_to(ROOT).as_posix()
    return info,encoded(manifest)

def record(profile,work,stage,final,elf_path,pin,verify):
    image=stage/"overlay"/vm.IMAGE
    parent,sha,entries,comparison,change,deps,rro=assemble(work,image,profile,elf_path,pin,verify,UUID[profile],
                                                          SIGN if elf_path is None else None)
    bags,manifest=bundle(parent,image,sha,final/"overlay"/vm.IMAGE)
    updates=parent["replacements"].copy()
    if not rro:
        updates[COMPOSER]=dict(old_sha256=parent["composer_sha256"],new_sha256=pin,label=entries[COMPOSER]["selinux"])
    inherited=("image","audio_hal","health_hal","framework_overlay","product_overlay","health_image_sha256",
               "health_receipt_sha256","storage_config","closure_sha256","sdk_sha256","stock_composer_control",
               "radio_config","location_config","keymint_hal","physical_selinux")
    obj={k:parent[k] for k in inherited if k in parent}
    obj.update(scope="Local disposable RAM preview only. Offline. SOFTWARE KeyMint. No accounts or credentials.",
               profile=profile,vm_only=profile=="vm",tmpfs_required=True,disposable_data_required=True,
               offline_required=True,accounts_allowed=False,real_credentials_allowed=False,
               vm_started=False,physical_execution=False,recovery_created=False,verified=True,fsck_verified=True,
               composer_sha256=entries[COMPOSER]["sha256"],installed_composer=entries[COMPOSER],composer_dependencies=deps,
               rro=rro,
               replacements=updates,inventory=entries,entries_checked=len(entries),image_sha256=sha,
               image_bytes=image.stat().st_size,base_image_sha256=parent["image_sha256"],
               parent_image_sha256=parent["image_sha256"],base_receipt_sha256=BASES[profile][1],
               parent_receipt_sha256=BASES[profile][1],control_bundle_sha256=parent["bundle_sha256"],
               builder_sha256=digest(Path(__file__).resolve()),helper_sha256=HELPERS | vm.HELPERS,
               comparison=comparison,comparison_to_parent=change,all_volumes_hashed=True,
               manifest_sha256=sha256(manifest).hexdigest(),**bags)
    for path, data in [(stage/"manifest.json",manifest),(stage/"overlay"/vm.REPORT,encoded(obj))]:
        if verify:
            require(path.read_bytes()==data, "Receipt does not match verified image")
        else:
            with path.open("xb") as stream:
                stream.write(data)
    return {k:obj[k] for k in ("profile","image_sha256","image_bytes","bundle_sha256","bundle_bytes",
            "composer_sha256","builder_sha256","entries_checked","manifest_sha256")} | dict(
            receipt_sha256=digest(stage/"overlay"/vm.REPORT))


def run(profile,path,pin,verify):
    check_namespace()
    final=HERE/profile
    require(final.resolve()==final and not final.is_symlink(), "Unexpected profile directory")
    if verify:
        require({f.name for f in final.iterdir()}=={"overlay","manifest.json"}
                and {f.name for f in (final/"overlay").iterdir()}=={vm.IMAGE, vm.REPORT}
                and all(not f.is_symlink() and f.resolve()==f and (f.is_dir() or f.stat().st_nlink==1)
                        for f in final.rglob("*")), "Unexpected output files")
    else:
        require(not final.exists(), "Use --verify to check an existing profile")
    with TemporaryDirectory(dir=HERE) as tmp:
        work=Path(tmp)
        stage=final if verify else work/"stage"
        if not verify:
            (stage/"overlay").mkdir(parents=True)
        result=record(profile,work,stage,final,path,pin,verify)
        if not verify:
            require(not final.exists() and not final.is_symlink(),"Output now exists")
            stage.rename(final)
        roles=ui.load_manifest(final/"manifest.json",result["manifest_sha256"])
        require(ui.bundle_digest(roles)==result["bundle_sha256"], "Published manifest differs")
        print(json.dumps(result))


def rehearse():
    """Temporarily swap both known composers and reconstruct the other control."""
    check_namespace()
    results={}
    for profile,peer in (("vm","physical"),("physical","vm")):
        ref,other,_=inputs(peer)
        with TemporaryDirectory(dir=HERE) as scratch:
            work=Path(scratch)
            image=work/vm.IMAGE
            with mounted(ref,other["image_sha256"]) as source:
                parent,sha,entries,_,_,_,_=assemble(work,image,profile,source/COMPOSER,
                        other["composer_sha256"],False,UUID[peer])
            bags,manifest=bundle(parent,image,sha,image)
            require(entries==other["inventory"] and sha==other["image_sha256"]
                    and bags["bundle_sha256"]==other["bundle_sha256"],"Peer image did not reproduce")
            results[profile]=dict(reproduced_profile=peer, image_sha256=sha,bundle_sha256=bags["bundle_sha256"],
                                  inventory_matches=True,all_volumes_hashed=True)
        require(not Path(scratch).exists(),"Temporary image was retained")
    print(json.dumps(dict(offline=True,synthetic=True,retained_images=False,
          builder_sha256=digest(Path(__file__).resolve()),results=results),indent=2))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--profile", choices=BASES)
    mode=cli.add_mutually_exclusive_group()
    mode.add_argument("--composer",type=Path)
    mode.add_argument("--rro",action="store_true")
    cli.add_argument("--sha256")
    cli.add_argument("--verify",action="store_true")
    cli.add_argument("--rehearse",action="store_true")
    args=cli.parse_args()
    if args.rehearse:
        if args.profile or args.composer or args.sha256 or args.verify or args.rro:
            cli.error("Use --rehearse alone")
        rehearse()
    else:
        if not (args.profile and (args.composer or args.rro) and args.sha256):
            cli.error("Supply --profile, --composer or --rro, and --sha256")
        run(args.profile,args.composer.absolute() if args.composer else None,args.sha256,args.verify)

