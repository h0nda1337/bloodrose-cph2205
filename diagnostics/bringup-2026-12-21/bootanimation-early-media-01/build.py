"""Validate decoded RGBA against the local Motorola ZIP and replace only /product/media in RAM."""
import argparse
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import zipfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(ROOT/"drm-cadence-01"))
from graphics import readonly_erofs, load_tool, load_manifest, hash_file, bundle_digest
sys.path.insert(0,str(ROOT/"simpledrm-vm-panel-01"))
from verify_panel_cover import PngReader, ZIP_SHA256

E_MANIFEST=ROOT/"drm-cadence-01/graphics-vector-01/manifest.json"
E_PIN="3961c2a8a61fbeee75827f843deea797cd2c797be5e36a22c7277d90b32bb6f2"
MOVIE="bootanimation.zip"


def compare_movie(original, variant):
    if hash_file(original)!=ZIP_SHA256 or not 0<variant.stat().st_size<512*1024**2:
        raise ValueError("Unexpected input size or donor")
    read=PngReader().read
    frames={}
    with zipfile.ZipFile(original) as donor, zipfile.ZipFile(variant) as trial:
        if trial.namelist()!=donor.namelist() or len(set(trial.namelist()))!=105:
            raise ValueError("Changed archive member order")
        for item in trial.infolist():
            name=item.filename
            if item.compress_type!=zipfile.ZIP_STORED or item.file_size>8*1024**2:
                raise ValueError("Expected bounded, stored movie entries")
            a,b=donor.read(name),trial.read(name)
            if name.endswith(".png"):
                expected=read(a)
                if b[:33]!=a[:33] or read(b)!=expected:raise ValueError("Pixels or IHDR differ: "+name)
                frames[name]=sha256(expected).hexdigest()
            elif a!=b: raise ValueError("Changed non-image entry: "+name)
        if len(frames)!=102:raise ValueError("Unexpected number of verified images")
    return frames


def build(out, movie):
    if (out.parent!=HERE or out.exists() or os.geteuid()!=0 or
        os.readlink("/proc/self/ns/mnt")==os.readlink("/proc/1/ns/mnt")):
        raise ValueError("Use a fresh local folder in a private mount namespace")
    baseline=load_manifest(E_MANIFEST,E_PIN)
    media=next(v for v in baseline if v.name=="bootmedia")
    if hash_file(media.path)!=media.sha:raise ValueError("Unexpected stock volume")
    inv=load_tool("inventory_erofs")
    tar=load_tool("rebuild_erofs_vndk31_tar")
    with TemporaryDirectory(prefix="br-early-") as temp:
        work=Path(temp)
        image=work/"bootmedia.erofs.img"
        archive=work/"media.tar"
        with readonly_erofs(media.path,work/"stock") as mount:
            inventory=inv.inventory(mount)
            entries=inventory["entries"]
            if not inventory["complete"] or set(entries)!={".",MOVIE} or entries[MOVIE]["sha256"]!=ZIP_SHA256:
                raise ValueError("Unexpected stock EROFS")
            frames=compare_movie(mount/MOVIE,movie)
            entries[MOVIE].update(size=movie.stat().st_size,sha256=hash_file(movie))
            with archive.open("xb") as f:
                tar.write_tar(f,entries,lambda name:movie if name==MOVIE else mount/name)
        subprocess.run(["mkfs.erofs","--tar=f","--preserve-mtime","-b4096","-T1230768000",
                        "-Ub100d205-0014-4040-a001-000000000003","-E^xattr-name-filter",image,archive],
                       check=True,stdout=subprocess.DEVNULL)
        subprocess.run(["fsck.erofs","--extract",image],check=True,stdout=subprocess.DEVNULL)
        with readonly_erofs(image,work/"result") as mount:
            result=inv.compare(inventory,inv.inventory(mount))
            if not result["verified"]:raise ValueError(result)
        changed=replace(media,path=out/image.name,size=image.stat().st_size,sha=hash_file(image))
        volumes=tuple(changed if v.name=="bootmedia" else v for v in baseline)
        manifest={"bundle_sha256":bundle_digest(volumes),"bundle_bytes":sum(v.size for v in volumes),
                  "volumes":[{"name":v.name,"path":v.path.relative_to(ROOT).as_posix(),"bytes":v.size,
                              "sha256":v.sha,"witness":v.witness} for v in volumes]}
        with TemporaryDirectory(dir=HERE) as dest:
            stage=Path(dest)/"sealed"
            stage.mkdir()
            shutil.copyfile(image,stage/image.name)
            if changed.sha!=hash_file(stage/image.name): raise ValueError("EROFS transfer")
            (stage/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
            proof={"control_manifest_sha256":E_PIN,"manifest_sha256":hash_file(stage/"manifest.json"),
                   "stock_zip_sha256":ZIP_SHA256,"target_zip_sha256":entries[MOVIE]["sha256"],
                   "original_image_sha256":media.sha,"image_sha256":changed.sha,"image_bytes":changed.size,
                   "fsck_verified":True,"comparison":result,"rgba_sha256":frames}
            (stage/"verification.json").write_text(json.dumps(proof,indent=2)+"\n")
            stage.rename(out)
    print(json.dumps({k:v for k,v in proof.items() if k!="rgba_sha256"}))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--movie",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    build(a.output.resolve(),a.movie.resolve())
