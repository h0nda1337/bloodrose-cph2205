import unittest

from present_times import analyze, record, TAG
from test_frame_times import sample


def present(n=1,path=1,v=1,stamps=(1,2,1,3,10)):
    return TAG+f'n={n} p={path} w={v} l={v} ns='+','.join(map(str,stamps))


class Timing(unittest.TestCase):
    def test_complete(self):
        a=sample(t=20)
        b=sample(2,index=1,t=51)
        p=present(2,2,2,(40,1,3,2,48))
        seen=analyze([b,p,p,a,a,present()])
        self.assertEqual((seen['repeated_presentations'],seen['repeated_commits']),(1,1))
        self.assertEqual(seen['totals'],dict(prior_commit_to_entry_ns=10,entry_to_flush_ns=11,
            flush_to_commit_ns=10,total_ns=31))
        self.assertEqual(seen['rows'][1]['subdivision_ns']['other_before_submission'],2)

    def test_empty(self):
        for path in (2,3):
            data=record(present(1,path,0,(1,7,0,0,15))[len(TAG):])
            self.assertIsNone(data['stages_ns']['source_wait'])
            self.assertIsNone(data['stages_ns']['source_lock'])
        for path in (0,4):
            data=record(present(1,path,0,(0,)*5)[len(TAG):])
            self.assertIsNone(data['entry_ns'])
            self.assertIsNone(data['stages_ns'])

    def test_no_interpolation(self):
        p=present(3,1,1,(40,2,1,4,50))
        data=analyze([sample(),sample(3,t=56),present(2),p])
        self.assertEqual(data['unmatched_presentations'],[2])
        self.assertEqual(data['unmatched_commits'],[1])
        self.assertIsNone(data['totals'])
        self.assertIsNone(data['rows'][1]['subdivision_ns']['prior_commit_to_entry'])

    def test_overlap_and_absent(self):
        data=analyze([sample(),sample(2,t=40),present(2,1,1,(25,1,1,1,35))])
        self.assertIsNone(data['totals'])
        self.assertIsNone(analyze([sample()])['rows'][0]['subdivision_ns'])

    def test_incomplete_recognition(self):
        data=analyze([sample(index=-1),sample(2,t=50),present(2,1,1,(33,1,1,1,45))])
        self.assertIsNone(data['totals'])
        self.assertEqual(data['rows'][1]['subdivision_ns']['prior_commit_to_entry'],3)

    def test_damaged(self):
        for row in (present(0),present(129),present(1,1,2),present(1,0,0),present(1,3,1),
                    present(1,2,65536),present().replace('l=1','l=2'),present()[:-2],
                    present(stamps=(0,1,1,1,5)),present(stamps=(20,1,1,1,5)),
                    present(stamps=(1,25,1,3,10)),present(stamps=(1,2,1,3,21)),
                    present(stamps=(1,2,1,3,2**64))):
            with self.assertRaises(ValueError,msg=row):
                analyze([sample(),row])
        with self.assertRaises(ValueError):
            analyze([sample(),present(),present(path=2)])


if __name__=='__main__':
    unittest.main()
