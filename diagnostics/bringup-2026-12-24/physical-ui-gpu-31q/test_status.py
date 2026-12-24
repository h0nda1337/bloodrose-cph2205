"""Local tests for the new scalar-only Android report."""
import gpu_flags as f
import gpu_report as r
import subprocess as sp

def apply(lines):
    value=sp.check_output(['awk',f.program()],input=lines.encode(),timeout=3).decode().strip()
    assert len(value)==28 and set(value)<={'1','0'},value
    fields=[r.HEAD,2**31+int(value[::-1],2),0,0,0,0,0,0]
    return r.decode(('BRINPUT/7 '+' '.join(map(str,fields))+'\n').encode())['android_a']

def test():
    lines='  topResumedActivity=ActivityRecord{ x u0 com.google.android.setupwizard/.SetupWizardActivity }\nBSF\ncom.google.android.setupwizard/hello\nBEVT\nBGLES\n'
    assert f.service().count(b'BloodRoseGLES:I')==1
    one=apply(lines+'br31q 93 12 20 39 3 0\n')
    assert one['wizard_resumed'] and one['wizard_layer'] and one['log'] and one['shown']==93
    assert (one['multi'],one['latest_fallback'],one['mean_cost_floor_ms'])==(7,None,32) and one['multi_clipped']
    assert apply(lines+'br31q 93 6 20 39 3 0\n')['multi']==6
    assert not apply(lines)['log']
    assert not apply(lines+'br31q 1 5 0 7 0 0\nbr31q 1 1 1048576 7 0 0\n')['log']
    assert not apply(lines+'do not export arbitrary data\n')['log']
    assert apply(lines+'br31q 12 0 31 8 0 0\nbr31q 128 65 23 20 7 0\n')['shown']==128
    hi=apply(lines+'br31q 1024 72 0 189 0 0\n')
    assert hi['cost_clipped'] and hi['multi_clipped'] and hi['shown_clipped']
    assert f.service().count(b'sleep 14;')==1 and f.service().count(b'sleep 26;')==1
    for code in range(51):
        v=apply(lines+f'br31q 48 26 30 55 2 {code}\n')
        assert v['final_copy_saved_pct_floor']==((code-1)*2 if code else None),v
        assert v['final_copy_interval_pct']==(2 if code else None)
        assert v['mean_cost_floor_ms']==48 and v['multi']==7 and v['shown']==48
    for row in ['br31p 48 7','br31k 42 21 28 95 0','br31q 1 1 30 40 5 51','br31q 1 0 30 40 5 3x',
                'br31q 0 0 30 40 5 6','br31q 5 1 30 40 5 1 2','br31q 2 1 2 3 0 -1']:
        assert not apply(lines+row+'\n')['log']
    for code in range(51,64):
        try:r.sample((1<<31)|9|256|((code&7)<<4)|((code>>3)<<21))
        except ValueError:pass
        else:raise AssertionError('impossible copy savings code')
    print('51 valid and 13 rejected savings codes, excluding malformed and old reports')
    for k in range(32):
        v=apply(lines+f'br31q 0 0 {k} 0 1 0\n')
        assert v['latest_fallback']==k and not v['multi'] and not v['shown']
    for k,name in enumerate(r.STAGES):
        rc=4+(k<<5)+(30<<10)+(1<<16)
        v=apply(lines+f'br31q 0 0 {rc} 0 1 0\n')
        assert v['latest_fallback']==4 and v['stage']==name and v['detail']==30 and v['egl_error']=='0x3001',v
    v=apply(lines.replace('BGLES','boot_progress_system_run\nboot_progress_system_run\nam_crash com.motorola.launcher3\nBGLES')+'br31q 0 0 30 0 1 0\n')
    assert v['multiple_system_starts'] and v['framework']=='launcher_anr_or_crash'
    v=apply(lines.replace('com.google.android.setupwizard','com.motorola.launcher3'))
    assert v['framework']=='launcher_resumed_and_layer' and not v['log'] and not v['wizard_layer']
    for bits in (2**31+8,2**31+(2<<18)+9,2**32,12345,2**31+(1025<<8)+1):
        try: r.sample(bits)
        except ValueError:pass
        else:raise AssertionError('wrong bitmask')
    print('OK 28-bit samples, 32 states, all 24 EGL/Zink phases, layered home, restarts and failure checks')

if __name__=='__main__': test()
