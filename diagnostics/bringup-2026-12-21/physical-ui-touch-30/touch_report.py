"""Decode a single bounded, aggregate-only reading from BloodRose #29."""
from hashlib import sha256
import json
import re
import time

FIELDS=('magic','version','opens','closes','polls','idle','touch_frames','active_frames',
        'presses','releases','errors','first_errno','stop','registered','awaiting_report','id_rechecks')
REASON=('none','report','poll-limit','deadline','shutdown','probe','registration')
HEAD=0x42525431
LIMIT=192

def decode(raw):
    if raw==b'BRTCH/2 unavailable\n':
        return {'status':'unavailable'}
    if len(raw)>LIMIT or not re.fullmatch(rb'BRTCH/2(?: (?:0|[1-9][0-9]{0,9})){16}\n',raw):
        raise ValueError('Invalid touch record')
    data=dict(zip(FIELDS,map(int,raw.split()[1:]),strict=True))
    if max(data.values())>=1<<32 or (data['magic'],data['version'])!=(HEAD,2):
        raise ValueError('Wrong counter version or width')
    if (data['stop']>=len(REASON) or data['registered']>1 or
        data['polls']>40000 or data['errors']>16 or data['first_errno']>65535 or
        data['active_frames']>data['touch_frames'] or data['presses']>data['active_frames'] or
        not data['id_rechecks']<=data['awaiting_report']<=data['idle'] or
        data['idle']+data['touch_frames']+data['errors']>data['polls']):
        raise ValueError('Invalid touch counters')
    return {'status':'observed','stop_reason':REASON[data['stop']],'counters':data,
            'sha256':sha256(raw).hexdigest()}

def capture(connection,folder,read_line):
    try:
        raw=read_line(connection,time.monotonic()+4,limit=LIMIT)
        result=decode(raw)
        with (folder/'touch-wire.bin').open('xb') as file:
            file.write(raw)
    except (OSError,ValueError,RuntimeError,TimeoutError) as err:
        result={'status':'missing-or-invalid','exception':type(err).__name__}
    with (folder/'touch.json').open('x',encoding='utf8') as f:
        json.dump(result,f,indent=2)
        f.write('\n')
    print('TOUCH_REPORT',result,flush=True)
    return result

