"""Read-only sources, disposable control image, no device transports."""
import gzip
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
import rehearse25 as r

class Offline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original=r.pack.AndroidV2(r.read(r.pack.PARENT,r.pack.PARENT_SHA,r.pack.PARTITION_SIZE)).header
        cls.kernels=dict(r.registry.RAM_KERNELS)

    def test_control_and_header(self):
        with TemporaryDirectory(prefix='.rehearse-',dir=r.HERE) as temp:
            build,entries,volumes=r.control(Path(temp))
            self.assertEqual(build['candidate_sha256'],r.CONTROL_REPORT['candidate_sha256'])
            self.assertTrue(build['ramdisk_round_trip'] and build['stock_avb_properties_verified'])
            self.assertEqual(entries['fixtures/policy.bin'][1],r.CONTROL_REPORT['policy_sha256'])
            self.assertEqual(len(volumes),5)
            self.assertEqual(self.kernels,r.registry.RAM_KERNELS)
            self.assertFalse(build['retained_image'])
        self.assertFalse(Path(temp).exists())
        ctrl,_=r.pack.append_cmdline_tokens(self.original,list(r.BASE_TOKENS))
        new,delta=r.tokens25(self.original,list(r.BASE_TOKENS))
        self.assertEqual(delta['tokens_added'],[t.decode() for t in (*r.BASE_TOKENS,r.BRD)])
        self.assertEqual(new[:64],ctrl[:64])
        self.assertEqual(new[576:],ctrl[576:])
        self.assertEqual(new[64:576].rstrip(b'\0'),ctrl[64:576].rstrip(b'\0')+b' '+r.BRD)
        self.assertLess(len(new[64:576].rstrip(b'\0')),512)
        self.assertEqual(self.kernels,r.registry.RAM_KERNELS)

    def test_reject_malformed_tokens(self):
        for extra in (b'brd.rd_size=8192',b'brd.rd_size',r.BRD,b'--'):
            field=self.original[64:576].rstrip(b'\0')+b' '+extra
            changed=self.original[:64]+field.ljust(512,b'\0')+self.original[576:]
            with self.assertRaises(ValueError):
                r.tokens25(changed,list(r.BASE_TOKENS))
        with self.assertRaises(ValueError):
            r.tokens25(self.original,[*r.BASE_TOKENS,r.BRD])
        with self.assertRaises(ValueError):
            r.tokens25(self.original[:608]+b'x'+self.original[609:],list(r.BASE_TOKENS))

    def test_reject_wrong_launchers(self):
        with self.assertRaises(ValueError):
            r.helper_pair(24)
        with self.assertRaises(ValueError):
            r.launcher(22,'0'*64,r.CONTROL_REPORT['volume_manifest_sha256'])
        with self.assertRaises(ValueError):
            r.launcher(22,r.CONTROL_REPORT['compile_receipt_sha256'],'f'*64)
        with self.assertRaises((ValueError, FileNotFoundError)):
            r.launcher(25,r.CONTROL_REPORT['compile_receipt_sha256'],r.CONTROL_REPORT['volume_manifest_sha256'])

    def test_physical_kernel(self):
        data=r.kernel()
        self.assertEqual(data['files']['Image']['sha256'],r.PROFILE.sha256)
        self.assertEqual(data['files']['candidate.config']['sha256'],r.CONFIG_SHA)
        self.assertEqual(data['config_symbol_delta'],{
            'CONFIG_DMABUF_HEAPS_SYSTEM':['n','y'],'CONFIG_TMPFS_POSIX_ACL':['n','y']})
        build,verify=r.helper_pair(25)
        for helper in (build,verify):
            self.assertEqual(helper.__globals__['RAM_KERNELS'],self.kernels|{25:r.PROFILE})
        self.assertEqual(r.registry.RAM_KERNELS,self.kernels)

    def test_reproducible_compression(self):
        data=bytes(range(256))*91
        encoded=r.compress_for_control(data,6,0)
        self.assertEqual(encoded[9],10)
        self.assertEqual(gzip.decompress(encoded),data)
        with self.assertRaises(ValueError):
            r.compress_for_control(data,6,1)

if __name__=='__main__':
    unittest.main()
