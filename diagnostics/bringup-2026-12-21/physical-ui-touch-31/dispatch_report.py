"""Bounded BRINPUT/1 record transferred after BRTCH/2. Contains no coordinates."""
import re, time, json
from hashlib import sha256
from input_flags import FLAGS

LIMIT=128
HEAD=0x42524931
READER=('copied','system_uid','input_reader','monotonic','track_start','track_end',
        'x_reported','y_reported','system_input_reader')

def sample(mask):
    if not mask:
        return None
    if mask>>28!=8:
        raise ValueError('Not a latched 28-bit sample')
    return {item[0]:bool(mask&(1<<i)) for i,item in enumerate(FLAGS)}

def decode(raw):
    if raw==b'BRINPUT/1 unavailable\n':
        return dict(status='unavailable')
    if len(raw)>LIMIT or not re.fullmatch(rb'BRINPUT/1(?: (?:0|[1-9][0-9]{0,9})){8}\n',raw):
        raise ValueError('Invalid BRINPUT frame')
    fields=list(map(int,raw.split()[1:]))
    magic,a,b,reader,sync,dropped,down,up=fields
    if magic!=HEAD or max(fields)>=2**32 or reader>511 or (reader&256 and reader&6!=6):
        raise ValueError('Unexpected evdev flags')
    if (reader or any(fields[4:])) and not (reader&1):
        raise ValueError('Invalid evdev counts')
    return dict(status='observed',reader={k:bool(reader&(1<<i)) for i,k in enumerate(READER)},
                packets=sync,dropped=dropped,btn_down=down,btn_up=up,
                android_a=sample(a),android_b=sample(b),sha256=sha256(raw).hexdigest())

def capture(connection,folder,read_line):
    try:
        raw=read_line(connection,time.monotonic()+4,limit=LIMIT)
        result=decode(raw)
        with (folder/'input-wire.bin').open('xb') as f:
            f.write(raw)
    except (OSError,ValueError,RuntimeError,TimeoutError) as err:
        result={'status':'missing-or-invalid','exception':type(err).__name__}
    with (folder/'input.json').open('x',encoding='utf8') as f:
        json.dump(result,f,indent=2)
        f.write('\n')
    compact={k:([name for name,set_flag in v.items() if set_flag] if isinstance(v,dict) else v)
             for k,v in result.items() if k!='sha256'}
    print("BRINPUT",compact,flush=True)
    return result
