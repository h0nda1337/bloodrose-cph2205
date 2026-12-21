"""Linux-only regression of the actual bit parser and event counter copied into #30."""
import subprocess as sp, tempfile, json, hashlib
from pathlib import Path
import input_flags as cfg
import dispatch_report as dr

HERE=Path(__file__).resolve().parent
K=HERE.parent/'kernel-build/kernel30-ft3518-01'
def c_source():
    ev=(K/'evdev.c').read_text()
    status=(K/'simpledrm.c').read_text()
    assert ev.index("if (input_event_to_user(buffer + read, &event))")<ev.index("br_evdev_copied(client, &event);")
    assert status.index("if (task_pid_nr(current) != 1)",status.index("static ssize_t br_phase_read(")) < status.index("if (offset == BR_INPUT_OFFSET)")
    assert "if (task_pid_vnr(current) != 1 || task_pid_nr(current) == 1" in status
    return r'''
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <assert.h>
#include <errno.h>
#include <linux/input.h>
typedef uint32_t u32;
#define BIT(k) (1U << (k))
#define BR_INPUT_BITS 28
''' + ev[ev.index("static void br_evdev_note("):ev.index("static void br_evdev_copied(")] + status[status.index("static int br_input_decode("):status.index("static ssize_t br_input_store(")] + r'''
int main(int argc, char *argv[]) {
    assert(argc==2);
    u32 mask=0, s[5]={0};
    for (unsigned i=0;i<29;i++) assert(br_input_decode(argv[1],i,&mask)==-EINVAL);
    assert(br_input_decode("C0000000000000000000000000000",29,&mask)==-EINVAL);
    assert(br_input_decode("A000000000000000000000000000z",29,&mask)==-EINVAL);
    assert(br_input_decode("B0000000000000000000000000000\n",30,&mask)==1 && mask==BIT(31));
    assert(br_input_decode("B1111111111111111111111111111",29,&mask)==1 && mask==0x8fffffffU);
    assert(br_input_decode(argv[1],strlen(argv[1]),&mask)==0);
    br_evdev_note(s, EV_ABS, ABS_MT_TRACKING_ID, 21, 271);
    br_evdev_note(s, EV_KEY, BTN_TOUCH, 1, 271);
    br_evdev_note(s, EV_ABS, ABS_MT_POSITION_X, 100, 271);
    br_evdev_note(s, EV_ABS, ABS_MT_POSITION_Y, 400, 271);
    br_evdev_note(s, EV_SYN, SYN_REPORT, 0, 271);
    br_evdev_note(s, EV_ABS, ABS_MT_TRACKING_ID, -1, 271);
    br_evdev_note(s, EV_KEY, BTN_TOUCH, 0, 271);
    br_evdev_note(s, EV_SYN, SYN_REPORT, 0, 271);
    br_evdev_note(s, EV_SYN, SYN_DROPPED, 0, 271);
    printf("BRINPUT/1 %u %u 0 %u %u %u %u %u\n",0x42524931U,mask,s[0],s[1],s[2],s[3],s[4]);
}
'''

def test():
    txt="""1
Event Hub State:
    4: touchpanel
      ConfigurationFile: /vendor/usr/idc/touchpanel.idc
      Enabled: true
Input Reader State (Nums of device: 2):
    Sources: TOUCHSCREEN
    Touch Input Mapper (mode - DIRECT):
      DisplayId: 0
      Viewport INTERNAL: displayId=0, uniqueId=local:1, port=1, orientation=0, logicalFrame=[0, 0, 1080, 2400], physicalFrame=[0, 0, 1080, 2400], deviceSize=[1080, 2400], isActive=[1]
Input Dispatcher State:
  DispatchEnabled: true
  DispatchFrozen: false
  FocusedDisplayId: 0
  FocusedWindows:
    displayId=0, name='com.test.WelcomeActivity'
      1: name='WelcomeActivity', inputConfig=NONE
    1: channelName='WelcomeActivity', windowName='WelcomeActivity', status=NORMAL, monitor=false, responsive=true
  RecentQueue: length=2
    MotionEvent(deviceId=4, eventTime=0, source=TOUCHSCREEN, displayId=0, action=DOWN)
    MotionEvent(deviceId=4, eventTime=1, source=TOUCHSCREEN, displayId=0, action=UP)
Input Dispatcher State at time of last ANR:
    DispatchFrozen: true
    StorageWarningActivity
    MotionEvent(deviceId=4, eventTime=2, source=TOUCHSCREEN, displayId=0, action=MOVE)
"""
    shell=cfg.service().decode().split('"')[1]
    sp.run(['sh','-nc',shell],check=True)
    def parse(text):
        return sp.check_output(['awk',cfg.program()],input=text,text=True).strip()
    bits=parse(txt)
    assert parse('')=='0'*28 and len(bits)==28
    assert parse('1\nTouch Input Mapper (mode - DISABLED):\n')[6]=='1'
    with tempfile.TemporaryDirectory() as tmp:
        app=Path(tmp)/'check'
        sp.run(['cc','-std=c11','-Wall','-Werror','-fsanitize=undefined','-fno-sanitize-recover=all',
                '-x','c','-','-o',app],input=c_source(),text=True,check=True)
        raw=sp.check_output([str(app),'A'+bits])
    report=dr.decode(raw)
    assert {name for name,flag in report['android_a'].items() if not flag}=={
        'disabled','pointer','dispatch_frozen','motion_move','motion_hover','windows_absent','storage_notice'}
    assert all(report['reader'].values()) and report['packets']==2 and report['dropped']==1
    assert report['btn_down']==report['btn_up']==1 and report['android_b'] is None
    return dict(fixture_only=True,passed=True,position_data_retained=False,
                code_sha256=hashlib.sha256(c_source().encode()).hexdigest(),sample_sha256=report['sha256'])
if __name__=='__main__':
    result=test()
    target=HERE/'wire-test.json'
    if target.exists():
        assert json.loads(target.read_bytes())==result
    else:
        target.write_text(json.dumps(result,indent=2)+'\n')
    print(result)
