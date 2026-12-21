"""Exercise the real control plus in-memory parser and alignment cases only."""
from dataclasses import replace
import json
import sys
import unittest

sys.dont_write_bytecode = True
import check_player as check
from cpu_receive import decode_cpu
from segments import NAMES, pair


class OfflineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.control, cls.rows = check.control()
        cls.base = check.inputs(check.BASE)
        cap = check.CONTROL/'capture'
        cls.wire = (cap/'phase-wire.bin').read_bytes()
        cls.movie = (cap/'movie-wire.bin').read_bytes()
        cls.cpu = (cap/'cpu-wire.bin').read_bytes()
        cls.events = [json.loads(s) for s in (cap/'cadence.jsonl').read_bytes().splitlines()]
        cls.phases = check.read(cap/'phases.json')

    def test_existing_control(self):
        self.assertEqual(self.control['cadence']['reason'], 'full')
        self.assertEqual(len(self.rows), 128)
        self.assertEqual(self.control['post_enforcement_updates'], len(self.rows))
        p = pair(self.rows, self.rows)
        self.assertEqual(p['paired_count'], 127)
        self.assertFalse(p['unmatched_candidate'] or p['unmatched_control'])
        self.assertTrue(all(r['delta_ns'] == 0 for r in p['pairs']))
        self.assertEqual([v['count'] if v else 0 for v in p['windows'].values()], [1, 60, 41, 25, 0])
        self.assertEqual(p['common_endpoints'][0]['control']['from_black_ns'], 1_726_793_539)
        self.assertEqual(p['common_endpoints'][-1]['candidate']['from_black_ns'],
                         self.rows[-1]['completion_ns']-self.rows[0]['completion_ns'])
        self.assertEqual([p['common_endpoints'][i]['pass_number'] for i in (61,102)], [1,2])
        self.assertEqual([v['count'] for v in p['part1_by_pass'].values()], [41,25])

    def test_control_cannot_be_candidate(self):
        with self.assertRaisesRegex(ValueError, 'not registered|separate candidate'):
            check.compare(check.CONTROL)
        with self.assertRaisesRegex(ValueError, 'Only #22'):
            check.registered('movie-cpu')
        with self.assertRaisesRegex(ValueError, 'private-graphics'):
            check.single_change(self.base, self.base)

    def test_policy_and_nonprivate_changes(self):
        with self.assertRaisesRegex(ValueError, 'policy'):
            check.single_change(self.base, self.base | dict(policy='wrong'))
        other = self.base['hashes'] | {'graphics':'changed', check.PRIVATE:'changed'}
        with self.assertRaisesRegex(ValueError, 'private-graphics'):
            check.single_change(self.base, self.base | dict(hashes=other))
        with self.assertRaisesRegex(ValueError, 'launcher changes'):
            private = replace(self.base['vols'][-1], sha='0'*64)
            check.single_change(self.base, self.base | dict(vols=self.base['vols'][:-1]+(private,),
                hashes=self.base['hashes'] | {check.PRIVATE:private.sha}))

    def test_installation_disagreement(self):
        with self.assertRaisesRegex(ValueError, 'installation'):
            check.installation(check.CONTROL, self.base, self.control['receipts'] | dict(policy_sha256='bad'))

    def test_broken_receipts(self):
        with self.assertRaises(ValueError):
            check.phases(self.wire, self.events[1:], self.phases)
        with self.assertRaises(ValueError):
            check.phases(self.wire, self.events, self.phases | dict(wire_sha256='bad'))
        with self.assertRaises(ValueError):
            check.phases(self.wire[:-1], self.events, self.phases)
        with self.assertRaises(ValueError):
            check.observation(check.CONTROL/'capture', self.control['receipts'] | dict(valid_cpu_samples=0))
        with self.assertRaises(ValueError):
            decode_cpu(self.wire, self.movie, self.cpu[:-9]+b'badcheck\n')
        with self.assertRaises(ValueError):
            decode_cpu(self.wire, self.movie.replace(b'BRMOVIE/1 128 ', b'BRMOVIE/1 127 '), self.cpu)

    def test_short_phase_parser_only(self):
        # Parser exercise only. Reuse the first real cadence batch and its timings.
        # No synthetic installation, movie or CPU evidence is created.
        lines = self.wire.splitlines(keepends=True)
        prefix = b''.join(lines[:3])
        batch = lines[2].split()[3:]
        n = str(len(batch)).encode()
        self.assertLess(len(batch),128)
        trailer = b'BRBLIT/1 '+n+b' '+batch[-1]+b' '+b' '.join(lines[-1].split()[3:3+len(batch)])+b'\n'
        for end in (b'deadline', b'exited'):
            wire = prefix+b'BRCAD/1 END reason='+end+b' count='+n+b'\n'+trailer
            parts = wire.splitlines(keepends=True)
            decoder = check.Decoder()
            events = [decoder.take(line) for line in parts[:-1]]
            saved = check.decode_cpu_phases(parts) | dict(status='measured',wire_sha256=check.digest(wire))
            record, times = check.phases(wire, events, saved)
            self.assertEqual(times, list(map(int,batch)))
            self.assertEqual(record['cadence']['reason'], end.decode())
            for invalid in (wire.replace(end,b'full'), wire.replace(end,b'failed'), prefix+trailer):
                with self.assertRaises(ValueError):
                    check.phases(invalid, events, saved)

    def test_shorter_segment_and_unobserved_black(self):
        p = pair(self.rows, self.rows[1:15])
        self.assertEqual(p['paired_count'], 13)
        self.assertEqual(len(p['unmatched_control']), 114)
        self.assertIsNone(p['windows']['black_to_orange'])
        self.assertIsNone(p['windows']['loop_first_visit'])
        self.assertTrue(all(r['delta_from_black_ns'] is None for r in p['common_endpoints']))
        self.assertTrue(all(r['delta_from_orange_ns'] == 0 for r in p['common_endpoints']))
        self.assertEqual(pair(self.rows, self.rows[63:68])['paired_count'], 0)

    def test_missing_edge_is_never_reconstructed(self):
        rows = self.rows[:7]
        rows[2] = dict(rows[2], tag=0, movie=None, kind='unknown')
        p = pair(self.rows[:7], rows)
        self.assertEqual([r['candidate_index'] for r in p['pairs']], [1,4,5,6])
        self.assertEqual(p['common_endpoints'][-1]['delta_from_black_ns'], 0)
        self.assertNotIn(NAMES[1], [r['movie'] for r in p['common_endpoints']])
        with self.assertRaises(ValueError):
            pair(self.rows, self.rows[:2]+self.rows[3:])

    def test_black_with_a_later_first_observation(self):
        rows = self.rows[:4]
        rows[1] = dict(rows[1], tag=103, movie=None, kind='sampled-black')
        p = pair(self.rows, rows)
        self.assertIsNone(p['windows']['black_to_orange'])
        mark = p['common_endpoints'][0]
        self.assertEqual(mark['movie'], NAMES[1])
        self.assertIsNone(mark['delta_from_orange_ns'])
        self.assertEqual(mark['candidate']['from_black_ns'],
                         rows[2]['completion_ns']-rows[1]['completion_ns'])

    def test_lost_boundary_does_not_renumber_second_pass(self):
        for i in (62,102,103):
            rows = self.rows.copy()
            rows[i] = dict(rows[i], tag=0, movie=None, kind='unknown')
            p = pair(self.rows, rows)
            self.assertIsNone(p['windows']['loop_return'])
            self.assertTrue(all(r['candidate_index'] < i for r in p['pairs']))

    def test_repeated_holds_do_not_reuse_samples(self):
        rows = self.rows[:6]
        for i in (2,3):
            rows[i] = dict(rows[i], tag=1, movie=NAMES[0])
        both = pair(rows, rows)
        self.assertEqual([r['occurrence'] for r in both['pairs'] if r['group']=='held'], [1,2])
        one = pair(rows, rows[:3])
        self.assertEqual(one['windows']['held']['count'], 1)
        self.assertEqual(len(one['unmatched_control']),3)


if __name__ == '__main__':
    unittest.main(verbosity=2)
