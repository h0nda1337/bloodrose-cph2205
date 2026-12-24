#!/usr/bin/env python3
"""Offline regression and moving-layer tests for physical-ui-gpu-31q. Uses llvmpipe on WSL."""
from pathlib import Path
import os, subprocess, tempfile, hashlib
here=Path(__file__).resolve().parent
ref=here.parent/'physical-ui-gpu-31l/br_gles.c'
prev=here.parent/'physical-ui-gpu-31n/br_gles.c'
if hashlib.sha256(prev.read_bytes()).hexdigest()!='93dbc5afab4df62e5b16c975c433e4ae46f110ce3b2cc93129add15176871fc1': raise ValueError(prev)
tools=Path('/opt/bloodrose/build/mt6779-pvr-31/rose-hwc')
libs=tools/'lib/usr/lib/x86_64-linux-gnu'
for path,pin in [(ref,'85d46964dfe19fe93151b68cbef7883ece985e487651010d444082c01630ac37'), (here/'br_gles.c','cfab63d1d5eb8dcc40514c4085d163d1fd9322ef0545d2e309bdeeb5c28ffa13')]:
    if hashlib.sha256(path.read_bytes()).hexdigest()!=pin: raise ValueError(path)
env=dict(os.environ,LIBGL_ALWAYS_SOFTWARE='1',GALLIUM_DRIVER='llvmpipe',
         LP_NUM_THREADS='3', EGL_PLATFORM='surfaceless')
def run(*argv):
    subprocess.run(argv, cwd=here, env=env, timeout=120, check=True)
with tempfile.TemporaryDirectory(dir=tools) as tmp:
    root=Path(tmp)
    cc=['cc','-Wall','-Wextra','-Werror','-std=c11','-DUSE_OZONE','-DBR_HOST_TEST',
        '-I'+str(tools/'headers'),'-O2']
    link=['-l:libEGL.so.1','-L'+str(libs),'-Wl,-rpath,'+str(libs),'-l:libGLESv2.so.2','-lpthread']
    run(*cc,'-o',root/'test','br_gles.c','test_backend.c',*link)
    run(root/'test')
    run(*cc,'-Dbr_compose_v1=ref_compose','-Dbr_test_end=ref_end','-Dbr_test_cost=ref_cost',
        '-c',prev,'-o',root/'prev.o')
    run(*cc,'-o',root/'motion','br_gles.c','test_motion.c',root/'prev.o',*link)
    run(root/'motion')
    for sanitize in (False,True):
        flags=cc.copy()
        if sanitize:
            flags.extend(['-O1','-g','-fsanitize=address,undefined','-fno-omit-frame-pointer'])
            env.update(ASAN_OPTIONS='detect_leaks=0:halt_on_error=1',UBSAN_OPTIONS='halt_on_error=1')
        run(*flags,'-Dbr_compose_v1=ref_compose','-Dbr_test_end=ref_end','-c',ref,'-o',root/'ref.o')
        run(*flags,'-o',root/'bands','br_gles.c','test_bands.c',root/'ref.o',*link)
        run(root/'bands')
        run(*flags,'-c','br_gles.c','-o',root/'current.o')
        cpp=['c++',*(x for x in flags[1:] if x!='-std=c11'),'-std=c++17']
        run(*cpp,'-o',root/'retained','test_retained.cpp',root/'current.o',root/'ref.o',*link)
        run(root/'retained')
