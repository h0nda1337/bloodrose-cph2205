"""Build two code-free local static RROs for Android 14. Run under unshare -m."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json, os, re, shutil, struct, subprocess, zipfile
from design import HERE, COLORS, SPECS, generate, ratio, accent, paper, quiet, ink, dark, copper

TOOLS=Path('/opt/bloodrose/tools/palette-signing')
SIGNER=TOOLS/'usr/share/java/apksigner.jar'
KEYS=TOOLS/'local-signing'
FRAMEWORK=Path('/opt/bloodrose/erofs-vndk31-01/tree-vndk31/system/framework/framework-res.apk')
ROOT=HERE.parent

def run(*args):
    return subprocess.check_output(args,text=True)

def need(ok,why):
    if not ok: raise ValueError(why)

def sha(path):
    return sha256(path.read_bytes()).hexdigest()

def keypair():
    if not KEYS.exists():
        KEYS.mkdir(mode=0o700)
        prev=os.umask(0o077)
        try:
            subprocess.run(['openssl','req','-newkey','rsa:3072','-nodes','-x509','-sha256',
                            '-subj','/CN=BloodRose local setup previews/','-days','3650',
                            '-keyout',KEYS/'key.pem','-out',KEYS/'cert.pem'],check=True,stderr=subprocess.PIPE)
            run('openssl','pkcs8','-topk8','-nocrypt','-in',KEYS/'key.pem','-outform','DER','-out',KEYS/'key.pk8')
        finally:
            os.umask(prev)
    for name in ['key.pk8','cert.pem']:
        key=KEYS/name
        need(key.is_file() and key.resolve()==key and not (key.stat().st_mode & 0o077),'Unprotected local key')
    return KEYS/'key.pk8',KEYS/'cert.pem'

@contextmanager
def donor(image):
    with TemporaryDirectory() as p:
        run('mount','-t','erofs','-o','ro,loop,nodev,nosuid,noexec',image,p)
        try: yield Path(p)
        finally: run('umount',p)

def aligned(source,dest):
    with zipfile.ZipFile(source) as src,zipfile.ZipFile(dest,'x') as dst:
        for ent in src.infolist():
            need(ent.filename in ('AndroidManifest.xml','resources.arsc') or
                 re.fullmatch('res/(color|drawable)/[a-z0-9_]+[.]xml',ent.filename),'Unexpected payload')
            e=zipfile.ZipInfo(ent.filename,(2009,1,1,0,0,0))
            if ent.filename=='resources.arsc':
                mod=(-(dst.fp.tell()+30+len(ent.filename)))%4
                e.extra=struct.pack('<HH',0xd935,4+mod)+struct.pack('<H',4)+bytes(mod+2)
                e.compress_type=zipfile.ZIP_STORED
            else:
                e.compress_type=zipfile.ZIP_DEFLATED
            dst.writestr(e,src.read(ent))

def build(name,original,key,cert,output,work):
    target,pin=SPECS[name]
    need(sha(original)==pin,'Unexpected donor')
    inventory=run('aapt2','dump','resources',original)
    base=output/'source'/name
    spec=generate(name,inventory,base)
    flat=work/(name+'.zip')
    raw=work/(name+'-raw.apk')
    ready=work/(name+'-aligned.apk')
    signed=output/('BloodRose'+name+'.apk')
    run('aapt2','compile','--dir',base/'res','-o',flat)
    run('aapt2','link','--manifest',base/'AndroidManifest.xml','--min-sdk-version','29',
        '--target-sdk-version','34','-I',FRAMEWORK,'--no-resource-deduping','--no-resource-removal',
        '--no-auto-version','-o',raw,flat)
    aligned(raw,ready)
    sign=['java','-jar',SIGNER]
    run(*sign,'sign','--key',key,'--cert',cert,'--v1-signing-enabled','false','--v2-signing-enabled','true',
        '--v3-signing-enabled','true','--v4-signing-enabled','false','--out',signed,ready)
    info=run(*sign,'verify','--verbose','--print-certs','--min-sdk-version','24',signed)
    run(*sign,'verify','--min-sdk-version','34','--max-sdk-version','34',signed)
    for version in (2,3):
        need(re.search(fr'Verified using v{version} scheme .*: true',info),'Invalid signing block')
    badge=run('aapt2','dump','badging',signed)
    manifest=run('aapt2','dump','xmltree','--file','AndroidManifest.xml',signed)
    need(f"targetPackage='{target}' priority='999' isStatic='true'" in badge and
         ("package: name='"+spec["package"]+"'") in badge and
         'uses-permission' not in badge and re.search(r'hasCode\([^)]+\)=false',manifest),'Wrong scope')
    with zipfile.ZipFile(signed) as apk:
        ent=apk.getinfo('resources.arsc')
        need(ent.compress_type==0 and (ent.header_offset+30+len(ent.filename)+len(ent.extra))%4==0
             and all(not f.endswith(('.dex','.so')) for f in apk.namelist()),'Misaligned or executable APK')
    linked=run('aapt2','dump','resources',signed)
    for attr,hexcolor in spec['colors'].items():
        found=re.search(r'resource \w+ color/'+attr+r'\n((?:      .+\n)+)',linked)
        need(found and all(('#ff'+hexcolor[1:].lower()) in entry for entry in found[1].splitlines()),
             'Missing color '+attr)
    gradient=run('aapt2','dump','xmltree','--file','res/'+('drawable/welcome_bg_0' if name=='Moto' else 'color/bloodrose_halo')+'.xml',signed)
    need(all('#ff'+c[1:].lower() in gradient for c in COLORS[:9]),'Missing gradient stop')
    need(set(spec['colors'].values())|set(COLORS[:9])==set(COLORS),'Wrong palette')
    spec.update(sha256=sha(signed),donor_sha256=pin,signature_v2_v3=True,
                cert_sha256=re.search(r'certificate SHA-256 digest: (\w+)',info)[1],
                names=len(spec["colors"]),code=False,permissions=[])
    return signed,spec

def main():
    out=HERE/'signed'
    need(not out.exists(),'Existing build retained')
    need(sha(SIGNER)=='b545f2e247e44364e59e19057da0af10499b83c10113c50c7bd1508ed3ff018f'
         and sha(FRAMEWORK)=='78ae5f79ce62efbda1b35f12a09c051ea5f37c6c9af62b479266f895c59fca39','Build inputs changed')
    key,cert=keypair()
    ratios={a+'/'+b:round(ratio(a,b),2) for a,b in [(paper,copper),(accent,ink),(quiet,dark),(accent,dark)]}
    need(min(ratios.values())>=4.5,'Insufficient text contrast')
    with TemporaryDirectory(dir=HERE,prefix='.overlay-') as dst, TemporaryDirectory() as scratch:
        stage=Path(dst)/'signed'
        files={}
        details={}
        for name,sub,apk in [('Moto','erofs-vndk31-tar-03/system_a-vndk31-experimental.erofs.img',
                               'system/priv-app/MotoSetupWizard/MotoSetupWizard.apk'),
                              ('Google','donor/system_ext_a.img','priv-app/SetupWizard/SetupWizard.apk')]:
            with donor(ROOT/sub) as mount:
                f,record=build(name,mount/apk,key,cert,stage,Path(scratch))
                files[f.name]=sha(f)
                details[name]=record
        need(len({d["cert_sha256"] for d in details.values()})==1,'Different test keys')
        for file,content in [('verification.json',dict(overlays=details,contrast=ratios,colors=COLORS)),
                             ('manifest.json',dict(files=files))]:
            (stage/file).write_text(json.dumps(content,indent=2)+'\n')
        print(sha(stage/'manifest.json'),files,ratios)
        stage.rename(out)

if __name__=='__main__':
    main()

