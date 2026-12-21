"""Local, code-free SetupWizard contrast test. No change to the Android framework."""
from pathlib import Path
from hashlib import sha256
from unittest.mock import patch
from importlib.util import spec_from_file_location, module_from_spec
from contextlib import redirect_stdout
import io, json, re, sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
OLD=ROOT/'ui-setup-palette-01'
OVERLAY=ROOT/'ui-palette-overlay-01/build.py'
SIGN=HERE/'signed'
def need(ok, msg):
    if not ok:
        raise ValueError(msg)
def check(p, h):
    need(p.resolve(strict=True)==p and sha256(p.read_bytes()).hexdigest()==h, 'Source changed '+str(p))
def load(name,p):
    spec=spec_from_file_location(name,p)
    mod=module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

check(OLD/'build.py','3a6a50104fd64ba328a3cc5ae9e67b5bfccccd5cea900fc35d2251e8c31ed973')
check(OLD/'design.py','f201ea66f02973e4b08d63ad3247ecb092e5bd67f13adaa532a0d284ba4d3849')
check(OLD/'signed/manifest.json','b3d7cc02d2dea24377f9e8d1e08469082a1c3ea1b86afdfe741583048f0b9d80')
check(OLD/'signed/verification.json','f529a1f0295ab064632825050bff4863ee0e45034d47146a5984dabefa6fde23')
check(OVERLAY,'b0701d76bb8b117cfcfc1310109582b5df89fc20952f5c7ca9e9287664fdab30')
sys.path.insert(0,str(OLD))
import design as design
builder=load('br_setup_builder',OLD/'build.py')
old_generate=builder.generate
APP_STYLE='Platform.V25.AppCompat.Light'
PROPERTIES={'colorForeground':design.paper,'colorBackground':design.ink,
            'colorBackgroundFloating':design.dark,'colorButtonNormal':design.surface,
            'textColorPrimary':'@color/bloodrose_primary','textColorSecondary':'@color/bloodrose_secondary'}
def entries(inventory):
    result={}
    for block in re.split(r'(?m)^    resource ',inventory)[1:]:
        name=block.split()[1]
        need(name not in result,'Duplicate name in table')
        result[name]=block
    return result

def check_donor(inventory):
    table=entries(inventory)
    keys={b.split()[0]:k for k,b in table.items()}
    colors=table['style/'+APP_STYLE]
    need(colors.count('(style)')==1 and 'size=0 parent=0x01030241' in colors,'Unexpected parent style')
    sources=[]
    for k in ['SudGlifHeaderTitle','SudGlifHeaderTitleMaterialYou','SudGlifDescription','SudGlifDescriptionMaterialYou']:
        need('0x01010098=?0x01010036' in table['style/'+k],'Text color binding changed')
    name='style/SudThemeGlifV4.Light'
    while name in table and len(sources)<30:
        src=table[name]
        need(name not in sources and not re.search(r'0x0101003[068]=',src),'Unexpected foreground override')
        sources.append(name)
        link=re.search(r'parent=(style/[\w.]+|0x[0-9a-f]+)',src)
        if not link:break
        name=keys.get(link[1],link[1])
    need(sources[-1]=='style/'+APP_STYLE and name=='0x01030241','Changed parent chain')
    need('0x01010031=@color/sud_glif_background_color_light' in table['style/SudThemeGlifV2.Light'],
         'Unexpected background binding')
    return sources

def generate(name,inventory,output):
    spec=old_generate(name,inventory,output)
    if name!='Google':
        return spec
    chain=check_donor(inventory)
    for role,color in [('primary',design.paper),('secondary',design.quiet)]:
        path=output/'res/color'/('bloodrose_'+role+'.xml')
        with path.open('x',encoding='utf8') as f:
            f.write(f'''<selector xmlns:android="{design.NS}">
    <item android:state_enabled="false" android:color="{design.quiet}" android:alpha="0.65"/>
    <item android:color="{color}"/>
</selector>
''')
    lines=['<resources>',f'    <style name="{APP_STYLE}" parent="@android:style/Theme.Material.Light.NoActionBar">']
    for prop,val in PROPERTIES.items():
        lines.append(f'        <item name="android:{prop}">{val}</item>')
    lines.extend(['    </style>','</resources>',''])
    with (output/'res/values/contrast.xml').open('x',encoding='utf8') as f:
        f.write('\n'.join(lines))
    spec.update(foreground_fallback=PROPERTIES, theme_chain=chain)
    return spec

def validate():
    prev=json.loads((OLD/'signed/verification.json').read_bytes())
    data=json.loads((SIGN/'verification.json').read_bytes())
    files=json.loads((SIGN/'manifest.json').read_bytes())['files']
    need(prev['colors']==data['colors']==design.COLORS and
         prev['overlays']['Moto']==data['overlays']['Moto'],'Original Motorola overlay changed')
    for tag in ('Moto','Google'):
        d=data['overlays'][tag]
        need(d['colors']==prev['overlays'][tag]['colors'] and not d['code'] and not d['permissions']
             and d['cert_sha256']==prev['overlays'][tag]['cert_sha256'],'Resource scope changed')
        path=SIGN/('BloodRose'+tag+'.apk')
        check(path,d['sha256'])
        check(path,files[path.name])
        builder.run('java','-jar',builder.SIGNER,'verify','--min-sdk-version','34',path)
    pkg=SIGN/'BloodRoseGoogle.apk'
    need(files[pkg.name]!=prev['overlays']['Google']['sha256'],'Overlay did not change')
    st=entries(builder.run('aapt2','dump','resources',pkg))
    app=st['style/'+APP_STYLE]
    need('size=6 parent=0x01030241' in app and all('#ff'+x[1:].lower() in app for x in PROPERTIES.values() if x.startswith('#')),
         'Compiled style lost its parent or colors')
    for name,key,col in [('primary','0x01010036',design.paper),('secondary','0x01010038',design.quiet)]:
        selector='bloodrose_'+name
        need(key+'=@color/'+selector in app,'Selector reference missing')
        tree=builder.run('aapt2','dump','xmltree','--file','res/color/'+selector+'.xml',pkg)
        need('state_enabled(0x0101009e)=false' in tree and '#ff'+col[1:].lower() in tree,'Wrong selector')
    return builder.sha(SIGN/'manifest.json')

def main(args):
    need(args in (['build'],['verify'],['vm'],['vm','--verify'],['physical'],['physical','--verify']),'Select build, verify or image')
    if args==['build']:
        with patch.multiple(builder,HERE=HERE,generate=generate):
            builder.main()
    pin=validate()
    print('RRO',pin,'proof',builder.sha(SIGN/'verification.json'),flush=True)
    if args[0] not in ('vm','physical'):
        return
    profile=args[0]
    m=load('br_setup_erofs',OVERLAY)
    with patch.multiple(m,HERE=HERE,SIGN=SIGN),redirect_stdout(io.StringIO()):
        m.run(profile,None,pin,len(args)==2)
    folder=HERE/profile
    rec=folder/'overlay/verification.json'
    info=json.loads(rec.read_bytes())
    print(profile,'receipt',builder.sha(rec),'manifest',builder.sha(folder/'manifest.json'),'image',info['image_sha256'])

if __name__=='__main__':
    main(sys.argv[1:])
