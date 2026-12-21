"""Read the late SetupWizard controls. Static colors do not identify a visible activity."""
from pathlib import Path
from hashlib import sha256
import re,sys,json
ROOT=Path(__file__).resolve().parent
PROJ=ROOT.parent
SIM=PROJ/'ui-setup-sim-03'

def check(p, expected):
    content=p.read_bytes()
    if sha256(content).hexdigest()!=expected:
        raise ValueError('Changed input '+p.name)
    return json.loads(content)

def base():
    layouts=check(SIM/'static-layouts.json','49ad013eef1447e83e7b3e1ef595ce1c20d9a943e615ab38348f64c818cfd16e')
    colors=check(PROJ/'ui-setup-palette-01'/'palette.json','799cb115be144807f941a1568b61ac6fd04aab094bbcf01b5df434fe5b3049e1')['colors']
    overlay=check(SIM/'signed'/'verification.json','33598053cd814d904b58417fd49fc499a977de8d5375599b6334f13e28618067')['overlays']['Moto']
    assert layouts['overlay_sha256']==overlay['sha256'] and layouts['apk_sha256']==overlay['donor_sha256']
    assert sha256((PROJ/'ui-setup-palette-01'/'design.py').read_bytes()).hexdigest()=='f201ea66f02973e4b08d63ad3247ecb092e5bd67f13adaa532a0d284ba4d3849'
    sys.path.insert(0,str(PROJ/'ui-setup-palette-01'))
    from design import ratio
    cases=[]
    for page, view in layouts['pages'].items():
        if view['layout_replaced']:continue
        for v in view['original_texts']:
            if not v.get('background'):continue
            src=v['background']
            fg=v['text']['rgb']
            for i,raw in enumerate(layouts['button_solid_colors_in_xml_order'][src]):
                color=raw.get('rgb')
                backdrop='solid'
                if raw['source']=='#00000000':
                    color=overlay['colors']['background_color']
                    backdrop='assumed page background behind transparent view'
                if not color:raise ValueError('Unresolved color '+src)
                contrast=round(ratio(fg,color),3)
                cases.append(dict(layout=page,id=v['view'],background=src,item=i,fg=fg,bg=color,
                              backdrop=backdrop,ratio=contrast,below_4_5=contrast<4.5,
                              outside_palette=[x for x in (fg,color) if x not in colors]))
    return dict(scope='Static XML, in selector order. Excludes replaced SIM layout. No runtime view, text style, alpha, icon or enabled-state confirmation. 4.5 is a design check, not an accessibility verdict.',
                overlay_sha256=overlay['sha256'],donor_sha256=overlay['donor_sha256'],cases=cases)

def main():
    data=base()
    report=ROOT/'controls-31g.json'
    assert sys.argv[1:] in ([],['--save'])
    if report.exists():
        assert json.loads(report.read_bytes())==data
    elif sys.argv[1:]:
        with report.open('x',encoding='utf8') as f:
            json.dump(data,f,indent=2)
            f.write('\n')
    seen=set()
    for row in data['cases']:
        key=(row['background'],row['fg'],row['bg'])
        if key in seen:continue
        seen.add(key)
        print(*key,row['ratio'])
    print(len(data['cases']),'cases across',len(set(r['layout'] for r in data['cases'])),'pages')
if __name__=='__main__':main()
