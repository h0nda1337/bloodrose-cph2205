"""Offline metadata and negative controls. No recovery, disposable EROFS only."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import build as b


def reject(operation):
    try:
        operation()
    except ValueError:
        return
    raise AssertionError("Unexpected acceptance")


def check():
    b.check_namespace()
    result={"builder_sha256":b.digest(b.HERE/"build.py"),"test_sha256":b.digest(Path(__file__).resolve()),
            "offline":True,"retained_images":False,"profiles":{}}
    for profile in ("vm","physical"):
        src,base,_=b.inputs(profile)
        with TemporaryDirectory(dir=b.HERE) as t:
            work=Path(t)
            folder=work/"synthetic"
            folder.mkdir()
            temp=folder/"manifest.json"
            with b.mounted(src,base["image_sha256"]) as old:
                raw=(old/b.TEMPLATE).read_bytes()
            files={}
            for name in ("BloodRoseTest.apk","BloodRoseTrial.apk"):
                p=folder/name
                p.write_bytes(raw)
                files[name]=b.digest(p)
            temp.write_bytes(b.encoded({"files":files}))
            pin=b.digest(temp)
            image=work/b.vm.IMAGE
            parent,sha,entries,comp,delta,_,info=b.assemble(work,image,profile,None,pin,False,b.UUID[profile],folder)
            b.require(info["files"]==files and len(entries)==111 and comp["verified"] and delta["verified"]
                      and entries[b.COMPOSER]==base["inventory"][b.COMPOSER], "Unexpected synthetic image")
            reject(lambda:b.parse_apks(folder,"0"*64))
            for bad in ("bad.apk","BloodRose1.apk","BloodRose_.apk","BloodRoseé.apk","BloodRoseTest.APK"):
                before=folder/"BloodRoseTest.apk"
                after=folder/bad
                before.rename(after)
                temp.write_bytes(b.encoded({"files":{bad:files[before.name],"BloodRoseTrial.apk":files["BloodRoseTrial.apk"]}}))
                reject(lambda:b.parse_apks(folder,b.digest(temp)))
                after.rename(before)
            temp.write_bytes(b.encoded({"files":files|{"BloodRoseTest.apk":"0"*64}}))
            reject(lambda:b.parse_apks(folder,b.digest(temp)))
            temp.write_bytes(b'{"files":{"BloodRoseTest.apk":"1","BloodRoseTest.apk":"1"}}')
            reject(lambda:b.parse_apks(folder,b.digest(temp)))
            result["profiles"][profile]=dict(rejected=8, image_sha256=sha, inventory_count=len(entries),
                                             fsck_verified=True, composer_unchanged=True, **delta)
        b.require(not Path(t).exists(),"Scratch directory not removed")
    print(json.dumps(result,indent=2))


if __name__=="__main__":
    check()

