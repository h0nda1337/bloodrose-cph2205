"""Truncation and repeated output tests. Synthetic inputs plus the #26 control."""
import unittest
from pathlib import Path

from read_timing import analyze, parse_cost, read, BUDGET, MS


def line(cost, delay, ts='12-12 11:12:13.001', tid=142, budget=33):
    return (f'{ts}    129   {tid} D BootAnimation: '
            f'frameDuration={budget}ms,this frame costs time={cost}ms,delay={delay}ms')


class Timing(unittest.TestCase):
    def test_ns_conversion(self):
        for cost in range(0, 400):
            for fraction in (0, 1, 333332, 333333, 333334, 999999):
                raw = cost*MS + fraction
                delta = BUDGET - raw
                record = parse_cost(cost,int(delta / MS))
                self.assertLessEqual(record['min_cost_ns'],raw)
                self.assertGreaterEqual(record['max_cost_ns'],raw)

    def test_negative_and_zero(self):
        self.assertEqual(parse_cost(10,23)['frame_sleep_branch'],'requested')
        self.assertEqual(parse_cost(32,0)['frame_sleep_branch'],'requested')
        self.assertEqual(parse_cost(33,0)['frame_sleep_branch'],'unknown')
        self.assertEqual(parse_cost(34,0)['frame_sleep_branch'],'skipped')
        self.assertEqual(parse_cost(310,-277)['frame_sleep_branch'],'skipped')

    def test_deduplication(self):
        sample=line(72,-38)
        result=analyze([sample,sample,line(72,-38,ts='12-12 11:12:13.074')])
        self.assertEqual((result['duplicate_lines'], result['unique_timing_lines']), (1,2))

    def test_corruption(self):
        result=analyze([line(56,-22)[:-1], 'frameDuration=33ms',line(72,-38)])
        self.assertEqual(result['rejected_lines'], [1,2])
        self.assertEqual(result['unique_timing_lines'], 1)
        for rows in [[line(72,0)], [line(72,-38,budget=30)], [line(72,-39),line(73,-40)],
                     [line(72,-38),line(72,-38,tid=180)]]:
            with self.assertRaises(ValueError):
                analyze(rows)

    def test_prior_guest(self):
        base=Path(__file__).resolve().parents[1]/'recovery-volume-bundle-01/handoff/ram14'
        r=read(base/'candidate-26-cost-observation/guest-console.log')
        self.assertEqual(r['log_sha256'],'40ee1acb245f9f0119515c18133343e3db1c06771a58a243a7ed4245582ca6ec')
        self.assertEqual(r['startup_markers'],[dict(pid=129,logger='disable')])
        self.assertEqual(r['rows'],[])


if __name__=='__main__':
    unittest.main(verbosity=2)
