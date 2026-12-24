"""Bounded BRINPUT/7 record transferred after BRTCH/2. Contains no coordinates."""
import re, time, json
from hashlib import sha256


LIMIT=128
HEAD=0x42524931
READER=('copied','system_uid','input_reader','monotonic','track_start','track_end',
        'x_reported','y_reported','system_input_reader')

STAGES=["none","eglGetPlatformDisplay","dlopen_zink","dri_symbol","client_identity","dlopen_vulkan","HMI","render_node","open_vk0","hal_api","hal_opened","instance_extensions","vkCreateInstance","instance_valid","device_query_ready","physical_count","physical_list","physical_present","check_GM9446","vkCreateDevice","logical_created","egl_version","render_permissions","sync_permissions"]
STATES=['unknown','fallback_home','launcher_resumed','launcher_resumed_and_layer','launcher_anr_or_crash',
        'wizard_anr_or_crash','system_ui_anr_or_crash','system_server_anr_or_crash']
def sample(mask):
    if not mask: return None
    if mask>>28!=8:
        raise ValueError('Not a latched 28-bit sample')
    positive=bool(mask&8)
    aux=(mask>>8)&0xfffff
    shown=(aux&1023) if positive else 0
    multi=((aux>>10)&7) if positive else 0
    cost=((aux>>16)&15) if positive else 0
    error=None if positive else aux&31
    phase=0 if positive else (aux>>5)&31
    detail=0 if positive else (aux>>10)&63
    low=0 if positive else aux>>16
    code=(((mask>>4)&7)|(((mask>>21)&7)<<3)) if positive else 0
    if (code>50 or multi>shown or (positive and not shown) or (not mask&1 and (positive or aux)) or
        phase>=len(STAGES) or (not positive and error!=4 and aux>31)):
        raise ValueError('Invalid graphics code')
    return dict(log=bool(mask&1),wizard_resumed=bool(mask&2),wizard_layer=bool(mask&4),
                final_copy_saved_pct_floor=(code-1)*2 if code else None,
                final_copy_interval_pct=2 if code else None,
                framework=None if positive else STATES[(mask>>4)&7],multiple_system_starts=bool(mask&128),
                latest_fallback=error,stage=STAGES[phase],detail=detail,
                egl_error=('0x%04x'%(0x3000+low) if error==4 and low else None),
                shown=shown,multi=multi,mean_cost_floor_ms=cost*8,shown_clipped=shown==1023,
                multi_clipped=multi==7,cost_clipped=cost==15)

def decode(raw):
    if raw==b'BRINPUT/7 unavailable\n':
        return dict(status='unavailable')
    if len(raw)>LIMIT or not re.fullmatch(rb'BRINPUT/7(?: (?:0|[1-9][0-9]{0,9})){8}\n',raw):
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
    print("BRINPUT/7",{k:v for k,v in result.items() if k.startswith('android_') or k=='status'},flush=True)
    return result
