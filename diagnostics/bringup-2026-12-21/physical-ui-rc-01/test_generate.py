"""Static #22 asset checks. No init interpreter, emulation or hardware."""
import json
import sys
import unittest

sys.dont_write_bytecode = True
import generate as gen


def enabled(text, command, event, props):
    """Model only the simple event and equality conditions used by these actions."""
    conditions = None
    for line in text.decode('ascii').splitlines():
        if line.startswith('on '):
            conditions = line[3:].split(' && ')
        if line.strip() == command:
            for cond in conditions:
                if cond.startswith('property:'):
                    k,v = cond[9:].split('=',1)
                    if props.get(k) != v:
                        return False
                elif cond != event:
                    return False
            return True
    raise ValueError('Unknown command '+command)


class TestAssets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.phone,cls.vm = gen.inputs()
        cls.result = gen.derive(cls.phone,cls.vm)
        cls.init = cls.result[gen.INIT]
        cls.zygote = cls.result[gen.ZYGOTE]
        cls.props = {'ro.boot.init_rc':'/bloodrose/init.rc','ro.boot.prjname':'20295'}

    def test_repeatable_header_and_manifest(self):
        header,receipt = gen.build()
        self.assertEqual(header,gen.OUT.read_bytes())
        self.assertEqual(receipt,gen.RECEIPT.read_bytes())
        self.assertEqual(gen.decode(header),self.result)
        self.assertEqual(json.loads(receipt)['assets'],gen.inventory(self.result))
        self.assertEqual(len(self.result),17)
        self.assertNotIn(gen.PRODUCT,self.result)
        self.assertEqual(self.result[gen.CPU],self.phone[gen.CPU])

    def test_rc_closure(self):
        info = gen.check_imports(self.result)
        self.assertEqual(info['local_rc'],12)
        self.assertEqual(len(info['direct_system_imports']),16)
        self.assertEqual(len(info['required_vendor_imports']),3)
        for key in ('bloodrose/hidl.rc','bloodrose/storage.rc','bloodrose/virtio-drm.rc',
                    'bloodrose/normal-apex.rc','bloodrose/stock-binder.rc'):
            self.assertEqual(self.result[key],self.phone[key])

    def test_real_actions_are_conditional(self):
        cases = [
            (self.init, 'setprop persist.sys.bootanim.play_sound false', 'early-init', {}),
            (self.init, 'start vold', None, {'servicemanager.ready':'true'}),
            (self.init, 'start storaged', None, {'apexd.status':'ready'}),
            (self.zygote, 'mount bpf bpf /sys/fs/bpf nodev noexec nosuid', 'init', {}),
            (self.zygote, 'trigger load_bpf_programs', None, {'apexd.status':'ready'}),
            (self.zygote, 'start netd', 'bloodrose-zygote-start', {}),
            (self.zygote, 'start zygote', 'bloodrose-zygote-start', {}),
            (self.zygote, 'start zygote_secondary', 'bloodrose-zygote-start', {}),
        ]
        for src,command,event,extra in cases:
            with self.subTest(command=command):
                self.assertTrue(enabled(src,command,event,self.props|extra))
                self.assertFalse(enabled(src,command,event,extra|{'ro.boot.hardware':'bloodrose_virt'}))
                for key in self.props:
                    self.assertFalse(enabled(src,command,event,self.props|extra|{key:'wrong'}))
                if event:
                    self.assertFalse(enabled(src,command,'wrong-event',self.props|extra))
                if extra:
                    self.assertFalse(enabled(src,command,event,self.props))

    def test_fixed_debug_markers_require_observed_state(self):
        for marker,extra in [('BOOTANIM_EXIT_STOPPED',{'service.bootanim.exit':'1','init.svc.bootanim':'stopped'}),
                             ('ANDROID_BOOT_COMPLETED',{'sys.boot_completed':'1'})]:
            command = f'write /dev/kmsg "<7>BLOODROSE_{marker}"'
            self.assertTrue(enabled(self.init,command,None,self.props|extra))
            for key in extra:
                self.assertFalse(enabled(self.init,command,None,self.props|extra|{key:'0'}))
                self.assertNotIn(('setprop '+key+' ').encode(), self.init)

    def test_reject_simulated_regressions(self):
        for key,data in [
            (gen.PRODUCT,self.phone[gen.PRODUCT]),(gen.CPU,b'{}'),
            (gen.ZYGOTE,self.vm[gen.ZYGOTE]),(gen.INIT,self.init.replace(gen.PHYSICAL,gen.VIRTUAL,1)),
            (gen.INIT,self.init.replace(b'start vold',b'mount_all /fstab.invalid')),
            (gen.INIT,self.init.replace(b'start storaged',b'setprop sys.boot_completed 1')),
            (gen.INIT,self.init.replace(b'start lmkd',b'start invalid')),
            (gen.INIT,self.init.replace(b'start installd',b'start installd\n    write /dev/block/test bad')),
            (gen.ZYGOTE,self.zygote.replace(b'trigger load_bpf_programs',b'start netd')),
            (gen.ZYGOTE,self.zygote.replace(b'wait_for_prop odsign.verification.done 1',b'')),
            (gen.PROP,self.result[gen.PROP]+b'ro.boot.hardware=bloodrose_virt\n')]:
            with self.subTest(asset=key),self.assertRaises(ValueError):
                gen.validate(self.phone,self.vm,self.result|{key:data})


if __name__=='__main__':
    unittest.main(verbosity=2)
