"""Build the two reviewed #31e source changes on top of the manual #31d."""
import re
from pathlib import Path
from hashlib import sha256
import screen_flags

ASSET='handoff/bootstrap_assets.generated.h'
OBS='handoff/ram14/observer.h'
HERE=Path(__file__).resolve().parent
OLD=HERE.parent/'physical-ui-route-31c'
PINS={ASSET:'1104c55436d7691d1e31ca62bf8dff7da7e9a58a2d530d9aca49ba65e6ac5d97',
      OBS:'bf30cdbd888c476240d82dfff171a377cbf7c8586a3e054c490ee8923d3ecf7e'}
HEADER='d10a77884c8ee3e42a75f4a844eff2f0f0cb5746000a9662e108251e1c867e37'
def need(ok,why):
    if not ok:
        raise ValueError(why)

def digest(data):
    return sha256(data).hexdigest()

def once(src,before,after):
    need(src.count(before)==1,'Unexpected change to reference')
    return src.replace(before,after)

def rc(data):
    prefix=b'static const unsigned char asset_7[] = {\n'
    need(data.count(prefix)==1,'RC count')
    start=data.index(prefix)+len(prefix)
    end=data.index(b'};',start)
    before=bytes(int(v,16) for v in re.findall(rb'0x([a-f0-9]{2})',data[start:end]))
    cut=before.index(b'\non property:sys.boot_completed=1 && property:ro.boot.init_rc=/bloodrose/init.rc && property:ro.boot.prjname=20295\n    start br-input-report')
    need(digest(before[:cut])=='f1f709d6a7271a5d2995ad86ab54c5b44a734e1664f3df6167b837e4943027e1',
         'Storage RC baseline')
    after=before[:cut]+screen_flags.service()
    body=b''.join(('    '+', '.join('0x%02x'%b for b in after[i:i+20])+',\n').encode()
                  for i in range(0,len(after),20))
    return once(data[:start]+body+data[end:],digest(before).encode(),digest(after).encode())

def record():
    code=(OLD/'input_record.h').read_bytes()
    need(digest(code)==HEADER and code.count(b'BRINPUT/1')==3,'Wire signature')
    return code.replace(b'BRINPUT/1',b'BRINPUT/2')

def changed(original):
    need(Path(screen_flags.__file__)==HERE/'screen_flags.py','Local flags only')
    for name,pin in PINS.items():
        need(digest(original[name])==pin,'Changed parent '+name)
    source=dict(original)
    source[ASSET]=rc(original[ASSET])
    head=(OLD/'input_record.h').read_bytes()
    wait=(HERE/'screen_wait.h').read_bytes()
    observer=once(original[OBS],head,record()+b'\n'+wait)
    source[OBS]=once(observer,b'if (final || now < brcad.barrier || now - brcad.barrier >= BR_TCH_AFTER_NS)',
                          b'if (br_screen_finish(final, now))')
    need({k for k in source if source[k]!=original[k]}==set(PINS) and
         source[OBS].split(b'static int brcad_wait(')[1]==original[OBS].split(b'static int brcad_wait(')[1],
         'Supervisor must not change')
    return source
