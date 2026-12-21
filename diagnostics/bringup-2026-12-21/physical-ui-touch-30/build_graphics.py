"""Derive a read-only /vendor/usr only for the local RAM preview. No changes to other payloads."""
from pathlib import Path
from hashlib import sha256
import sys,json,os,subprocess,base64
from tempfile import TemporaryDirectory
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
BASE=ROOT/'ui-palette-overlay-01'
def check(value, why):
    if not value:
        raise ValueError(why)
def pin(p,value):
    raw=p.read_bytes()
    check(sha256(raw).hexdigest()==value and p.resolve(strict=True)==p, str(p))
    return raw
pin(BASE/'build.py','b0701d76bb8b117cfcfc1310109582b5df89fc20952f5c7ca9e9287664fdab30')
sys.path.insert(0,str(BASE))
import build as recipe
check(Path(recipe.__file__)==BASE/'build.py','overlay import')
PARENT=BASE/'physical/overlay'
BEFORE='c952c95529be43384bd01e1a37d665f1f76e4b5b918828d70adb1d2ed52c402e'
IDC='2be0200bdd2f9d2f387759088899d1436cb27a22f5b0e5ddd68268ca0483e26e'
IDCPATH='usr/idc/touchpanel.idc'
OUT=HERE/'graphics-01'
NAME='br30-input.erofs.img'
def prepare(entries):
    idc=pin(HERE/'touchpanel.idc',IDC)
    label='u:object_r:vendor_idc_file:s0'
    wire=label.encode()+b'\0'
    meta={'security.selinux':dict(base64=base64.b64encode(wire).decode(),sha256=sha256(wire).hexdigest(),bytes=len(wire))}
    root=entries['.']
    check(len(entries)==111 and root['size']==120 and root['nlink']==7
          and all(not k.startswith('usr') for k in entries), 'Unexpected control tree')
    return entries | {
        '.':root|dict(size=135,nlink=8),
        'usr':root|dict(size=42,nlink=3),
        'usr/idc':root|dict(size=39+len('touchpanel.idc'),nlink=2),
        IDCPATH:entries['etc/audio_policy_configuration.xml'] | dict(size=len(idc),sha256=IDC,
                 mode='0444',selinux=label,xattrs=meta)
    }

def main():
    recipe.check_namespace()
    control=json.loads(pin(PARENT/'verification.json',BEFORE))
    src=PARENT/control['image']
    check(control['image_sha256']=='bde8da4c7e3e2edd7896592f756819cdf18aa4e90546860ec4ec6d99d44b6855'
          and control['offline_required'] and not control['accounts_allowed'],'Unexpected source')
    with TemporaryDirectory(dir=HERE) as d:
        stage=Path(d)/'built'
        stage.mkdir()
        wanted=prepare(control['inventory'])
        image=OUT/NAME if OUT.exists() else stage/NAME
        with recipe.mounted(src,control['image_sha256']) as original:
            old=recipe.vm.inventory(original)
            check(old['entries']==control['inventory'],'Original mismatch')
            if not OUT.exists():
                archive=Path(d)/'vendor.tar'
                with archive.open('xb') as f:
                    recipe.vm.write_tar(f,wanted,lambda n: HERE/'touchpanel.idc' if n==IDCPATH else original/n)
                subprocess.run(['mkfs.erofs','--tar=f','-b4096','-zlz4hc,9','-C4096','--preserve-mtime',
                               '-Ubb228030-e2cd-4f82-91a1-bb93c5ab35f5','-E^xattr-name-filter',image,archive],
                               check=True,stdout=subprocess.DEVNULL,env=dict(os.environ,SOURCE_DATE_EPOCH='1702768060'))
        digest=recipe.digest(image)
        with recipe.mounted(image,digest) as tree:
            new=recipe.vm.inventory(tree)
            actual=new['entries']
            for name in sorted(wanted):
                if actual.get(name)!=wanted[name]:
                    raise ValueError((name,actual.get(name),wanted[name]))
            check(actual==wanted and (tree/IDCPATH).read_bytes()==pin(HERE/'touchpanel.idc',IDC),
                  'Unexpected files or IDC content')
            delta=recipe.vm.compare(old|dict(entries=wanted),new)
            check(delta['verified'] and delta['hardlink_groups_preserved'],'Unexpected hardlink/metadata changes')
        row=dict(image=NAME,image_sha256=digest,size=image.stat().st_size,physical_execution=False,
                 control_sha256=BEFORE,control_image_sha256=control['image_sha256'],idc_sha256=IDC,
                 new_entries=['usr','usr/idc',IDCPATH],all_prior_payloads_identical=True,verified=True)
        if OUT.exists():
            check(json.loads((OUT/'verification.json').read_bytes())==row,'Changed receipt')
        else:
            (stage/'verification.json').write_text(json.dumps(row,indent=2)+'\n')
            stage.rename(OUT)
        print(row,recipe.digest(OUT/'verification.json'))
if __name__=='__main__':
    main()
