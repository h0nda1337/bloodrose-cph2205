"""Check actual QEMU RGB scanouts. Do not infer a rendered UI from installed RROs."""
import argparse
from collections import Counter
from hashlib import sha256
from pathlib import Path
import json
from design import HERE, COLORS, ratio, ink, dark, copper, accent, paper, quiet

VM=HERE.parent/'recovery-volume-bundle-01/handoff/ram14/framework-advance-01'
BASE=VM/'candidate-82-ram-screen-timeout-smp'
TRIAL=VM/'candidate-88-ram-setup-palette-smp'
SEAL='182066aca666b633214bc622a1d901bb775074f8a972dc72867cae721eb58528'
HEADER=b"P6\n1080 2400\n255\n"
AREAS={
    'status':(0,100),'title':(490,720),'language':(1070,1210),
    'button':(1220,1410),'bottom':(2180,2390)
}
OLD=['#004D6C','#0C3F58','#071F2D','#FFEA00','#FFFFFF','#F0F0F3']
SWATCHES=COLORS+OLD


def read(file):
    data=file.read_bytes()
    if len(data)!=7776000+len(HEADER) or not data.startswith(HEADER):
        raise ValueError('Not a complete 1080x2400 QEMU RGB scanout')
    return data[len(HEADER):]


def region(rgb, y0, y1):
    pixels=rgb[3240*y0:3240*y1]
    counts=Counter(zip(pixels[0::3],pixels[1::3],pixels[2::3]))
    return {key:counts[tuple(bytes.fromhex(key[1:]))] for key in SWATCHES if counts[tuple(bytes.fromhex(key[1:]))]}


def inspect(rgb):
    areas={name:region(rgb,*bounds) for name,bounds in AREAS.items()}
    def get(x,y):
        i=3*(1080*y+x)
        return '#'+rgb[i:i+3].hex().upper()
    bg=[get(100,y) for y in (120,350,540,850,1120,1475,1740,1960,2210)]
    def rgbval(pixel):
        return tuple(bytes.fromhex(pixel[1:]))
    def original(pixel):
        r,g,b=rgbval(pixel)
        return b>g>r and b>=30 and r<=25
    def rose(pixel):
        r,g,b=rgbval(pixel)
        return r>g>=b and r<=132 and g<=53 and b<=27
    observed={
        'warm_gradient':all(map(rose,bg)) and len(set(bg))>=6 and rgbval(bg[0])[0]>90 and bg[-1]==ink,
        'blue_gradient':sum(map(original,bg))>=5,
        'cream_heading':areas['title'].get(paper,0)>2200,
        'orange_button':areas['button'].get(accent,0)>7200,
        'yellow_button':areas['button'].get('#FFEA00',0)>7200,
        'warm_footer':areas['bottom'].get(quiet,0)+areas['bottom'].get(paper,0)>500,
        'white_language':areas['language'].get('#FFFFFF',0)>500,
        'light_dialog':areas['language'].get('#F0F0F3',0)>32000}
    return dict(checks=observed,background=bg,counts=areas,
                main_palette_visible=all(observed[k] for k in ('warm_gradient','cream_heading','orange_button'))
                and not observed['blue_gradient'] and not observed['yellow_button'])


def audit(root):
    shots=sorted(root.glob('window-complete-*.ppm'),key=lambda p:int(p.stem.split('-')[-1]))
    by_digest={}
    frames={}
    for path in shots:
        raw=read(path)
        digest=sha256(raw).hexdigest()
        if digest not in by_digest:
            by_digest[digest]=inspect(raw)
        frames[path.name]=digest
    return dict(frames=frames,scans=by_digest)


def verify():
    if sha256((TRIAL/'smp-check.json').read_bytes()).hexdigest()!=SEAL:
        raise ValueError('Unexpected VM seal')
    data=audit(TRIAL)
    reference=inspect(read(BASE/'window-complete-145.ppm'))
    if reference['main_palette_visible'] or not reference['checks']['yellow_button'] or not reference['checks']['blue_gradient']:
        raise ValueError('Negative control no longer identifies the blue welcome page')
    visible=[name for name,key in data['frames'].items() if data['scans'][key]['main_palette_visible']]
    return dict(vm=88,baseline=82,reference=reference,displayed_in=visible,**data)


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--save',action='store_true')
    opt=ap.parse_args()
    report=verify()
    print('Frames with matching main colors:',report['displayed_in'])
    for key,row in report['scans'].items():
        print(key[:12],row['background'],[k for k,v in row['checks'].items() if v])
    if opt.save:
        if not (TRIAL/'run.json').is_file() or not report['frames']:
            raise ValueError('Guest has not finished, or no post-boot frames')
        with (HERE/'scanout88.json').open('x',encoding='utf-8') as file:
            json.dump(report,file,indent=2)
            file.write('\n')

