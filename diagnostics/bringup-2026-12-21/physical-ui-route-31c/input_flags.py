"""CPH2205 kernel #31, route B. Export just 28 state flags per snapshot."""
FLAGS=(
 ('event_hub',r'Event Hub State:'),
 ('interactive',r'^  Interactive: (true|1)'),
 ('awake',r'^  mWakefulness=Awake'),
 ('asleep',r'^  mWakefulness=(Asleep|Dozing|Dreaming)'),
 ('long_timeout',r'mScreenOffTimeoutSetting=1800000'),
 ('staying_awake',r'^  mStayOn=true'),
 ('no_focused_window',r'^  FocusedWindows: <none>'),
 ('focus_welcome',r'f && /^    displayId=0, name=.*WelcomeActivity/'),
 ('no_windows',r'^  Windows: <none>'),
 ('no_display',r'^  Displays: <none>|No DisplayInfo found!'),
 ('welcome_window',r'WelcomeActivity.*inputConfig='),
 ('welcome_blocked',r'WelcomeActivity.*inputConfig=.*(NOT_TOUCHABLE|NOT_VISIBLE|DROP_INPUT|PAUSE_DISPATCHING|NO_INPUT_CHANNEL)'),
 ('welcome_touchable_region',r'WelcomeActivity.*touchableRegion=.*[0-9]'),
 ('dispatcher',r'Input Dispatcher State:'),
 ('dispatch_enabled',r'DispatchEnabled: (true|1)'),
 ('dispatch_frozen',r'DispatchFrozen: (true|1)'),
 ('has_recent_events',r'RecentQueue: length='),
 ('motion',r'MotionEvent[(].*displayId=0'),
 ('active_display',r'Viewport .*displayId=0,.*isActive=[[]1[]]'),
 ('wm_welcome_focus',r'mCurrentFocus=.*WelcomeActivity'),
 ('wm_dialog',r'WelcomeActivity.*type=(2|1003)[]]'),
 ('no_target',r'no touchable window|no targets were found|no focused window|no window has focus'),
 ('blocked_event',r'Dropping untrusted|Dropping .*input configuration|Dropping inconsistent|Dropped event because'),
 ('sf_link_failure',r'Failed to link to input service|Failed to register.*[Ww]indow[Ii]nfo'),
 ('sf_listener',r'Window Infos:'),
 ('sf_has_welcome',r'sf && /WelcomeActivity/'),
 ('sleep_timeout',r'Going to sleep due to timeout'),
 ('indicator_enabled',r'^1'),
)

def program():
    items=['/^BR_LOGS_BEGIN/{sf=0} /^BR_SF_BEGIN/{sf=1} /^  [A-Z]/{f=0} /^  FocusedWindows:/{f=1}']
    for i,(_,regex) in enumerate(FLAGS):
        clause=regex if ' && /' in regex else '/'+regex+'/'
        if i in (10,11,12,17):
            clause+=' && !sf'
        if i==27:
            clause+=' && FNR==1'
        items.append(clause+'{b['+str(i+1)+']=1}')
    items.append("END{for(i=1;i<=28;i++)v=v (b[i]?1:0);print v}")
    return " ".join(items)

def service():
    monitor=("report() { ( /system/bin/cmd settings get system show_touches; "
             "dumpsys -t 6 power; dumpsys -t 6 window windows; "
             "dumpsys -t 6 input | sed '/Input Dispatcher State at time of last ANR:/q'; "
             "echo BR_SF_BEGIN; dumpsys -t 6 SurfaceFlinger; echo BR_LOGS_BEGIN; "
             "logcat -d -b system -b main -v brief -s InputDispatcher:V InputManager:V "
             "SurfaceFlinger:W PowerManagerService:I ) | /system/bin/awk '"+program()+"'; }; ")
    cmd=monitor+"/system/bin/cmd settings put system show_touches 1"
    cmd+="; sleep 12; report | /system/bin/xargs -n 1 /system/bin/setprop debug.bloodrose.input.a"
    cmd+="; /system/bin/cmd settings put system screen_off_timeout 1800000; timeout 12 /system/bin/svc power stayon true"
    cmd+="; sleep 29; report | /system/bin/xargs -n 1 /system/bin/setprop debug.bloodrose.input.b"
    if len(FLAGS)!=28 or len(cmd)>=3600 or any(x in cmd for x in ('$', '\\', '"', chr(96), '\n', 'cmd input')):
        raise ValueError('Invalid RC shell block, bytes='+str(len(cmd)))
    lines=[
        '', 'on property:sys.boot_completed=1 && property:ro.boot.init_rc=/bloodrose/init.rc && property:ro.boot.prjname=20295',
        '    start br-input-report', '',
        'service br-input-report /system/bin/sh -c "'+cmd+'"',
        '    user shell', '    group shell log graphics', '    seclabel u:r:shell:s0',
        '    disabled', '    oneshot', '    timeout_period 121', '',
    ]
    for batch in ('a','b'):
        key='debug.bloodrose.input.'+batch
        lines.extend(['on property:'+key+'=* && property:ro.boot.init_rc=/bloodrose/init.rc && property:ro.boot.prjname=20295',
                      '    write /sys/kernel/bloodrose_input_status '+batch.upper()+'$'+'{'+key+'}', ''])
    return '\n'.join(lines).encode('ascii')
