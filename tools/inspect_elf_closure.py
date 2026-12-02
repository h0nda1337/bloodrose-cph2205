#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
# Copyright (c) 2026 h0nda1337
"""Independent ELF64 symbol/version and initializer inventory; never execute ELF."""
import argparse
from pathlib import Path
import hashlib
import json
import struct

CAND=None
ROOT=None
sha=lambda b:hashlib.sha256(b).hexdigest()


class Elf:
    def __init__(self,path):
        self.path=path;self.data=path.read_bytes();d=self.data
        assert d[:6]==b'\x7fELF\x02\x01' and struct.unpack_from('<H',d,18)[0]==183
        self.type=struct.unpack_from('<H',d,16)[0]
        phoff,shoff=struct.unpack_from('<QQ',d,32)
        phsize,phnum,shsize,shnum,shstr=struct.unpack_from('<HHHHH',d,54)
        assert phsize==56 and shsize==64 and phnum<128 and shnum<2048
        self.ph=[struct.unpack_from('<IIQQQQQQ',d,phoff+i*phsize) for i in range(phnum)]
        self.sh=[struct.unpack_from('<IIQQQQIIQQ',d,shoff+i*shsize) for i in range(shnum)]
        names=self.content(self.sh[shstr])
        self.sections={self.string(names,s[0]):s for s in self.sh}
        self.dynamic=[]
        for p in self.ph:
            if p[0]==2:
                for off in range(p[2],p[2]+p[5],16):
                    tag,value=struct.unpack_from('<qQ',d,off)
                    if not tag:break
                    self.dynamic.append((tag,value))
        dynstr=self.content(self.sections['.dynstr'])
        self.needed=[self.string(dynstr,v) for t,v in self.dynamic if t==1]
        self.soname=next((self.string(dynstr,v) for t,v in self.dynamic if t==14),None)
        self.verneed={};self.verdef={}
        if '.gnu.version_r' in self.sections:
            raw=self.content(self.sections['.gnu.version_r']);pos=0
            while pos<len(raw):
                version,count,file,aux,next_off=struct.unpack_from('<HHIII',raw,pos)
                assert version==1
                a=pos+aux
                for _ in range(count):
                    _,_,index,name,n=struct.unpack_from('<IHHII',raw,a)
                    self.verneed[index]=(self.string(dynstr,name),self.string(dynstr,file))
                    if not n:break
                    a+=n
                if not next_off:break
                pos+=next_off
        if '.gnu.version_d' in self.sections:
            raw=self.content(self.sections['.gnu.version_d']);pos=0
            while pos<len(raw):
                version,flags,index,count,_,aux,next_off=struct.unpack_from('<HHHHIII',raw,pos)
                assert version==1
                name,_=struct.unpack_from('<II',raw,pos+aux)
                self.verdef[index]=self.string(dynstr,name)
                if not next_off:break
                pos+=next_off
        self.symbols=[]
        ver=self.content(self.sections['.gnu.version']) if '.gnu.version' in self.sections else b''
        raw=self.content(self.sections['.dynsym'])
        for i,off in enumerate(range(0,len(raw),24)):
            name,info,other,section,value,size=struct.unpack_from('<IBBHQQ',raw,off)
            index=struct.unpack_from('<H',ver,i*2)[0] if ver else 1
            self.symbols.append(dict(name=self.string(dynstr,name),bind=info>>4,type=info&15,
                                     visibility=other&3,section=section,value=value,size=size,
                                     version_index=index&0x7fff,hidden=bool(index&0x8000)))
        self.relas={}
        for s in self.sh:
            if s[1]!=4:continue
            raw=self.content(s)
            for off in range(0,len(raw),24):
                address,info,addend=struct.unpack_from('<QQq',raw,off)
                self.relas[address]=(info&0xffffffff,info>>32,addend)

    def content(self,section):
        return self.data[section[4]:section[4]+section[5]]

    @staticmethod
    def string(raw,offset):
        assert 0<=offset<len(raw)
        end=raw.index(b'\0',offset)
        return raw[offset:end].decode()

    def fileoff(self,address,size=1):
        for p in self.ph:
            if p[0]==1 and p[3]<=address and address+size<=p[3]+p[5]:
                return p[2]+address-p[3]
        raise ValueError(('Unmapped file bytes',hex(address),size))

    def init_arrays(self):
        tags=dict(self.dynamic);result={}
        for name,ptrtag,sizetag in [('PREINIT_ARRAY',32,33),('INIT_ARRAY',25,27),('FINI_ARRAY',26,28)]:
            pointer,size=tags.get(ptrtag,0),tags.get(sizetag,0)
            assert size%8==0 and size<=8192
            rows=[]
            if pointer and size:
                for slot in range(pointer,pointer+size,8):
                    raw=struct.unpack_from('<Q',self.data,self.fileoff(slot,8))[0]
                    rela=self.relas.get(slot)
                    target=raw
                    resolution='raw addend/RELR candidate'
                    if rela:
                        typ,index,addend=rela
                        if typ==1027:target=addend;resolution='R_AARCH64_RELATIVE'
                        elif typ==257 and index<len(self.symbols):
                            sym=self.symbols[index]
                            target=sym['value']+addend if sym['section'] else None
                            resolution='R_AARCH64_ABS64:'+sym['name']
                        else:target=None;resolution='unresolved relocation '+str(rela)
                    exact=[s['name'] for s in self.symbols if s['section'] and s['value']==target and s['name']]
                    executable=any(p[0]==1 and p[1]&1 and p[3]<=target<p[3]+p[6] for p in self.ph) if target else False
                    rows.append(dict(slot=hex(slot),raw=hex(raw),target=None if target is None else hex(target),
                                     resolution=resolution,exact_dynamic_symbols=exact,in_executable_segment=executable))
            result[name]=dict(pointer=hex(pointer),bytes=size,callbacks=rows)
        for name,tag in [('INIT',12),('FINI',13)]:result[name]=hex(tags.get(tag,0))
        return result


def main():
    global CAND, ROOT
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate',type=Path,required=True,help='Local directory with runtime-closure.json, runtime/ and gralloc-hmi; not distributed')
    parser.add_argument('--output',type=Path,required=True,help='New local JSON report')
    args=parser.parse_args()
    CAND=args.candidate.resolve()
    ROOT=CAND.parent
    if args.output.exists():
        parser.error('Output must be a new file')
    closure=json.loads((CAND/'runtime-closure.json').read_text())
    elves={name:Elf(CAND/'runtime'/row['runtime_path']) for name,row in closure['files'].items()}
    elves['gralloc-hmi']=Elf(CAND/'gralloc-hmi')
    for name,row in closure['files'].items():
        elf=elves[name]
        assert sha(elf.data)==row['sha256'] and len(elf.data)==row['bytes']
        assert elf.needed==row['needed'] and [elf.soname]==row['soname']
    sonames={elf.soname:name for name,elf in elves.items() if elf.soname}
    providers={}
    for name,elf in elves.items():
        for s in elf.symbols:
            if not s['name'] or not s['section'] or s['bind'] not in (1,2,10) or s['visibility'] not in (0,3):continue
            row=dict(provider=name,version=elf.verdef.get(s['version_index']),default=not s['hidden'],type=s['type'])
            providers.setdefault(s['name'],[]).append(row)
    def reachable(name):
        result={name};todo=[name]
        while todo:
            for needed in elves[todo.pop()].needed:
                assert needed in sonames,(name,needed)
                other=sonames[needed]
                if other not in result:result.add(other);todo.append(other)
        return result
    resolved=[];missing=[]
    for name,elf in elves.items():
        scope=reachable(name)
        for s in elf.symbols:
            if not s['name'] or s['section'] or s['bind']==2:continue
            version,needed=elf.verneed.get(s['version_index'],(None,None))
            matches=[p for p in providers.get(s['name'],[]) if p['provider'] in scope and
                     (p['version']==version if version else p['default']) and
                     (not needed or p['provider']==sonames[needed])]
            row=dict(consumer=name,symbol=s['name'],version=version,required_soname=needed,candidate_providers=matches)
            (resolved if matches else missing).append(row)
    records={name:dict(path=str(elf.path.relative_to(CAND)),sha256=sha(elf.data),bytes=len(elf.data),
                       type=elf.type,needed=elf.needed,soname=elf.soname,
                       PT_INTERP=[elf.data[p[2]:p[2]+p[5]].rstrip(b'\0').decode() for p in elf.ph if p[0]==3],
                       init_fini=elf.init_arrays(),dynamic_flags={hex(t):hex(v) for t,v in elf.dynamic if t in (30,0x6ffffffb)},
                       android_packed_relocation_sections=[n for n,s in elf.sections.items() if n.startswith('.android') or 'relr' in n],
                       dynamic_symbol_count=len(elf.symbols)) for name,elf in elves.items()}
    out=dict(scope='Independent binary ELF parsing; strong version refs constrained to required SONAME and transitive DT_NEEDED scope. Not runtime loader/namespace/relocation execution proof.',
             files=records,strong_refs=len(resolved)+len(missing),resolved=len(resolved),missing=missing,
             resolution_records=resolved,actual_ELF_executions=0)
    args.output.write_bytes((json.dumps(out,indent=2)+'\n').encode())
    print(json.dumps(dict(strong_refs=out['strong_refs'],resolved=out['resolved'],missing=missing,
                          initializers={n:{k:len(v['callbacks']) for k,v in r['init_fini'].items() if isinstance(v,dict)} for n,r in records.items()},
                          audit_sha256=sha(args.output.read_bytes()))))


if __name__=='__main__':main()
