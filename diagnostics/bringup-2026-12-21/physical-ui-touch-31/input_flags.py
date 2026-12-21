"""Bounded Android 14 input observation. The raw dumps never leave the shell pipe."""
from pathlib import Path
HERE=Path(__file__).resolve().parent
FLAGS=(
    ("event_hub",         r"Event Hub State:"),
    ("input_reader",      r"Input Reader State"),
    ("panel",             r"touchpanel"),
    ("idc",               r"ConfigurationFile: .*touchpanel[.]idc"),
    ("device_enabled",    r" Enabled: (true|1)"),
    ("direct",            r"Touch Input Mapper [(]mode - DIRECT"),
    ("disabled",          r"Touch Input Mapper [(]mode - DISABLED"),
    ("pointer",           r"Touch Input Mapper [(]mode - POINTER"),
    ("touch_source",      r"Sources: .*(TOUCHSCREEN|0x00001002)"),
    ("display_zero",      r"Viewport .*displayId=0,"),
    ("active_zero",       r"Viewport .*displayId=0,.*isActive=[[]1[]]"),
    ("native_geometry",   r"Viewport .*logicalFrame=[[]0, 0, 1080, 2400[]]"),
    ("mapped_zero",       r" DisplayId: 0"),
    ("dispatcher",        r"Input Dispatcher State:"),
    ("dispatch_enabled",  r"DispatchEnabled: (true|1)"),
    ("dispatch_frozen",   r"DispatchFrozen: (true|1)"),
    ("focus_zero",        r"FocusedDisplayId: 0"),
    ("focus_welcome",     r"^    displayId=0, name=.*WelcomeActivity"),
    ("welcome_window",    r"WelcomeActivity.*inputConfig="),
    ("welcome_responsive",r"WelcomeActivity.*responsive=(true|1)"),
    ("motion_down",       r"MotionEvent[(].*action=(ACTION_)?DOWN"),
    ("motion_up",         r"MotionEvent[(].*action=(ACTION_)?UP"),
    ("motion_move",       r"MotionEvent[(].*action=(ACTION_)?MOVE"),
    ("motion_hover",      r"MotionEvent[(].*action=(ACTION_)?HOVER"),
    ("motion_screen",     r"MotionEvent[(].*source=.*(TOUCHSCREEN|0x00001002).*displayId=0"),
    ("windows_absent",    r"Windows: <none>"),
    ("storage_notice",    r"StorageWarningActivity"),
    ("indicator_enabled", r"^1"),
)
# Match only the current dispatcher's section. Never report events from the last ANR.
def program():
    def line(i,regex):
        guard=' && FNR==1' if i==27 else ''
        return '/'+regex+'/'+guard+'{b['+str(i+1)+']=1}'
    pieces=["/Input Dispatcher State at time of last ANR:/{exit}"]
    pieces += [line(i,r) for i,(_,r) in enumerate(FLAGS)]
    pieces.append("END{for(i=1;i<=28;i++)v=v (b[i]?1:0);print v}")
    return ' '.join(pieces)

def service():
    # One fixed invocation per sample, only parsed bits reach the debug property.
    cmd=("report() { ( /system/bin/cmd settings get system show_touches; "
         "/system/bin/dumpsys -t 8 input ) | /system/bin/awk '"+program()+"'; }; "
         "/system/bin/cmd settings put system show_touches 1")
    for batch,delay in [('a',14),('b',39)]:
        cmd+='; sleep '+str(delay)+'; report | /system/bin/xargs -n 1 /system/bin/setprop debug.bloodrose.input.'+batch
    if len(FLAGS)!=28 or len(cmd)>=3600 or any(x in cmd for x in ('$', '\\', '"', chr(96), '\n', 'cmd input')):
        raise ValueError('Invalid RC or shell expansion')
    lines = [
        '', 'on property:sys.boot_completed=1 && property:ro.boot.init_rc=/bloodrose/init.rc && property:ro.boot.prjname=20295',
        '    start br-input-report', '',
        'service br-input-report /system/bin/sh -c "'+cmd+'"',
        '    user shell', '    group shell log', '    seclabel u:r:shell:s0',
        '    disabled', '    oneshot', '    timeout_period 97', '',
    ]
    for batch in ('a','b'):
        key='debug.bloodrose.input.'+batch
        lines.extend(['on property:'+key+'=* && property:ro.boot.init_rc=/bloodrose/init.rc && property:ro.boot.prjname=20295',
                      '    write /sys/kernel/bloodrose_input_status '+batch.upper()+'$'+'{'+key+'}', ''])
    return '\n'.join(lines).encode('ascii')
