"""Checks on the derived RC only. No guest, Android runtime or phone."""
import json
import sys
import unittest

sys.dont_write_bytecode=True
import generate_audio as gen


class AudioAssets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base,cls.vm,cls.overlay = gen.inputs()
        cls.result = gen.derive(cls.base,cls.vm)

    def test_reproducible_header(self):
        header,report = gen.build()
        self.assertEqual(header,gen.OUTPUT.read_bytes())
        self.assertEqual(report,gen.REPORT.read_bytes())
        self.assertEqual(gen.decode(header),self.result)
        self.assertEqual(len(self.result),17)
        self.assertEqual(self.result[gen.INIT],self.base[gen.INIT])
        self.assertNotIn('product/etc/build.prop',self.result)

    def test_only_fstab_and_audio(self):
        difference = {k for k in self.result if self.result[k]!=self.base[k]}
        self.assertEqual(difference,{gen.PROP,gen.ZYGOTE})
        self.assertEqual(self.result[gen.PROP], self.base[gen.PROP]+b'ro.boot.fstab_suffix=mt6779\n')
        self.assertEqual(self.result[gen.ZYGOTE],self.vm[gen.ZYGOTE].replace(gen.previous.VIRTUAL,gen.previous.PHYSICAL))
        self.assertNotIn(b'ro.boot.hardware=',self.result[gen.PROP])
        self.assertNotIn(b'ro.hardware.audio.primary=',self.result[gen.PROP])
        self.assertEqual(self.result[gen.ZYGOTE].count(gen.previous.PHYSICAL),3)

    def test_mount_manifest(self):
        info = json.loads(gen.REPORT.read_bytes())
        self.assertEqual(len(info['imports']['direct_system_imports']),17)
        self.assertEqual(len(info['imports']['required_vendor_imports']),4)
        table,*files = info['required_file_bindings_from_graphics']
        self.assertEqual((table['target'],table['bytes'],table['mode']),('vendor/etc/fstab.mt6779',133,'0444'))
        self.assertEqual(table['sha256'],gen.digest(gen.TABLE))
        self.assertEqual(gen.TABLE.split()[:3],[b'tmpfs',b'/data',b'tmpfs'])
        self.assertEqual(gen.TABLE.count(b'\n'),1)
        self.assertEqual([r['source'] for r in files],self.overlay['audio_hal']['config_files'])
        self.assertEqual(len(set(r['target'] for r in files)),5)
        self.assertTrue(all(r['target']=='vendor/'+r['source'] and r['mode']=='0644' for r in files))

    def test_wrong_board_or_conflicting_suffix(self):
        base = '[ro.board.platform]: [mt6779]\n[ro.boot.hardware]: [mt6779]\n[ro.boot.prjname]: [20295]\n'
        gen.check_target(base)
        for bad in [base+base, base.replace('20295','0'),base.replace('mt6779','wrong'),
                    base+'[ro.boot.fstab_suffix]: [other]\n']:
            with self.assertRaises(ValueError):
                gen.check_target(bad)

    def test_no_changed_controls(self):
        z = self.result[gen.ZYGOTE]
        for key,value in [(gen.ZYGOTE,self.vm[gen.ZYGOTE]),(gen.ZYGOTE,z.replace(gen.START,b'')),
                          (gen.ZYGOTE,z.replace(gen.DIRECTORIES,b'')),
                          (gen.ZYGOTE,z.replace(gen.START,b'    start audioserver\n    start vendor.audio-hal\n')),
                          (gen.ZYGOTE,z.replace(b'trigger load_bpf_programs',b'start netd')),
                          (gen.PROP,self.base[gen.PROP]+b'ro.hardware.platform=mt6779\n'),
                          (gen.PROP,self.result[gen.PROP]+gen.SUFFIX),
                          (gen.INIT,self.result[gen.INIT]+b'\non init\n    class_start main\n')]:
            with self.subTest(key=key),self.assertRaises(ValueError):
                gen.validate(self.base,self.result|{key:value})


if __name__=='__main__':
    unittest.main(verbosity=2)
