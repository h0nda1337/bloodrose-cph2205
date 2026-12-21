"""Inspect the first two completed DRM calls in #31b and #33, without assigning unobserved IDs."""
from pathlib import Path
from argparse import ArgumentParser
import json,re
from compare import BASE,GUEST,HERE,read_run,require

EVENT=re.compile(r'^\[\s*(\d+)\.(\d{6})\]\[\s*T(\d+)\] (br_simpledrm_update|br_drm_atomic_ret): (.*)$')
def clocks(lines):
    updates=[]
    pending=None
    for no,line in enumerate(lines,1):
        if not ('br_simpledrm_update: ' in line or 'br_drm_atomic_ret: ' in line):
            continue
        m=EVENT.fullmatch(line)
        require(m,'Interleaved event')
        sec,us,tid,name,body=m.groups()
        clock=int(sec)*1000000+int(us)
        if name=='br_simpledrm_update':
            require(pending is None and 'simpledrm_primary_plane_helper_atomic_update' in body,
                    'Overlapping, missing or duplicate call')
            pending=(tid,clock,no)
        else:
            require(pending and tid==pending[0] and clock>=pending[1] and ' ret=0 ' in body,
                    'Return without a successful update')
            updates.append(dict(start_line=pending[2],return_line=no,start_us=pending[1],return_us=clock,tid=tid))
            pending=None
            if len(updates)==2: break
    require(len(updates)==2 and updates[1]['start_us']>updates[0]['return_us'],'Missing second observation')
    return dict(events=updates,gap_us=updates[1]['return_us']-updates[0]['return_us'])

def observe(path):
    run,log=read_run(path)
    frames=run['rgb_verification']['source_frame_order']
    require(frames and frames[0]=='part0/poweron_00.png','Different first exact capture')
    return dict(source=path.name,console=run['console_sha256'],first_match=frames[0],**clocks(log.splitlines()))

if __name__=='__main__':
    cli=ArgumentParser()
    cli.add_argument('--output',type=Path,required=True)
    out=cli.parse_args().output.resolve()
    require(out.parent==HERE and not out.exists(),'Use a new local filename')
    result=dict(scope='QEMU kernel trace only. First two successful DRM returns. The image identity of the '
                      'second call is not encoded by this trace. It does not time the first visible orange.',
                stock=observe(BASE),cpu=observe(GUEST))
    with out.open('x') as file:
        json.dump(result,file,indent=2)
        file.write('\n')
    print(result['stock']['gap_us'],result['cpu']['gap_us'])

