import unittest
from compare import spans, summarize

def row(n,i,t,elapsed=None):
    return dict(attempt=n,content_id=i,movie=f'part0/poweron_{i:02}.png' if i>=0 else None,
                timestamps_ns=dict(commit_end=t),durations_ns=dict(since_previous_commit=elapsed))

class Tests(unittest.TestCase):
    def test_initial(self):
        for rows in [[],[row(1,0,8)],[row(1,-1,5),row(3,0,35)]]:
            self.assertIsNone(summarize(rows)['initial_unidentified_to_orange_ns'])
        data=summarize([row(1,-1,3),row(2,0,9),row(3,1,22,13)])
        self.assertEqual(data['initial_unidentified_to_orange_ns'],6)
        self.assertEqual(data['unique_intro_intervals'],{'part0/poweron_01.png':13})

    def test_missing(self):
        for rows in [[row(2,0,3),row(4,1,8)],[row(2,0,4),row(3,2,9)],
                     [row(1,0,2),row(2,-1,4),row(3,1,9)]]:
            self.assertEqual(spans(rows),{})

    def test_invalid(self):
        for rows in [[row(2,0,8),row(3,1,7,-1)],[row(2,0,8),row(3,1,9,2)],
                     [row(2,0,8),row(3,0,9,1)]]:
            with self.assertRaises(ValueError):
                spans(rows)

if __name__=='__main__':
    unittest.main()
