#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 BloodRose contributors
"""Assemble the pinned public source series, or build it with the tested config."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
MANIFEST=ROOT/'manifest.json'


def require(ok,message):
    if not ok:raise RuntimeError(message)


def digest(raw):return hashlib.sha256(raw).hexdigest()


def environment():
    env=dict(os.environ)
    names={'MAKEFLAGS','MFLAGS','MAKEFILES','MAKEOVERRIDES','CROSS_COMPILE','CC','LD','AR','NM','AS','CPP',
           'OBJCOPY','OBJDUMP','STRIP','LOCALVERSION','CFLAGS','CPPFLAGS','AFLAGS','LDFLAGS','CLANG_FLAGS',
           'HOSTCC','HOSTCXX','HOSTCFLAGS','HOSTCXXFLAGS','HOSTLDFLAGS','HOSTLDLIBS','EXTRA_CFLAGS','EXTRA_AFLAGS',
           'EXTRA_LDFLAGS','KAFLAGS','KCFLAGS','KCPPFLAGS','RUSTC','RUSTFLAGS','KRUSTFLAGS','HOSTRUSTFLAGS'}
    for key in tuple(env):
        if key in names or key.startswith(('KBUILD_','KCONFIG_','CFLAGS_','LDFLAGS_','GIT_')):del env[key]
    env.update(GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL='/dev/null',GIT_OPTIONAL_LOCKS='0')
    return env


def run(argv,cwd=None,input=None,env=None):
    result=subprocess.run(list(map(str,argv)),cwd=cwd,input=input,env=environment() if env is None else env,
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    require(result.returncode==0,result.stderr.decode(errors='replace')[-4000:])
    return result.stdout


def git_options(repo,index=None,bare=False):
    command=['git','--no-optional-locks','-c','core.autocrlf=false','-c','core.eol=lf','-c','core.hooksPath=/dev/null']
    if bare:command.append('--git-dir='+str(repo))
    else:command.extend(('-C',str(repo)))
    env=environment()
    if index is not None:env['GIT_INDEX_FILE']=str(index)
    return command,env


def relative(value):
    path=PurePosixPath(value)
    require(not path.is_absolute() and '..' not in path.parts and '\\' not in value and str(path)==value,
            'Invalid manifest relative path')
    return Path(*path.parts)


def load_manifest():
    manifest=json.loads(MANIFEST.read_bytes())
    require(manifest['schema_version']==1 and len(manifest['patches'])==15,'Expected complete fifteen-patch series')
    require([row['order'] for row in manifest['patches']]==list(range(1,16)),'Patch order is not consecutive')
    for row in manifest['patches']+manifest['external_sources']+[manifest['config']]:
        path=ROOT/relative(row['path'])
        require(path.resolve().is_relative_to(ROOT) and path.is_file() and not path.is_symlink(),
                'Manifest input is not an ordinary package file')
        raw=path.read_bytes();require(len(raw)==row['bytes'] and digest(raw)==row['sha256'],'Input hash differs: '+row['path'])
    return manifest


def apply_series(repo,manifest,index=None,bare=False):
    """Only mutate the caller's new repository/index; never an upstream cache."""
    command,env=git_options(repo,index,bare)
    run(command+['read-tree',manifest['base_commit']],env=env)
    results=[]
    for row in manifest['patches']:
        run(command+['apply','--cached','--whitespace=error-all',ROOT/relative(row['path'])],env=env)
        for extra in manifest['external_sources']:
            if extra['after_patch']!=row['order']:continue
            raw=(ROOT/relative(extra['path'])).read_bytes()
            blob=run(command+['hash-object','-w','--stdin'],input=raw,env=env).decode().strip()
            relative(extra['destination'])
            run(command+['update-index','--add','--cacheinfo',extra['git_mode']+','+blob+','+extra['destination']],env=env)
        tree=run(command+['write-tree'],env=env).decode().strip()
        if 'expected_tree_after' in row:require(tree==row['expected_tree_after'],'Source tree differs after '+row['path'])
        results.append({'order':row['order'],'tree':tree})
    require(results[-1]['tree']==manifest['expected_source_tree'],'Final source tree differs from kernel8')
    return results


def bootstrap(args,manifest):
    source=args.source.absolute()
    require(source.resolve()==source and not source.exists() and not source.is_symlink(),'Source must be a fresh canonical path')
    source.mkdir(parents=True)
    run(['git','init',source])
    command,env=git_options(source)
    origin=manifest['upstream_repository'] if args.cache is None else str(args.cache.resolve())
    run(command+['fetch','--depth=1',origin,manifest['base_commit']],env=env)
    run(command+['symbolic-ref','HEAD','refs/heads/bloodrose-base'],env=env)
    run(command+['update-ref','refs/heads/bloodrose-base',manifest['base_commit']],env=env)
    results=apply_series(source,manifest)
    run(command+['checkout-index','--all'],env=env)
    print(json.dumps({'source':str(source),'source_tree':results[-1]['tree'],'patch_count':15,'kernel_compiled':False}))


def build(args,manifest):
    source=args.source.resolve();out=args.output.absolute();llvm=args.llvm_bin.resolve()
    require(source.is_dir() and out.resolve()==out and not out.exists() and not out.is_symlink(),
            'Existing source and fresh canonical output are required')
    require(not out.is_relative_to(source),'Keep build output outside the prepared source tree')
    command,git_env=git_options(source)
    require(run(command+['rev-parse','HEAD'],env=git_env).decode().strip()==manifest['base_commit'],'Source HEAD differs')
    require(run(command+['write-tree'],env=git_env).decode().strip()==manifest['expected_source_tree'],'Prepared source index differs')
    require(not run(command+['diff','--no-ext-diff'],env=git_env).strip(),'Source worktree differs from the prepared index')
    require(not run(command+['ls-files','--others','--exclude-standard'],env=git_env).strip(),'Source contains untracked files')
    versions={name:run([llvm/binary,'--version']).decode() for name,binary in (('clang','clang'),('lld','ld.lld'))}
    require(all('19.1.7' in value for value in versions.values()),'Tested profile requires Clang/LLD19.1.7')
    require(run(['pahole','--version']).strip()==b'v1.30','Tested profile requires pahole1.30')
    out.mkdir(parents=True)
    config=(ROOT/relative(manifest['config']['path'])).read_bytes();(out/'.config').write_bytes(config)
    env=environment();env.update(ARCH='arm64',LLVM=str(llvm)+'/',LLVM_IAS='1',CCACHE_DISABLE='1',
        KBUILD_BUILD_USER='bloodrose',KBUILD_BUILD_HOST='local',KBUILD_BUILD_VERSION='8',
        KBUILD_BUILD_TIMESTAMP='Thu Jan 1 00:00:00 UTC 1970',SOURCE_DATE_EPOCH='0')
    make=['make','O='+str(out),'ARCH=arm64','LLVM='+str(llvm)+'/', 'LLVM_IAS=1']
    run(make+['olddefconfig'],cwd=source,env=env)
    require((out/'.config').read_bytes()==config,'olddefconfig changed the exact tested config; inspect tool versions')
    with (out/'build.log').open('xb') as log:
        result=subprocess.run(make+['-j'+str(args.jobs),'Image'],cwd=source,env=env,stdout=log,stderr=subprocess.STDOUT)
    require(result.returncode==0,'Image build failed; inspect output/build.log; nothing is flashed')
    image=(out/'arch/arm64/boot/Image').read_bytes()
    require(image[56:60]==b'ARM\x64','Expected uncompressed ARM64 Image')
    start=image.find(b'IKCFG_ST');end=image.find(b'IKCFG_ED',start+8)
    require(0<=start<end and gzip.decompress(image[start+8:end])==config,'Embedded config differs')
    banners={m[0][:-1].decode() for m in re.finditer(rb'Linux version [^\x00\n]{1,2048}\n\x00',image)}
    completed=[v for v in banners if re.search(r'\) #[0-9]+ [^\n]*\n$',v)]
    require(len(completed)==1 and completed[0].startswith('Linux version '+manifest['expected_release']+' ')
            and re.search(r'\) #8 ',completed[0]),'Unexpected source release/build banner')
    require(all(marker in image for marker in (b'BLOODROSE_MT6360_OBSERVE_V1',b'BLOODROSE_WDT_RO_V1',b'BLOODROSE_REG_HOLD_V1')),
            'Passive diagnostic markers absent')
    record={'source_tree':manifest['expected_source_tree'],'config_sha256':digest(config),'Image_sha256':digest(image),
        'Image_bytes':len(image),'linux_banner':completed[0],'toolchain':versions,
        'reference_binary_identity_claimed':False,'physical_execution_verified':False,'phone_operations':False}
    (out/'bloodrose-build.json').write_text(json.dumps(record,indent=2)+'\n')
    print(json.dumps(record))


def main():
    require(sys.platform=='linux','Run the source/build recipe on Linux')
    parser=argparse.ArgumentParser(description=__doc__);commands=parser.add_subparsers(dest='action',required=True)
    p=commands.add_parser('bootstrap');p.add_argument('--source',type=Path,required=True);p.add_argument('--cache',type=Path)
    p=commands.add_parser('build');p.add_argument('--source',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--llvm-bin',type=Path,default=Path('/usr/lib/llvm-19/bin'));p.add_argument('--jobs',type=int,default=8)
    args=parser.parse_args();manifest=load_manifest()
    if args.action=='bootstrap':bootstrap(args,manifest)
    else:
        require(1<=args.jobs<=256,'Use1..256 build jobs');build(args,manifest)


if __name__=='__main__':main()
