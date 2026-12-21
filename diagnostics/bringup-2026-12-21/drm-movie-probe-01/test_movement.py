import unittest
from physical_movie import movement


def sample(names):
    return [dict(index=i, completion_ns=1000000 * (i + 1)**2, movie=n,
                 kind='match' if n else 'unknown') for i,n in enumerate(names)]


class MovieIntervals(unittest.TestCase):
    def test_different_predecessors(self):
        r = movement(sample(['part0/z','part1/a','part1/b','part1/c','part1/a','part1/b']))
        p = r['paired_loop']
        self.assertEqual(p['first']['count'], 1)
        self.assertEqual((p['first']['median_ms'],p['second']['median_ms']),(5,11))
        self.assertEqual((p['pairs'][0]['previous'],p['pairs'][0]['current']),('part1/a','part1/b'))

    def test_unknown_cannot_bridge(self):
        r = movement(sample(['part1/a',None,'part1/b','part1/a','part1/b']))
        self.assertIsNone(r['paired_loop'])
        self.assertEqual(r['windows']['other']['count'],2)

    def test_duplicates_and_third_visit(self):
        r = movement(sample(['part1/a','part1/a','part1/b']*3))
        self.assertEqual(r['windows']['held']['count'],3)
        self.assertEqual(len(r['paired_loop']['pairs']),2)
        self.assertEqual(r['paired_loop']['pairs'][0]['second_index'],5)

    def test_incomplete(self):
        rows = sample(['part1/a','part1/b','part1/c'])
        with self.assertRaises(ValueError):
            movement([rows[0],rows[-1]])
        rows[-1]['completion_ns'] = rows[1]['completion_ns']
        with self.assertRaises(ValueError):
            movement(rows)


if __name__ == '__main__':
    unittest.main()
