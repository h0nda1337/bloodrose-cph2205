"""Exercise observer parsing in isolation. No QEMU or USB access."""
import unittest

from verify_vm import BASE, BASE_SHA, check, membership

EXAMPLE = """BRCPU_BEGIN
BRCPU_BOOT
131
BRCPU_TOP
92
131
[   5.510][  T128] sched: other text
BRCPU_SF
78
BRCPU_FOREGROUND
78
91
BRCPU_ONLINE
0-1
BRCPU_END
"""


class TestGroups(unittest.TestCase):
    def test_members(self):
        got = membership(EXAMPLE, ['131'])
        self.assertTrue(got['player_in_top_app'])
        self.assertTrue(got['compositor_in_foreground'])
        self.assertEqual(got['sections']['ONLINE'], ['0-1'])

    def test_wrong_namespace(self):
        self.assertFalse(membership(EXAMPLE, ['266'])['player_in_top_app'])

    def test_unrelated_display_data(self):
        got = membership(EXAMPLE+'16666666\n', ['131'])
        self.assertEqual(got['sections']['END'], [])

    def test_no_proof(self):
        for log in ('',EXAMPLE*2, EXAMPLE.replace('BRCPU_TOP',''),EXAMPLE[:-12],
                    EXAMPLE.replace('BRCPU_BOOT','BRCPU_SF')):
            got = membership(log,['131'])
            self.assertFalse(got['player_in_top_app'] or got['compositor_in_foreground'])

    def test_missing_group(self):
        got = membership(EXAMPLE.replace('78\n91','91'),['131'])
        self.assertTrue(got['player_in_top_app'])
        self.assertFalse(got['compositor_in_foreground'])

    def test_bad_access(self):
        got = membership(EXAMPLE.replace('92\n131','cat: Permission denied'),['131'])
        self.assertFalse(got['player_in_top_app'])

    def test_real_negative_control(self):
        _, _, baseline = check(BASE, BASE_SHA)
        self.assertEqual(len(baseline['failed_profiles']), 6)
        self.assertEqual(baseline['failed_by_role']['kernel_bootanim_exec_pids'],['MaxPerformance'])
        self.assertFalse(baseline['membership']['complete'])


if __name__ == '__main__':
    unittest.main()
