"""Run the real CPU queue with libpng on the host, then feed the same pixels to composer E."""
import argparse
import ctypes as c
from hashlib import sha256
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

from runpy import run_path
HERE=Path(__file__).resolve().parent
builder=run_path(str(HERE/'build.py'))
SOURCES,FLAGS,digest=(builder[k] for k in ('SOURCES','FLAGS','digest'))
ROOT = HERE.parent
sys.path[:0]=[str(ROOT/'bootanimation-early-decode-01'),str(ROOT/'ranchu-present-cost-01')]
import repack
from repack import require
import check_pixels
from render_present import baseline,instrument

U=c.c_uint
T=c.c_uint64
P=c.c_void_p
class Event(c.Structure):
    _fields_=[(n,T) for n in ('number','decode_start','ready','due','post_start','post_end')]+[('id',U)]

Decode=c.CFUNCTYPE(c.c_int, P,P,c.c_size_t,P)
Post=c.CFUNCTYPE(c.c_int, P,P,U)
Trace=c.CFUNCTYPE(None, P,c.POINTER(Event))
class Pipeline(c.Structure):
    _fields_=[('zip',c.c_char_p),('bytes',c.c_size_t),('workers',U),('pace',c.c_int),('limit',T),
              ('context',P),('decode',Decode),('post',Post),('stop',P),('trace',Trace)]

def run_movie(lib,blob,workers,pace,limit,oracle=None):
    stride=1088
    width,height=1080,2400
    pitch=stride*4
    window=c.create_string_buffer(pitch*height)
    out=c.create_string_buffer(width*4*height)
    state=[]
    failures=[]
    order=list(range(61))+[100,101]+list(range(61,100))
    wanted=(order+order[61:])[:limit]
    def decode(_,png,size,buf):
        try:
            # In-memory reader with the same tightly packed RGBA target.
            data=c.cast(png,c.c_char_p)
            image=repack.PngImage(version=1)
            ptr=c.byref(image)
            try:
                require(repack.lib.png_image_begin_read_from_memory(ptr,data,size),'png header')
                require((image.width,image.height,image.format)==(720,1612,3),'PNG format')
                require(repack.lib.png_image_finish_read(ptr,None,buf,0,None) and not image.warning_or_error,
                        'libpng decode failure')
            finally:
                repack.lib.png_image_free(ptr)
            return 0
        except BaseException as exc:
            failures.append(str(exc))
            return -1
    def post(_,buf,i):
        try:
            require(len(state)<limit and i==wanted[len(state)],'Wrong playback order')
            require(not lib.br_center(window,stride,buf),'CPU window placement')
            if oracle:
                oracle(window,pitch,out,i)
            return 0
        except BaseException as exc:
            failures.append(str(exc))
            return -1
    def trace(_,e):
        state.append({key:getattr(e.contents,key) for key,_ in Event._fields_})
    p=Pipeline(blob,len(blob),workers,pace,limit,None,Decode(decode),Post(post),None,Trace(trace))
    begin=time.monotonic_ns()
    rc=lib.br_play(c.byref(p))
    end=time.monotonic_ns()
    require(not failures and not rc and len(state)==limit,str((rc,failures,len(state))))
    gaps=[]
    for i,r in enumerate(state):
        require((r['number'],r['id'])==(i,wanted[i]),'sequence')
        require(begin<=r['decode_start']<=r['ready']<=r['post_start']<=r['post_end']<=end,'clock')
        if i:
            previous=state[i-1]
            expected=previous['post_start']+33333333+(i%3==0) if pace else 0
            require(r['due']==expected and r['post_start']>=max(r['due'],previous['post_end']),'clock pacing')
            gaps.append(r['post_start']-previous['post_start'])
    return dict(workers=workers,pace=bool(pace),count=limit,host_start_ns=begin,host_end_ns=end,
                zip_verification_to_first_post_ms=(state[0]['post_start']-begin)/1e6,
                first_to_last_start_ms=sum(gaps)/1e6,
                late_decodes=sum(r['ready']>r['due'] for r in state[1:]) if pace else None,
                median_gap_ms=statistics.median(gaps)/1e6,max_gap_ms=max(gaps)/1e6,
                median_post_ms=statistics.median(r['post_end']-r['post_start'] for r in state)/1e6,
                rows=state)

def verify(out):
    require(out.parent==HERE and not out.exists(),'Choose an unused local output')
    build=json.loads((HERE/'artifacts-01/build.json').read_bytes())
    require(all(digest(HERE/k)==v for k,v in build['sources'].items()) and
            build['sha256']==digest(HERE/'artifacts-01/libbr_movie.so'),'Rebuild after a source change')
    profile=json.loads((ROOT/'ranchu-bootanimation-cover-profile-01/comparison.json').read_bytes())
    frames={int(r['frame'].split('_')[-1].split('.')[0]):r['reference_rgb_sha256'] for r in profile['per_frame']}
    require(set(frames)==set(range(102)) and profile['zip_sha256']==repack.ARCHIVE_SHA,'Frame inventory')
    blob=repack.original()
    with tempfile.TemporaryDirectory(prefix='br-movie-cpu-') as work:
        tmp=Path(work)
        so=tmp/'testpipe.so'
        subprocess.run(['gcc',*FLAGS,'-fPIC','-shared','-pthread',*SOURCES[:3],'-o',so],cwd=HERE,check=True)
        lib=c.CDLL(str(so))
        lib.br_center.argtypes=[P,c.c_size_t,P]
        lib.br_play.argtypes=[c.POINTER(Pipeline)]
        src=tmp/'hwc3'
        baseline(src)
        instrument(src)
        ids=[]
        check=check_pixels.oracle(tmp,src,ids)
        results=[]
        def oracle(window,pitch,target,i):
            cost=c.c_double()
            rc=check(1,window,len(window),pitch,0,target,len(target),4320,1080,2400,0,c.byref(cost))
            require(rc==5,'Compositor rejected CPU input')
            raw=target.raw
            rgb=bytearray(1080*2400*3)
            for channel in range(3):
                rgb[channel::3]=raw[2-channel::4]
            require(raw[3::4]==b'\xff'*(1080*2400) and sha256(rgb).hexdigest()==frames[i],
                    'Full frame RGB mismatch '+str(i))
            results.append(i)
        actual=run_movie(lib,blob,4,False,127,oracle)
        # HWC emits table indices, while the native producer carries the
        # numeric filename suffix. Entries 61 and 62 are poweron_100 and 101.
        header=(src/'bootanimation-rgb-fingerprints.h').read_text()
        numeric=[int(line.split('poweron_')[1].split('.')[0]) for line in header.splitlines()
                 if 'poweron_' in line]
        require(sorted(numeric)==list(range(102)) and
                [numeric[i] for i in ids]==results==[r['id'] for r in actual['rows']],'Fingerprints differ')
        # Deliberately separate timing from expensive pixel validation.
        samples=[run_movie(lib,blob,w,pace,127) for w,pace in [(1,0),(4,0),(4,1)]]
    report=dict(scope='Host CPU only, including pinned ZIP hash, libpng, Python callbacks and memory window. '
                      'Excludes Android, SurfaceFlinger and the kernel. The pixel pass includes composer E and '
                      'full RGB comparison and is not a benchmark.',source=digest(Path(__file__)),
                cpus=sorted(os.sched_getaffinity(0)),libpng=repack.LIBPNG,zip_sha256=repack.ARCHIVE_SHA,
                arm64_sha256=build['sha256'],pixel_pass=actual,identical_pixels=127*1080*2400,
                compositor_indices=ids,matched_ids=results,benchmarks=samples)
    with out.open('x') as dest:
        json.dump(report,dest,indent=2)
        dest.write('\n')
    print('Matched',len(ids),'full RGB frames, unique',len(set(ids)))
    for r in samples:
        print({k:v for k,v in r.items() if k!='rows'})

if __name__=='__main__':
    a=argparse.ArgumentParser()
    a.add_argument('--output',type=Path,required=True)
    verify(a.parse_args().output.resolve())
