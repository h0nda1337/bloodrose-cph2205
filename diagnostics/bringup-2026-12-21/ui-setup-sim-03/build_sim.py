"""Local resource-only Motorola SIM page. The donor package and app code are unchanged."""
from pathlib import Path
import re,struct,zipfile,json,shutil,io,sys,importlib.util
from hashlib import sha256
from unittest.mock import patch
from html import escape
from contextlib import redirect_stdout
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
OLD=ROOT/'ui-setup-contrast-02'
SIGN=HERE/'signed'
def need(ok,msg):
    if not ok:raise ValueError(msg)
def pin(p,h):
    need(p.resolve(strict=True)==p and sha256(p.read_bytes()).hexdigest()==h,str(p))
pin(OLD/'build_contrast.py','81b5969c011f96377b39837abbea9e7ad9528e4a1a7c508446865b9a262f2cf2')
pin(OLD/'signed/verification.json','76674b407fb3951a6a925cdcf523860864b28dc3cfbfc7ceca18121a0f435630')
pin(OLD/'signed/manifest.json','0985f1c6e2e1ce271cbb59a3bfac995426611075219433d0021d15b757526815')
sys.path.insert(0,str(OLD))
import build_contrast as ctrl
B=ctrl.builder
MOTO=Path('/opt/bloodrose/erofs-vndk31-01/tree-vndk31/system/priv-app/MotoSetupWizard/MotoSetupWizard.apk')
SIM='activity_moto_sim_card_graphic'
LAYOUT='res/layout/'+SIM+'.xml'
IDS=['sim_title','sim_summary','sim_image','sim_graphic','cancel']
ATTR=['lottie_loop','lottie_autoPlay']
KEYS=dict(br_sim_title='setup_connect_mobile_network_title',br_sim_summary='setup_animated_desc',br_sim_skip='setup_skip')
NS=ctrl.design.NS
def xml(apk,n):
    return B.run('aapt2','dump','xmltree','--file',n,apk)
def strings(entries,name):
    lines=entries['string/'+name].split('\n',1)[1]
    lines=re.sub(r'(?m)^  type [a-z]+ id=[a-f0-9]+ entryCount=[0-9]+\n?\Z','',lines)
    parts=re.split(r'^      \(([^)]*)\) ',lines,flags=re.M)
    out={}
    for locale,value in zip(parts[1::2],parts[2::2],strict=True):
        v=value.rstrip('\n')
        need(len(v)>2 and v.startswith('"') and v.endswith('"') and not any(c in v[1:-1] for c in ('"','\\'))
            and re.fullmatch(r'[a-zA-Z0-9+-]*',locale) and locale not in out,'Unexpected literal '+name+' '+locale)
        out[locale]=v[1:-1].replace('\n      ','\n')
    need(len(out)==62 and '' in out and set(('es','es-r419','es-rUS'))<=set(out),'Translations '+name)
    return out
def textfiles(output,table):
    texts={k:strings(table,v) for k,v in KEYS.items()}
    need(all(set(t)==set(texts['br_sim_title']) for t in texts.values()),'Language table mismatch')
    for config in sorted(texts['br_sim_title']):
        folder_tag=('b+'+config.replace('-r','+')) if config=='es-r419' or re.fullmatch('[a-z]{3}-r[A-Z]{2}',config) else config
        folder=output/'res'/('values'+('-'+folder_tag if folder_tag else ''))
        folder.mkdir(parents=True,exist_ok=True)
        lines=['<resources>']
        for k,v in texts.items():
            msg=escape(v[config],quote=False).replace('\n','\\n')
            lines.append(f'    <string name="{k}" formatted="false">"{msg}"</string>')
        (folder/'br_locales.xml').write_text('\n'.join(lines+['</resources>','']),encoding='utf8')
def targets(spec):
    return (['layout/'+SIM]+['id/'+i for i in IDS]+['attr/'+a for a in ATTR]+
            ['drawable/welcome_bg','drawable/welcome_bg_0']+['color/'+c for c in sorted(spec['colors'])])
def generate(name,inventory,output):
    meta=ctrl.generate(name,inventory,output)
    if name!='Moto':return meta
    pin(MOTO,B.SPECS['Moto'][1])
    table=ctrl.entries(inventory)
    source=xml(MOTO,LAYOUT)
    need('textColor(0x01010098)=#ff000000' in source and source.count('=#ff000000')==2 and
         'app:id/' not in source and 'com.airbnb.lottie.LottieAnimationView' in source,'SIM donor layout')
    for key in targets(meta):
        need(key in table,'Missing donor resource '+key)
        if key.startswith(('id/','attr/')):
            need(table[key].split()[0] in source,'Missing view or attribute '+key)
    textfiles(output,table)
    for p in sorted((HERE/'res').rglob('*.xml')):
        q=output/p.relative_to(HERE)
        q.parent.mkdir(exist_ok=True,parents=True)
        with q.open('xb') as out:out.write(p.read_bytes())
    m=output/'AndroidManifest.xml'
    src=m.read_text()
    need(src.count('android:isStatic="true"')==1,'Manifest')
    m.write_text(src.replace('android:isStatic="true"','android:isStatic="true" android:resourcesMap="@xml/br_overlays"'))
    dst=output/'res/xml/br_overlays.xml'
    dst.parent.mkdir()
    dst.write_text('\n'.join(['<overlay>']+[f'    <item target="{n}" value="@{n}"/>' for n in targets(meta)]+['</overlay>','']))
    meta.update(layout=SIM,view_ids=IDS,app_attrs=ATTR,locale_count=62)
    return meta
def aligned(source,dest):
    # Retain the alignment and scope checks. Only the one reviewed layout and map are added.
    with zipfile.ZipFile(source) as src,zipfile.ZipFile(dest,'x') as dst:
        for ent in src.infolist():
            need(ent.filename in ('AndroidManifest.xml','resources.arsc',LAYOUT,'res/xml/br_overlays.xml')
                 or re.fullmatch('res/(color|drawable)/[a-z0-9_]+[.]xml',ent.filename),'Unexpected file')
            item=zipfile.ZipInfo(ent.filename,(2009,1,1,0,0,0))
            if ent.filename=='resources.arsc':
                mod=(-(dst.fp.tell()+30+len(ent.filename)))%4
                item.extra=struct.pack('<HH',0xd935,4+mod)+struct.pack('<H',4)+bytes(mod+2)
                item.compress_type=zipfile.ZIP_STORED
            else:item.compress_type=zipfile.ZIP_DEFLATED
            dst.writestr(item,src.read(ent))
def verify():
    old=json.loads((OLD/'signed/verification.json').read_bytes())
    now=json.loads((SIGN/'verification.json').read_bytes())
    files=json.loads((SIGN/'manifest.json').read_bytes())['files']
    need(old['colors']==now['colors'] and old['overlays']['Google']==now['overlays']['Google'],'Google overlay changed')
    for name in ('Moto','Google'):
        prev,q=old['overlays'][name],now['overlays'][name]
        p=SIGN/('BloodRose'+name+'.apk')
        pin(p,q['sha256'])
        pin(p,files[p.name])
        B.run('java','-jar',B.SIGNER,'verify','--min-sdk-version','34',p)
        need(not q['code'] and not q['permissions'] and q['cert_sha256']==prev['cert_sha256']
           and q['colors']==prev['colors'] and q['donor_sha256']==prev['donor_sha256'],'Unexpected scope')
    pin(MOTO,B.SPECS['Moto'][1])
    p=SIGN/'BloodRoseMoto.apk'
    orig=ctrl.entries(B.run('aapt2','dump','resources',MOTO))
    table=ctrl.entries(B.run('aapt2','dump','resources',p))
    mapping=xml(p,'res/xml/br_overlays.xml')
    layout=xml(p,LAYOUT)
    need('resourcesMap' in xml(p,'AndroidManifest.xml') and layout.count('=#ff000000')==0
        and all('textColor(0x01010098)=#ff'+c in layout for c in ('f2e6df','c3aaa0','030100'))
        and 'com.airbnb.lottie.LottieAnimationView' in layout,'Missing SIM colors or layout')
    expected=targets(now['overlays']['Moto'])
    need(mapping.count('E: item ')==len(expected),'Item count')
    for key in expected:
        rid=table[key].split()[0]
        need('target="'+key+'"' in mapping and 'value=@'+rid in mapping,'Map '+key)
        if key.startswith(('id/','attr/')):
            need(rid in layout,'Layout binding '+key)
    for short,name in KEYS.items():
        need(strings(orig,name)==strings(table,short) and table['string/'+short].split()[0] in layout,'Translations '+name)
    for x in (HERE/'res').rglob('*.xml'):
        pin(SIGN/'source/Moto'/x.relative_to(HERE),B.sha(x))
    print('SIM overlay',B.sha(SIGN/'manifest.json'),'report',B.sha(SIGN/'verification.json'),
          'Moto',B.sha(p),'map',len(expected),'translations',len(KEYS)*62,flush=True)
    return B.sha(SIGN/'manifest.json')
def main(args):
    need(args in (['build'],['verify'],['vm'],['vm','--verify'],['physical'],['physical','--verify']),'Unexpected arguments')
    if args==['build']:
        with patch.multiple(B,HERE=HERE,generate=generate,aligned=aligned):
            B.main()
    manifest=verify()
    if args[0] in ('vm','physical'):
        m=ctrl.load('br_sim_image',ctrl.OVERLAY)
        with patch.multiple(m,HERE=HERE,SIGN=SIGN),redirect_stdout(io.StringIO()):
            m.run(args[0],None,manifest,len(args)==2)
        folder=HERE/args[0]
        rec=folder/'overlay/verification.json'
        info=json.loads(rec.read_bytes())
        print(args[0],'receipt',B.sha(rec),'manifest',B.sha(folder/'manifest.json'),'image',info['image_sha256'])
if __name__=='__main__':main(sys.argv[1:])
