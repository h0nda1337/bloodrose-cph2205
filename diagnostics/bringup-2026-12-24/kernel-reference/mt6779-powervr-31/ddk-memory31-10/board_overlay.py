"""One recovery-only MT6779 change for the native power controller.
Stock GED depends on the absent legacy gpufreq driver. It is not a power rail.
"""
import sys,struct,json,subprocess as sp,hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
HERE=Path(__file__).resolve().parent
LAB=HERE.parent
REF=LAB.parent
TOUCH=REF/'cph2205-ft3518-touch-dt-04'
BASE=REF/'cph2205-ft3518-transport-02/physical01/recovery.img'
PARSER=REF.parent/'probe-source/inspect_platform.py'
STOCK_DTB='f07365003a67517551c502d77eb45229a8b299d21a39e57b76d8be316f0f52cf'
OLD_TABLE='a76921374626cf43cbb7aa98bbcc6b0ec6fbbe1c5eb753d0df6d480c8ee4586d'
OLD_OVERLAY='d6d7c534e9c4d4c2e9e22996922d15c2a8df7da5a353293d33f6161b727d4372'
GPU='/soc/mfg_lorne@13000000'
GED='/soc/ged'
FREQ='/soc/gpufreq'
NEW='/fragment@82'

def require(v,msg):
    if not v:
        raise ValueError(msg)

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def checked(p,h):
    require(p.resolve(strict=True)==p and p.is_file(),p.name)
    raw=p.read_bytes()
    require(sha(raw)==h,'Input '+p.name)
    return raw

checked(PARSER,'7186c1ec944fea98f94710bde79a74f465ec5799cbf1ec41737f053e58d1b6d8')
sys.path.insert(0,str(PARSER.parent))
import inspect_platform as dt
require(Path(dt.__file__).resolve()==PARSER,'FDT reader')

def replace(raw,overlay):
    require(sha(raw)==OLD_TABLE,'Wrong touch overlay table')
    n,p,*meta=struct.unpack_from('>8I',raw,320)
    require(n+p==len(raw) and meta==[9,0,20291,65535,0,0] and
            sha(raw[p:])==OLD_OVERLAY,'Entry 9')
    assets=dt.parse_fdt(raw[p:])
    require(NEW not in assets,'Fragment collision')
    assets[NEW]={'target-path':GED.encode()+b'\0'}
    assets[NEW+'/__overlay__']={'status':b'disabled\0'}
    require(dt.parse_fdt(overlay)==assets,'Unexpected overlay change')
    table=bytearray(raw[:p]+overlay)
    struct.pack_into('>I',table,4,len(table))
    struct.pack_into('>I',table,320,len(overlay))
    return bytes(table)

def merged(before,after):
    old=dt.parse_fdt(before)
    require(old[GPU]['ged-supply']==old[GED]['phandle'] and
            old[GED]['gpufreq-supply']==old[FREQ]['phandle'] and
            set(old[GED])=={'compatible','gpufreq-supply','phandle'} and
            old[GED]['compatible']==b'mediatek,ged\0' and
            old[GPU]['compatible']==b'mediatek,lorne\0' and
            old[FREQ]['compatible']==b'mediatek,mt6779-gpufreq\0','Unexpected supply graph')
    users=[(n,k) for n,props in old.items() for k,v in props.items()
           if k.endswith('-supply') and v==old[GED]['phandle']]
    require(users==[(GPU,'ged-supply')],'Unrelated consumer')
    old[GED]['status']=b'disabled\0'
    require(old==dt.parse_fdt(after),'Unrelated change to merged DT')
    return len(old),sum(len(n) for n in old.values())

def build(label):
    require(label in ['power-dt-01','power-dt-02'],'label')
    checked(BASE,'8dd10ed7eb13b400e060e139b75e8a877c253fff356c2dd2f79d505e71d19a91')
    bases,geometry=dt.dtbs_from_boot(BASE)
    require(len(bases)==geometry['entries']==1,'DTB container')
    table=checked(TOUCH/'recovery-dtbo.table',OLD_TABLE)
    touch=checked(TOUCH/'DT04-overlay-09-ft3518-touch.dtbo',OLD_OVERLAY)
    dest=LAB/'private'/label
    require(not dest.exists(),'Fresh destination')
    with TemporaryDirectory() as temp:
        work=Path(temp)
        def cmd(*args):
            sp.run(args,cwd=work,check=True,stdin=sp.DEVNULL)
        (work/'base.dtb').write_bytes(bases[0])
        (work/'old.dtbo').write_bytes(touch)
        (work/'new.dtbo').write_bytes(touch)
        cmd('fdtput','-c','new.dtbo',NEW)
        cmd('fdtput','-c','new.dtbo',NEW+'/__overlay__')
        cmd('fdtput','-t','s','new.dtbo',NEW,'target-path',GED)
        cmd('fdtput','-t','s','new.dtbo',NEW+'/__overlay__','status','disabled')
        for name in ['old','new']:
            cmd('fdtoverlay','-i','base.dtb','-o',name+'.dtb',name+'.dtbo')
        overlay=(work/'new.dtbo').read_bytes()
        raw=replace(table,overlay)
        old=(work/'old.dtb').read_bytes()
        new=(work/'new.dtb').read_bytes()
        nodes,props=merged(old,new)
    rec=dict(label=label,builder=sha(Path(__file__).read_bytes()),old_table=OLD_TABLE,
             base_dtb=STOCK_DTB,old_overlay=OLD_OVERLAY,overlay=sha(overlay),table=sha(raw),
             old_merged=sha(old),new_merged=sha(new),nodes=nodes,properties=props,
             changed_entries=[9],changed_properties={GED+'/status':'disabled'})
    dest.mkdir()
    for name,data in [('entry9.dtbo',overlay),('recovery-dtbo.table',raw),('touch.dtb',old),('driver.dtb',new)]:
        (dest/name).write_bytes(data)
    out=dest/'verification.json'
    out.write_text(json.dumps(rec,indent=2)+'\n')
    print(sha(out.read_bytes()),sha(raw),nodes,props)

if __name__=='__main__':
    build(sys.argv[1])
