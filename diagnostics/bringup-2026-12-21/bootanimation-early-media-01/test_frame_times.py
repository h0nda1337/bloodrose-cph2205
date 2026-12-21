"""Synthetic log tests only. No device interaction."""
import unittest
from frame_times import analyze, table


def sample(n=1, index=0, t=20):
    stamps=','.join(str(x) for x in range(t,t+11))
    return f'RanchuHwc: BRHWCOST/1 n={n} id={index} c=5 f=1 ns={stamps}'


class FrameTimes(unittest.TestCase):
    def test_order(self):
        self.assertEqual(table()[61:64],
                         ['part1/poweron_100.png','part1/poweron_101.png','part1/poweron_61.png'])
    def test_repeated_rows(self):
        d=analyze([sample(),sample(),sample(2,t=50)])
        self.assertEqual(d['repeated_log_lines'],1)
        self.assertTrue(d['rows'][1]['seen_earlier_in_log'])
        self.assertEqual(d['rows'][1]['durations_ns']['before_flush'],20)
        self.assertEqual(d['rows'][1]['durations_ns']['since_previous_commit'],30)
    def test_missing_and_overlapping(self):
        d=analyze([sample(4,t=22),sample(3,t=20),sample()])
        self.assertEqual(d['missing_attempts'],[2])
        self.assertTrue(all(r['durations_ns']['before_flush'] is None for r in d['rows']))
    def test_unrecognized(self):
        row=analyze(['BRHWCOST/1 n=1 id=-1 c=3 f=0 ns=1,2,3,4,5,6,0,0,9,10,11'])['rows'][0]
        self.assertIsNone(row['movie'])
        self.assertIsNone(row['durations_ns']['wait'])
        self.assertIsNone(row['durations_ns']['scale'])
    def test_rejections(self):
        for rows in ([],[sample(129)],[sample(index=102)],[sample(),sample(index=2)],
                     [sample()[:-1]],[sample().replace('24,25','25,24')]):
            with self.assertRaises(ValueError):
                analyze(rows)


if __name__=='__main__':
    unittest.main()
