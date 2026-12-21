"""Offline comparison of visible Binder/Parcel call sites. Never export donor instructions."""
from pathlib import Path
import argparse
import hashlib,json,re,subprocess,os,tempfile
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
ELF={
  'moto': ('erofs-vndk31-tar-03/system_a-vndk31-experimental.erofs.img','system/lib64/libgui.so','28a7273c56ee603c49cece46d1d6bb14b7d67eb05864e3c832b5cccd68bc34db'),
  'cf': ('software-egl-cuttlefish-01/surfaceflinger-private-callback-compat-01/surfaceflinger-private-libgui.erofs.img','hw/bloodrose-libgui.so','a97768dbe5e14c88ad3988a1325e47194212fb257199e6cab88c42c92d006c52'),
}
WANT=re.compile(r'::(WindowInfo|WindowInfosUpdate|WindowInfosListenerInfo|DisplayInfo|WindowInfoHandle|LayerMetadata|InputWindowCommands|FocusRequest|LayerState|layer_state_t)::(readFromParcel|writeToParcel|read|write)\(|::(BpSurfaceComposer|BnSurfaceComposer|BpWindowInfosListener|BnWindowInfosListener)::(onTransact|setTransactionState|addWindowInfosListener|onWindowInfosChanged)\(')
def dump(lib,name):
    items={}
    if hashlib.sha256(lib.read_bytes()).hexdigest()!=ELF[name][2]:
        raise ValueError('Wrong graphics client')
    result=subprocess.check_output(['llvm-nm-19','-DC','-S','--defined-only',lib],text=True)
    for row in result.splitlines():
        m=re.match(r'^(\w+)\s+(\w+)\s+. (.+)',row)
        if not m or 'thunk to ' in m[3] or not (g:=WANT.search(m[3])):continue
        key='_'.join(i for i in g.groups() if i)
        base,size=int(m[1],16),int(m[2],16)
        out=subprocess.check_output(['llvm-objdump-19','-dC','--no-show-raw-insn','--start-address='+str(base),'--stop-address='+str(base+size),lib],text=True)
        calls=[x.split(' <',1)[1].split('@plt')[0].strip('>').replace('android::','') for x in out.splitlines() if re.search(r'\sbl?\s.+ <',x)]
        items[key]=dict(bytes=size,calls=calls)
    return items
def inspect():
    if os.readlink('/proc/1/ns/mnt')==os.readlink('/proc/self/ns/mnt') or os.geteuid():
        raise RuntimeError('Private WSL mount namespace required')
    result={}
    for name,(image,member,pin) in ELF.items():
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run(['mount','-t','erofs','-o','ro,loop,noexec,nosuid,nodev',ROOT/image,temp],check=True)
            try:result[name]=dump(Path(temp)/member,name)
            finally:subprocess.run(['umount',temp],check=True)
    return result

def parcel_calls(item):
    return [s for s in item['calls'] if '+0x' not in s and ('Parcel' in s or 'Binder' in s)]

def compare():
    tables=inspect()
    items={}
    for key in ('WindowInfo','WindowInfosUpdate','DisplayInfo','WindowInfosListenerInfo','FocusRequest',
                'LayerMetadata','InputWindowCommands','layer_state_t'):
        for op in ('read','write'):
            label=key+'_'+op
            if label not in tables['moto']:
                label+='FromParcel' if op=='read' else 'ToParcel'
            left,right=(parcel_calls(tables[x][label]) for x in ('moto','cf'))
            if not left or left!=right:
                raise ValueError('Different or missing reference calls in '+label)
            items[label]=dict(calls=len(left),ordered_symbols_sha256=hashlib.sha256(
                json.dumps(left,separators=(',',':')).encode()).hexdigest())
    return dict(inputs={k:v[2] for k,v in ELF.items()},matches=items,
                limitation='Only named Binder and Parcel calls. Inline serialization, flags and data are not checked.')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--save',action='store_true')
    result=compare()
    if parser.parse_args().save:
        target=HERE/'parcel-calls.json'
        data=(json.dumps(result,indent=2,sort_keys=True)+'\n').encode()
        if target.exists():
            if target.read_bytes()!=data:
                raise ValueError('Changed report')
        else:
            with target.open('xb') as stream:
                stream.write(data)
    print('Ordered call lists matched',len(result['matches']))
