"""Test the exact shell filter offline using fully synthetic Android state."""
from pathlib import Path
import json
from hashlib import sha256
import subprocess
from input_flags import FLAGS,service,program
from dispatch_report import decode

def check(text):
    raw=subprocess.check_output(['awk',program()],input=text.encode())
    assert len(raw)==29 and raw[-1:]==b'\n' and set(raw[:-1])<=set(b'10')
    bits=sum(int(v)<<i for i,v in enumerate(raw.decode().strip()))|(1<<31)
    packet=f'BRINPUT/1 {0x42524931} {bits} 0 511 142 0 26 26\n'.encode()
    got=decode(packet)
    return {k for k,v in got['android_a'].items() if v}

def test():
    body=service()
    assert len(FLAGS)==len(set(a for a,b in FLAGS))==28
    assert max(map(len,body.splitlines()))<3600 and body.count(program().encode())==1
    assert b'cmd input' not in body and body.count(b'svc power stayon true')==1
    assert body.count(b'setprop debug.bloodrose.input.')==2 and body.count(b'write /sys/kernel/bloodrose_input_status ')==2
    assert not check('unknown\n')
    good="""1
  mWakefulness=Awake
  mStayOn=true
  mScreenOffTimeoutSetting=1800000
  mCurrentFocus=Window{ab3 u0 com.google.android.setupwizard/.user.WelcomeActivity}
Event Hub State:
  Interactive: true
    Viewport INTERNAL: displayId=0, type=0, isActive=[1]
Input Dispatcher State:
  DispatchEnabled: true
  DispatchFrozen: false
  FocusedApplications:
    displayId=0, name='WelcomeActivity', dispatchingTimeout=5000ms
  FocusedWindows:
    displayId=0, name='WelcomeActivity'
  Windows:
      4: name='WelcomeActivity', id=8, displayId=0, inputConfig=DEFAULT, touchableRegion=[0,0][1080,2400]
  RecentQueue: length=3
    MotionEvent(deviceId=2, eventTime=11, source=TOUCHSCREEN, displayId=0, action=DOWN)
BR_SF_BEGIN
Window Infos:
WelcomeActivity Surface
BR_LOGS_BEGIN
"""
    a=check(good)
    assert a=={'event_hub','interactive','awake','long_timeout','staying_awake','focus_welcome',
               'welcome_window','welcome_touchable_region','dispatcher','dispatch_enabled',
               'has_recent_events','motion','active_display','wm_welcome_focus',
               'sf_listener','sf_has_welcome','indicator_enabled'},a
    b=check("""0
  mWakefulness=Dozing
  FocusedApplications:
    displayId=0, name='WelcomeActivity', dispatchingTimeout=4000ms
  FocusedWindows: <none>
  FocusRequests:
    displayId=0, name='WelcomeActivity' result='NO_WINDOW'
  Displays: <none>
  Windows: <none>
  DispatchFrozen: true
    Window #2 Window{abc u0 WelcomeActivity}, [type=1003]-[Surface
BR_SF_BEGIN
WelcomeActivity inputConfig=ROUTE
BR_LOGS_BEGIN
Failed to link to input service
Going to sleep due to timeout
Dropping event because no targets were found: test
Dropping untrusted touch event due to test
""")
    assert b=={'asleep','no_focused_window','no_display','no_windows','dispatch_frozen','wm_dialog',
               'sf_has_welcome','sf_link_failure','sleep_timeout','no_target','blocked_event'},b
    c=check("      8: name='WelcomeActivity', inputConfig=NOT_TOUCHABLE\n    Windows: <none>\n")
    assert c=={'welcome_window','welcome_blocked'},c
    assert a|b|c==set(n for n,_ in FLAGS)
    command=next(l.split(b'"',1)[1][:-1] for l in body.splitlines() if l.startswith(b'service '))
    subprocess.run(['/bin/sh','-n','-c',command.decode()],check=True)
    return dict(passed=True,cases=4,flag_count=len(a|b|c),fixture_only=True,sha256=sha256(body).hexdigest())
if __name__=='__main__':
    result=test()
    print(result)
    path=Path(__file__).resolve().parent/'route-test.json'
    if path.exists():
        assert result==json.loads(path.read_bytes())
    else:
        path.write_bytes((json.dumps(result,indent=2)+'\n').encode())
