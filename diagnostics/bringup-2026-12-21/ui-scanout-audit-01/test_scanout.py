"""Host-only comparison of the scanout pixel path on the sealed VM 39 and CPH2205 #22 sources."""
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import ctypes as c
import json, os, re, subprocess

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
VM=ROOT/'recovery-volume-bundle-01/handoff/ram14/framework-advance-01/candidate-39-ram-audio'
E=ROOT/'ranchu-cover-vector-01'
P=ROOT/'ranchu-bootanimation-cover-profile-01'
HWC=Path('/opt/bloodrose/build/ranchu-bootanimation-scanout-palette-17088453-01/source/goldfish-opengl/system/hwc3')
W,H=1080,2400
ROW=3*W
HEADER=b'P6\n1080 2400\n255\n'
SOURCES={
    VM/'run.json':'f42df55aef5cf8eef16f771175c0615623c65b24b1dc382ea26866172d7672e3',
    VM/'guest-console.log':'d22abf2d256da35a59e0867cb5f5a95117ff6dadb1d519f9a4fdf3d159038baf',
    VM/'run_candidate_34.py.snapshot':'d2efe9cf3d6d13d22488bee13de44cb05cc8c1ba8cec91b9cdcd73ff3789554f',
    E/'artifacts-01/build.json':'d3720bbae17fcffd9d11af46e817f3b93d96e60abfcb9454178d2639c71298a3',
    E/'test_copy.cpp':'5a9851c44f2a9799e2e731efe20a2debd4b21c329c8f68b44d058b4627dfd455',
    P/'comparison.json':'453583dc45769f7a3e536de25230f6bc329847ca0ece4a7c8652ecbc20472e1d',
    P/'artifacts-01/review-source/BootScanoutPalette.h':'a6a2ba1797aefad9c7f5aae05cf9d923de83600e6956fca39dd629fbbe0fa569',
    P/'artifacts-01/review-source/BootMovieCover.h':'f1a12b83ce5e04ba7d77378076c7dcb311ee845c5f304344722aea048a69828a',
    P/'artifacts-01/review-source/MovieSystemSha256.h':'f2ad8a7e6e2962064126ff051ba40a61343535cdfdce7e9e0f4ceb492a1a3893',
    HWC/'GuestFrameComposer.cpp':'901c1f2531eb2f06e4f682360741acf1ca7facfb86c683736ca0cd9627a5fc2c',
    HWC/'BloodRoseTrace.h':'67458ad1cfa51acffc4d5094d66c001ed94afef4df610df9b83655ae714d0bcb',
    HWC/'SimpleDrmCopy.h':'9dd7c9c1f65a0b1535c74131d70c3b62d0405a726e0ddad2e9c1ef1d4f9ebcb4',
    HWC/'bootanimation-rgb-fingerprints.h':'f5785f330d250247e770ad8789d6a2e40c7ca371214eb7fc54c492a774829996',
    HWC/'BootPaletteHash256.h':'09165c88f6b01b4277a834fda886633e54b1de667f1f9d83c72c5dfb1bbb4c8d',
    HWC/'BootScanoutPalette.h':'3d9076f98690e2bed7dc3be9dd0d8603265ab67ea8049ece939560c877a74c57',
    HWC/'DrmBuffer.cpp':'f2337dd7a57f23262dcc4cf940190172f236b43dae234a1c9f0e3b7a69d7e3eb',
    ROOT/'physical-ui-preview-01/launcher-01/compile.json':'5fe4ff80c688f7ca3843c17f53ef64f5c44136c3b766ab1f59f84af6e964b861',
    ROOT/'physical-ui-graphics-01/audio/verification.json':'9c0fd5f7e9b92dead7ce24ad006d9c71ff5f71d7765702b145a242c502dbc4f5',
}
def require(condition,reason):
    if not condition:
        raise ValueError(reason)

def digest(data):
    return sha256(data).hexdigest()

def pinned(path,pin):
    require(path.resolve()==path and path.is_file(), 'Unknown path '+str(path))
    data=path.read_bytes()
    require(digest(data)==pin,'Wrong input '+str(path))
    return data

def swap(data):
    copy=bytearray(data)
    copy[::3],copy[2::3]=copy[2::3],copy[::3]
    return bytes(copy)

def events(console):
    keys={
      'bootanim_exec':r'sched_process_exec: filename=/system/bin/bootanimation ',
      'movie_loaded':r'BootAnimation: /product/media/bootanimation\.zip is loaded successfully',
      'playing':r'BootAnimation: Playing files = /product/media/bootanimation\.zip/part[01]',
      'update':r'br_simpledrm_update: ',
      'timeout':r'WindowManager: Keyguard drawn timeout\.',
      'displayed':r'^\d\d-\d\d\s+\d\d:\d\d:\d\d\.\d+\s+\d+\s+\d+\s+I\s+ActivityTaskManager\s*:\s+Displayed\s+[\w.]+/[\w.$]+(?=\s|:)',
      'resumed':r'^\s*(?:topResumedActivity=|mResumedActivity:)\s*ActivityRecord\{[^}]+\}',
      'boot_completed':r'^BLOODROSE_ANDROID_BOOT_COMPLETED$',
      'stopped':r'^BLOODROSE_BOOTANIM_EXIT_STOPPED$',
      'tint_movie':r'RanchuHwc: BRTINTSCANOUT decision=swap_rb_exact_movie(?:_cover)? ',
      'tint_other':r'RanchuHwc: BRTINTSCANOUT decision=untinted_\w+ ',
    }
    return {k:[i for i,line in enumerate(console.splitlines(),1) if re.search(pattern,line)] for k,pattern in keys.items()}

def pictures(run):
    shots={}
    for item in run['rgb_verification']['captures']:
        name=item['capture']
        require(re.fullmatch(r'bootanimation-[0-9]{2}\.ppm',name),name)
        raw=pinned(VM/name,item['capture_sha256'])
        require(raw.startswith(HEADER) and len(raw)==len(HEADER)+ROW*H,'Bad geometry')
        rgb=raw[len(HEADER):]
        require(digest(rgb)==item['rgb_sha256'],'Invalid RGB')
        shots[int(name[-6:-4])]=rgb
    require(sorted(shots)==[0,28,29,33,36],'Unknown captures')
    require(not any(shots[0]),'Expected black control')
    require(shots[28]==shots[29][:1870*ROW]+shots[0][1870*ROW:],'Unexpected intermediate capture')
    return shots

def compile_lib(tmp,physical):
    # Use the E host test's fake DMA reader and the original limited diagnostic counter.
    # Both wrappers omit gralloc/DRM. Inputs are already-composited full panels.
    src=tmp/('e.cpp' if physical else 'vm.cpp')
    lib=src.with_suffix('.so')
    e_review=E/'artifacts-01/review-source'
    includes=[HWC]
    if physical:
        method=(e_review/'DrmBuffer.cpp').read_text()
        method=method[method.index('bool DrmBuffer::copySimpleDrmClientTarget'):method.index('}  // namespace aidl')]
        (tmp/'method.generated.inc').write_text(method)
        host=(E/'test_copy.cpp').read_text().split('int main(',1)[0]
        counter=(HWC/'BloodRoseTrace.h').read_text().split('namespace bloodrose::diagnostic {',1)[1].split('inline bool TakeLine',1)[0]
        host=host.replace('bool FirstThree(std::atomic<unsigned>&) { return true; }',counter)
        host+=r"""
extern "C" const char* test(uint8_t* rgba,uint8_t* dstBytes) {
    DrmBuffer src,dst;
    src.mCopySourceMap=rgba;
    src.mCopySourceOffset=0;
    src.mCopySourcePitch=4352;
    src.mCopySourceBytes=2399*4352+4320;
    dst.mPlanePitches[0]=4320;
    dst.mCopyDestinationMap=dstBytes;
    dst.mCopyDestinationBytes=2400*4320;
    decisionLog.clear();
    calls=0;
    if (!src.copySimpleDrmClientTarget(dst) || calls!=2) return "failure";
    return decisionLog.c_str();
}
"""
        includes=[e_review,P/'artifacts-01/review-source',HWC]
    else:
        host=r"""
#include "BootScanoutPalette.h"
#include "SimpleDrmCopy.h"
using namespace bloodrose::palette;
extern "C" const char* test(uint8_t* rgba,uint8_t* dstBytes) {
    if (!ranchu::simpledrm::AbgrToXrgb(rgba,2400*4352,4352,0,dstBytes,2400*4320,4320,1080,2400))
        return "failure";
    auto result=TintKnownXrgbMovie(dstBytes,2400*4320,1080,2400,4320,kXrgb8888,0,kSystemFingerprint);
    const char* names[]={"untinted_system","untinted_layout","untinted_exterior","untinted_rgb","swap_rb_exact_movie"};
    return names[static_cast<unsigned>(result)];
}
"""
    src.write_text(host)
    subprocess.run(['clang++-19','-std=c++17','-Wall','-Wextra','-Werror','-shared','-fPIC','-O2',
                    '-fvisibility-inlines-hidden',*(f'-I{p}' for p in includes),src,'-o',lib],
                   env=dict(os.environ,TMPDIR=str(tmp)),check=True)
    run=c.CDLL(str(lib)).test
    run.argtypes=[c.c_void_p,c.c_void_p]
    run.restype=c.c_char_p
    return run

def pixel_test(shots,refs):
    checks=[]
    with TemporaryDirectory(dir=HERE) as td:
        vm=compile_lib(Path(td),False)
        e=compile_lib(Path(td),True)
        def run(f,src,alternate_alpha=False):
            rgba=bytearray(b'\xcc'*(H*4352))
            for y in range(H):
                dst=y*4352
                for i in range(3):
                    rgba[dst+i:dst+4320:4]=src[y*ROW+i:(y+1)*ROW:3]
                rgba[dst+3:dst+4320:4]=(b'\x55\xaa' if alternate_alpha else b'\xff\xff')*540
            out=bytearray(b'\xba'*(4320*H))
            prev=digest(rgba)
            decision=f((c.c_uint8*len(rgba)).from_buffer(rgba),(c.c_uint8*len(out)).from_buffer(out)).decode()
            require(digest(rgba)==prev and out[3::4]==b'\xff'*(H*W),'Source or opaque output changed')
            rgb=bytearray(ROW*H)
            for i in range(3):rgb[i::3]=out[2-i::4]
            return decision,bytes(rgb)

        for name,index in enumerate((29,33,36)):
            original=swap(shots[index])
            a,b=run(vm,original)
            c1,d=run(e,original)
            expected=refs[f'part0/poweron_{name:02}.png']
            require(a=='swap_rb_exact_movie' and b==shots[index] and
                    c1=='swap_rb_exact_movie_cover' and digest(d)==expected,'Expected confirmed movie')
            checks.append(dict(case=f'real-{index}',vm=a,physical=c1,rgb_sha256=digest(d)))
        # Simulate a no-op preserving the previous already-composed target. X and padding are not visible.
        for desc,alpha in [('unchanged_rgb',False),('alpha_only',True)]:
            code,replay=run(e,original,alpha)
            require(not code and replay==d,'The three-message budget should be exhausted')
            checks.append(dict(case=desc,same_as_last_covered=True,physical_message_emitted=bool(code)))
        # Inputs here represent outcomes after blending. No hidden UI or DRM behavior is assumed.
        for desc,x,y,w,h,code in [('outside_one',1079,2399,1,1,'untinted_exterior'),
               ('center_one',545,1200,1,1,'untinted_rgb'),('bar',0,14,1080,38,'untinted_exterior'),
               ('dialog',250,805,580,690,'untinted_rgb'),('black',0,0,W,H,'untinted_rgb')]:
            p=bytearray(original)
            for j in range(y,y+h):
                off=j*ROW+x*3
                p[off:off+w*3]=(b'\0\0\0' if desc=='black' else b'\x15\xaf\xde')*w
            for f in (vm,e):
                decision,actual=run(f,p)
                require(decision==code and actual==p,'Unexpected transformation '+desc)
            checks.append(dict(case=desc,vm=code,physical=code,all_pixels_unchanged=True))
    return checks

def main():
    for f,pin in SOURCES.items():
        pinned(f,pin)
    physical=json.loads((ROOT/'physical-ui-graphics-01/audio/verification.json').read_bytes())
    cfg=json.loads((ROOT/'physical-ui-preview-01/launcher-01/compile.json').read_bytes())
    obs='handoff/ram14/observer.h'
    body=pinned(ROOT/'physical-ui-preview-01/launcher-01/source'/obs,cfg['pinned_source_sha256'][obs])
    require(b'#define BRCAD_CAP 128' in body and b'brcad_end("full")' in body,'Unexpected observer')
    builds=json.loads((E/'artifacts-01/build.json').read_bytes())
    for name,pin in builds['source_sha256'].items():
        pinned(E/'artifacts-01/review-source'/name,pin)
    pinned(E/'artifacts-01'/builds['binary'],builds['candidate_sha256'])
    run=json.loads((VM/'run.json').read_bytes())
    require(run['graphics_overlay']['sha256']==physical['base_image_sha256'] and
       physical['composer_sha256']==builds['candidate_sha256'] and physical['bundle_sha256']==cfg['provisional_bundle_sha256']
       and physical['comparison_to_vm39']['verified'] and cfg['display_report']['kernel_build']==22,'Wrong lineage')
    transcript=(VM/'guest-console.log').read_text()
    found=events(transcript)
    require(not any(found[k] for k in ('displayed','resumed','boot_completed','stopped','tint_movie'))
        and found['playing'] and found['timeout']==[4838] and len(found['update'])==99,'Unexpected events')
    late=sum(i>4838 for i in found['update'])
    require(late==18,'Unexpected late updates')
    controls=events('init: exec echo BLOODROSE_ANDROID_BOOT_COMPLETED\n'
        '12-13 11:12:13.123 25 26 I ActivityTaskManager: Displayed a.b/.Setup: +550ms\n'
        'topResumedActivity=ActivityRecord{a1 u0 a.b/.Setup t1}\nBLOODROSE_ANDROID_BOOT_COMPLETED\n')
    require(controls['boot_completed']==[4] and controls['displayed']==[2] and controls['resumed']==[3],
        'Diagnostic text incorrectly counted')
    refs={r['frame']:r['reference_rgb_sha256'] for r in json.loads((P/'comparison.json').read_bytes())['per_frame']}
    shots=pictures(run)
    checks=pixel_test(shots,refs)
    print(json.dumps(dict(script_sha256=digest(Path(__file__).read_bytes()),
         scope='Host scanout source tests. No VM, device, EGL, gralloc, blending or DRM execution.',
         guest_console_sha256=SOURCES[VM/'guest-console.log'],vm_composer=run['graphics_overlay']['composer_sha256'],
         physical_composer=physical['composer_sha256'],events_by_line=found,updates_after_keyguard_timeout=late,
         pure_black_ppm='bootanimation-00.ppm',intermediate_ppm='bootanimation-28.ppm',
         intermediate_matches='First 1870 rows from shot 29, then black. 136 incomplete movie rows.',
         physical_observer_cap=128,host_checks=checks,ui_verified=False),indent=2))

if __name__=='__main__':
    main()
