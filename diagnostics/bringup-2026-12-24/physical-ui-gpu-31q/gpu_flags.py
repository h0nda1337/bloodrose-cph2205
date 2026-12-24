"""Two fixed-size GPU samples. Last output-copy savings measured on successful primary presents. No strings or PIDs leave Android."""
def program():
    return ' '.join((
        'function put(first,n,x){if(x>=2^n)x=2^n-1; for(i=0;i<n;i++){b[first+i]=int(x)%2;x=int(x/2)}}',
        '/topResumedActivity=.* u0 /{if(/com[.](google[.]android|ape)[.]setupwizard/)b[2]=1;if(/FallbackHome/)a=1;if(/com[.]motorola[.]launcher3/)a=2}',
        '/^BSF/{s=1;next} /^BEVT/{s=0;e=1;next}',
        's&&/ActivityRecordInputSink|Background for - |Transition Root|Splash Screen|SnapshotStartingWindow/{next}',
        's&&/com[.](google[.]android|ape)[.]setupwizard[[:punct:]]/{b[3]=1}',
        's&&/com[.]motorola[.]launcher3/{h=1}',
        'e&&/boot_progress_system_run/{starts++}',
        'e&&/am_(anr|crash)/{if(/com[.]motorola[.]launcher3/)bad=4;if(/com[.](google[.]android|ape)[.]setupwizard/)bad=5;if(/com[.]android[.]systemui/)bad=6;if(/system_server/)bad=7}',
        '/^BGLES/{while((getline row)>0){if(row~/^br31q [0-9]+ [0-9]+ [0-9]+ [0-9]+ [0-9]+ [0-9]+/&&split(row,m)==7&&m[7]!~/[^0-9]/&&m[3]+0<=m[2]+0&&m[4]+0<1048576&&m[7]+0<=50&&(m[2]+0>0||m[7]+0==0)){b[1]=1;ok=m[2]+0;multi=m[3]+0;why=m[4]+0;cost=m[5]+0;saved=m[7]+0}}}',
        'END{b[4]=(ok>0);put(5,3,bad?bad:(a==2&&h?3:a));b[8]=(starts>1);',
        'if(ok){put(5,3,saved%8);put(9,10,ok);put(19,3,multi);put(22,3,int(saved/8));put(25,4,int(cost/8))}else put(9,20,why);',
        'for(i=1;i<=28;i++)v=v (b[i]?1:0);print v}'))
def service():
    cmd=("report() { ( dumpsys -t 6 activity activities; echo BSF; dumpsys -t 6 SurfaceFlinger --list; "
         "echo BEVT; logcat -b events -d -v brief -s am_crash:I am_anr:I boot_progress_system_run:I; "
         "echo BGLES; logcat -b main -d -v raw -s BloodRoseGLES:I ) | /system/bin/awk '"+program()+"'; }; "
         "cmd settings put system show_touches 1; "
         "cmd settings put system screen_off_timeout 1800000; timeout 12 svc power stayon true; "
         "sleep 14; report | xargs -n 1 setprop debug.bloodrose.input.a; sleep 26; report | xargs -n 1 setprop debug.bloodrose.input.b")
    if (len(cmd)>=3500 or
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
