"""Two anonymous status snapshots for #31e. The phone sends only a 28-bit mask per sample."""

FLAGS=('setup_complete','setup_incomplete','provisioned','unprovisioned','awake','asleep','staying_awake',
       'resumed_wizard','resumed_launcher','resumed_fallback','resumed_systemui','resumed_other',
       'focus_wizard','focus_launcher','focus_fallback','focus_systemui','focus_other',
       'no_focus','no_display','dispatch_enabled','dispatch_frozen','wizard_layer','launcher_layer',
       'systemui_layer','storage_warning','launcher_failure','wizard_failure','systemui_failure')

def program():
    # Section and field anchors keep unrelated activity names out of the report.
    # Numeric literals are kept 1-based to match Android awk.
    groups=[
        'function app(n){if(/com[.](google[.]android|ape)[.]setupwizard/)b[n]=1;else if(/com[.]motorola[.]launcher3/)b[n+1]=1;else if(/FallbackHome/)b[n+2]=1;else if(/com[.]android[.]systemui/)b[n+3]=1;else b[n+4]=1}',
        '/^BU1/{b[1]=1} /^BU0/{b[2]=1} /^BD1/{b[3]=1} /^BD0/{b[4]=1}',
        '/^  mWakefulness=Awake/{b[5]=1} /^  mWakefulness=(Asleep|Dozing|Dreaming)/{b[6]=1} /^  mStayOn=true/{b[7]=1}',
        '/^  [A-Z]/{f=0} /^  FocusedWindows:/{f=1} /^BSF/{f=0;s=1} /^BLOG/{s=0;l=1}',
        's&&/ActivityRecordInputSink|Background for - |Transition Root|Splash Screen|SnapshotStartingWindow/{next}',
        '!s&&!l&&/topResumedActivity=.* u0 .* d0[}]/{app(8)}',
        'f&&/^    displayId=0, name=/{app(13)}',
        '/^  FocusedWindows: <none>/{b[18]=1} /^  Displays: <none>|No DisplayInfo found!/{b[19]=1}',
        '/^  DispatchEnabled: (true|1)/{b[20]=1} /^  DispatchFrozen: (true|1)/{b[21]=1}',
        's&&/com[.](google[.]android|ape)[.]setupwizard[[:punct:]]/{b[22]=1} s&&/com[.]motorola[.]launcher3/{b[23]=1} s&&/com[.]android[.]systemui/{b[24]=1}',
        '!l&&/StorageWarningActivity/{b[25]=1}',
        'l&&/am_(anr|crash)/{if(/com[.]motorola[.]launcher3/)b[26]=1;if(/com[.](google[.]android|ape)[.]setupwizard/)b[27]=1;if(/com[.]android[.]systemui/)b[28]=1}',
        'END{for(i=1;i<=28;i++)v=v (b[i]?1:0);print v}'
    ]
    return ' '.join(groups)

def service():
    cmd=("report() { ( cmd settings get secure user_setup_complete | sed 's/^/BU/'; "
         "cmd settings get global device_provisioned | sed 's/^/BD/'; dumpsys -t 6 power; "
         "dumpsys -t 6 activity activities; dumpsys -t 6 input | sed '/Input Dispatcher State at time of last ANR:/q'; "
         "echo BSF; dumpsys -t 6 SurfaceFlinger --list; echo BLOG; "
         "logcat -b events -d -v brief -s am_crash:I am_anr:I ) | /system/bin/awk '"+program()+"'; }; "
         "cmd settings put system show_touches 1; sleep 12; report | xargs -n 1 setprop debug.bloodrose.input.a; "
         "cmd settings put system screen_off_timeout 1800000; timeout 12 svc power stayon true; "
         "for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18; do sleep 12; "
         "if timeout 4 cmd settings get secure user_setup_complete | grep -qx 1; then break; fi; done; "
         "sleep 12; report | xargs -n 1 setprop debug.bloodrose.input.b")
    if (len(FLAGS)!=28 or len(set(FLAGS))!=28 or len(cmd)>=3500 or
        any(t in cmd for t in ('$', '\\', '"', chr(96), '\n', 'cmd input', 'cmd battery', 'sys.powerctl', 'reboot'))):
        raise ValueError('Invalid RC probe, bytes='+str(len(cmd)))
    lines=['','on property:sys.boot_completed=1 && property:ro.boot.init_rc=/bloodrose/init.rc && property:ro.boot.prjname=20295',
           '    start br-screen-report','','service br-screen-report /system/bin/sh -c "'+cmd+'"',
           '    user shell','    group shell log graphics','    seclabel u:r:shell:s0',
           '    disabled','    oneshot','    timeout_period 340','']
    for batch in ('a','b'):
        key='debug.bloodrose.input.'+batch
        lines.extend(['on property:'+key+'=* && property:ro.boot.init_rc=/bloodrose/init.rc && property:ro.boot.prjname=20295',
                      '    write /sys/kernel/bloodrose_input_status '+batch.upper()+'$'+'{'+key+'}', ''])
    return '\n'.join(lines).encode('ascii')
