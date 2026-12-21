"""Regression tests use the verified control and synthetic edge cases only."""
from copy import deepcopy
import unittest

import compare_cpu as cpu

INTRO, NEXT = cpu.NAMES[:2]
LOOP, FOLLOW = cpu.LOOP, cpu.NAMES[cpu.NAMES.index(cpu.LOOP) + 1]
LAST = cpu.NAMES[-1]


def intervals(names):
    rows = [dict(index=i, completion_ns=(i+1)**2 * 1000000,
                 kind='match' if n else 'unknown', movie=n) for i,n in enumerate(names)]
    return cpu.physical_movie.movement(rows)['intervals']


class CompareCPU(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.control = cpu.physical_movie.check(cpu.CONTROL.resolve(), 'movie-vector')

    def test_self_pair_algorithm_only(self):
        rows = self.control['intervals']
        result = cpu.pair(rows, rows)
        self.assertEqual(result['paired_count'], 127)
        self.assertEqual(result['unmatched_control'], [])
        self.assertEqual(result['unmatched_candidate'], [])
        self.assertIsNone(result['windows']['held'])
        for group, count in [('black_to_orange',1), ('introduction',60),
                             ('loop_first_visit',41), ('loop_return',25)]:
            w = result['windows'][group]
            self.assertEqual(w['count'], count)
            self.assertEqual(w['equal'], count)
            self.assertEqual(w['median_paired_delta_ms'], 0)
            if group != 'black_to_orange':
                self.assertEqual(w['control'], self.control['windows'][group])
        self.assertEqual([r['pass_number'] for r in result['pairs']], [1]*102 + [2]*25)

    def test_real_control_not_accepted_as_candidate(self):
        with self.assertRaises(ValueError):
            cpu.compare(cpu.CONTROL)

    def test_unknown_or_changed_predecessor(self):
        a = intervals([INTRO, NEXT, LOOP, FOLLOW])
        for b in ([INTRO, None, LOOP, FOLLOW], [INTRO, LOOP, FOLLOW]):
            result = cpu.pair(a, intervals(b))
            self.assertEqual(result['paired_count'], 1)
            self.assertEqual(len(result['unmatched_control']), 2)
            self.assertEqual(len(result['unmatched_candidate']), len(b) - 2)
            self.assertIsNone(result['windows']['introduction'])
            self.assertEqual(result['pairs'][0]['previous'], LOOP)

    def test_holds_ordinal_and_pass(self):
        a = intervals([NEXT, LOOP, LOOP, LOOP, LAST, LOOP, LOOP])
        b = intervals([NEXT, LOOP, LOOP, LAST, LOOP, LOOP, LOOP])
        result = cpu.pair(a,b)
        holds = [p for p in result['pairs'] if p['kind'] == 'held']
        self.assertEqual([(p['control_index'], p['candidate_index']) for p in holds], [(2,2),(6,5)])
        self.assertEqual(result['unmatched_control'][0]['index'], 3)
        self.assertEqual(result['unmatched_candidate'][0]['index'], 6)
        self.assertEqual(result['windows']['held']['faster'], 1)
        self.assertLess(result['windows']['held']['median_paired_delta_ms'], 0)

    def test_later_return_cannot_fill_gap(self):
        a = intervals([NEXT,LOOP,FOLLOW,LAST, LOOP,FOLLOW,LAST, LOOP,FOLLOW])
        b = intervals([NEXT,LOOP,FOLLOW,LAST, LOOP,LAST, LOOP,FOLLOW])
        rows = [p for p in cpu.pair(a,b)['pairs'] if p['current'] == FOLLOW]
        self.assertEqual([r['pass_number'] for r in rows], [1,3])

    def test_missing_anchor_and_broken_chain(self):
        missing = intervals([FOLLOW,LAST])
        self.assertEqual(cpu.pair(missing, missing)['paired_count'], 0)
        a = intervals([INTRO,NEXT,LOOP])
        for key, value in [('index',9), ('previous',INTRO), ('ns',0), ('kind','held')]:
            changed = deepcopy(a)
            changed[-1][key] = value
            with self.assertRaises(ValueError):
                cpu.pair(a,changed)


if __name__ == '__main__':
    unittest.main(verbosity=2)
