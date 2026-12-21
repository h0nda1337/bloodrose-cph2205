"""Read-only inventory and ELF tests for the diskless audio candidate."""
from copy import deepcopy
import re
import unittest
from build_audio import *

RECEIPT='07bdaa964f6c2f325de74b5bfa1ba46ba7c689a99eede53339d4a121a49bc2df'


class AudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proof=record(HERE/'overlay'/REPORT,RECEIPT)
        cls.added=cls.proof['audio_hal']['entries']
        with mount(BASE) as root:
            cls.old=inventory(root)
        with mount(HERE/'overlay'/NAME,cls.proof['image_sha256']) as root:
            cls.new=inventory(root)
            cls.xml={n:ET.parse(root/n).getroot() for n in XML+[VINTF,EFFECT_VINTF]}
            cls.needed={n:dynamic(root/n) for n in cls.added if n==SERVICE or n.endswith('.so')}
            cls.stub_imports,cls.stub_exports=symbols(root/PRIMARY)
            cls.factory_symbols=symbols(root/DEVICES)[1]
            cls.effects_symbols=symbols(root/EFFECT)[1]
            cls.rc=(root/RC).read_text()

    def test_originals(self):
        exact,diff=verify_tree(self.old,self.new,self.added)
        self.assertEqual(exact,self.proof['comparison'])
        self.assertEqual(diff,self.proof['comparison_to_vm38'])
        for k,item in self.old['entries'].items():
            if item['type']=='regular':
                self.assertEqual(self.new['entries'][k],item)

    def test_xml(self):
        includes={n.get('href') for n in self.xml[POLICY_XML].iter() if n.get('href')}
        self.assertEqual(includes,{Path(n).name for n in XML[1:4]})
        self.assertEqual(self.xml[XML[1]].get('name'),'primary')
        self.assertEqual(self.xml[VINTF].findtext('hal/interface/name'),'IDevicesFactory')
        self.assertEqual(self.xml[EFFECT_VINTF].findtext('hal/fqname'),'@7.0::IEffectsFactory/default')
        self.assertEqual(self.rc.splitlines()[0],'service vendor.audio-hal /vendor/'+SERVICE)
        plugins={SFX+'/'+n.get('path') for n in self.xml[EFFECT_XML].findall('./{*}libraries/{*}library')}
        self.assertEqual(plugins,{name for name in self.added if name.startswith(SFX+'/')})
        self.assertEqual(len(plugins),7)

    def test_silent_primary(self):
        self.assertIn('HIDL_FETCH_IDevicesFactory',self.factory_symbols)
        self.assertIn('HIDL_FETCH_IEffectsFactory',self.effects_symbols)
        self.assertIn('HMI',self.stub_exports)
        self.assertEqual({n.split('@')[0] for n in self.stub_imports},STUB_IMPORTS)
        self.assertEqual(len(self.needed),27)
        libs=set().union(*self.needed.values())
        self.assertFalse([lib for lib in libs if re.search('alsa|bluetooth|r_submix',lib)])
        self.assertNotIn(LEGACY,self.added)
        for name,signature in SDK_PINS.items():
            if name==POLICY_XML:
                continue
            self.assertEqual(self.added[DEVICES if name==LEGACY else name]['sha256'],signature)

    def test_each_entry(self):
        for n,item in self.new['entries'].items():
            with self.subTest(path=n),self.assertRaises(ValueError):
                damaged=deepcopy(self.new)
                damaged['entries'][n]['xattrs']={}
                verify_tree(self.old,damaged,self.added)

    def test_damage(self):
        for change in (lambda e:e.pop(PRIMARY),lambda e:e.pop(VINTF),
                       lambda e:e[FSTAB].update(mode='0644'),lambda e:e[ELF].update(sha256='0'*64),
                       lambda e:e[SERVICE].update(selinux='u:object_r:vendor_file:s0'),
                       lambda e:e[RC].update(type='symlink'),lambda e:e['lib64'].update(nlink=99),
                       lambda e:e.update(extra=e[RC])):
            with self.subTest(line=change.__code__.co_firstlineno),self.assertRaises(ValueError):
                damaged=deepcopy(self.new)
                change(damaged['entries'])
                verify_tree(self.old,damaged,self.added)


if __name__=='__main__':
    unittest.main(verbosity=2)
