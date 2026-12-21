"""Replay the real control. All perturbations stay in memory and never form run receipts."""
import base64
from dataclasses import replace
import sys
import unittest
from zlib import crc32

sys.dont_write_bytecode = True
import check_pack as cp
from cpu_receive import HEADER, MAGIC, ROW, decode_cpu


class CheckPack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, cls.evidence, cls.rows, cls.samples = cp.control()
        cls.cap = cp.CONTROL/'capture'

    def align(self, rows, timings):
        return cp.align(self.rows, rows, self.samples, timings)

    def test_player_is_the_pinned_control(self):
        data = self.align(self.rows, self.samples)
        self.assertEqual(data['paired_count'], 127)
        self.assertEqual(self.evidence['arm'], 'movie-player')
        self.assertTrue(all(r['delta_ns'] == r['delta_opaque_ns'] == 0 for r in data['pairs']))
        windows = data['matched_windows']
        self.assertEqual([r['paired'] for r in windows.values()], [1,10,60,41,25,24,24,126,127])
        self.assertTrue(all(w['complete_contiguous'] and w['delta_elapsed_ms'] == 0 for w in windows.values()))
        self.assertEqual(windows['full']['control']['interval']['sum_ms'], 33877.97354)
        self.assertEqual(windows['black_to_00']['control']['interval']['sum_ms'], 3326.970923)
        self.assertEqual(windows['full']['control']['opaque']['median_ms'], 3.732615)
        self.assertEqual(windows['orange_only']['control']['over_500ms'], 13)
        worst = data['observed']['control']['worst_after_00']
        self.assertEqual((worst['start_from_black_ns'],worst['ns']), (29_562_894_002,1_757_441_230))
        initial = cp.initial_wait(cp.CONTROL, self.evidence, self.rows)
        self.assertEqual(initial['initial_black_to_00_ms'], 3326.970923)
        self.assertEqual(initial['enforcing_to_initial_00_ms'], 23223.507463)
        with self.assertRaisesRegex(ValueError, 'cadence record'):
            cp.initial_wait(cp.CONTROL, self.evidence | dict(phase_wire_sha256='bad'), self.rows)

    def test_registration_and_reuse_guards(self):
        with self.assertRaisesRegex(ValueError, 'separate movie-pack'):
            cp.compare(cp.CONTROL)
        try:
            cp.player.profile(cp.ARM)
        except KeyError:
            with self.assertRaisesRegex(ValueError, 'not registered'):
                cp.packed_inputs()
        else:
            cp.check_changes(self.base, cp.packed_inputs())

    def test_only_two_pins_and_expected_header(self):
        a = self.base
        vol = a['vols']
        def changed(*indices):
            v = tuple(replace(r, sha=str(i)*64) if i in indices else r for i,r in enumerate(vol))
            return a | dict(arm=cp.ARM, vols=v, hashes={r.name:r.sha for r in v},
                            sources=a['sources'] | {cp.HEADER:cp.pins_header(v).encode('ascii')})
        b = changed(3,4)
        cp.check_changes(a,b)
        for indices in [(), (3,), (4,), (0,3,4), (1,3,4), (2,3,4)]:
            with self.subTest(indices=indices),self.assertRaisesRegex(ValueError,'graphics'):
                cp.check_changes(a,changed(*indices))
        with self.assertRaisesRegex(ValueError, 'policy'):
            cp.check_changes(a,b | dict(policy='bad'))
        for key in [cp.player.LAYOUT, cp.HEADER, 'handoff/bootstrap.h', 'extra.h']:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError,'volume_pins'):
                cp.check_changes(a,b | dict(sources=b['sources'] | {key:b'changed'}))

    def test_adjust_one_duration(self):
        # Keep the kernel copy identical. Add 600 ms before completion of 00 -> 01.
        delay = 600_000_000
        rows = self.rows[:2] + [dict(r, completion_ns=r['completion_ns']+delay) for r in self.rows[2:]]
        times = self.samples[:]
        t = times[1]
        times[1] = dict(t, interval_ns=t['interval_ns']+delay, outside_opaque_ns=t['outside_opaque_ns']+delay)
        d = self.align(rows,times)
        w = d['matched_windows']
        self.assertEqual(w['black_to_00']['delta_elapsed_ms'], 0)
        self.assertEqual(w['00_to_10']['delta_elapsed_ms'], 600)
        self.assertEqual(w['full']['delta_elapsed_ms'], 600)
        self.assertEqual(d['pairs'][1]['delta_opaque_ns'], 0)

    def test_unknown_and_missing_start(self):
        rows = self.rows[:15]
        rows[3] = dict(rows[3], tag=0, kind='unknown', movie=None)
        d = self.align(rows,self.samples[:14])
        w = d['matched_windows']['00_to_10']
        self.assertEqual(w['paired'], 8)
        self.assertEqual(w['delta_paired_sum_ms'], 0)
        self.assertIsNone(w['delta_elapsed_ms'])
        self.assertEqual(len(d['unmatched_candidate']), 2)
        self.assertEqual(d['observed']['candidate']['all_intervals']['interval']['count'], 14)
        missing = self.align(self.rows[2:14],self.samples[2:13])
        self.assertIsNone(missing['matched_windows']['black_to_00']['candidate'])
        self.assertIsNone(missing['observed']['candidate']['worst_after_00'])
        self.assertIsNone(missing['matched_windows']['loop_again_including_wrap']['delta_paired_sum_ms'])

    def test_held_frame_is_not_continuous(self):
        rows = self.rows[:5] + [self.rows[4]] + self.rows[5:13]
        times = self.samples[:4] + [self.samples[3]] + self.samples[4:12]
        stamp = rows[0]['completion_ns']
        for i, t in enumerate(times,1):
            stamp += t['interval_ns']
            times[i-1] = dict(t, index=i)
            rows[i] = dict(rows[i], index=i, completion_ns=stamp)
        result = self.align(rows,times)
        w = result['matched_windows']['00_to_10']
        self.assertEqual(w['paired'], 10)
        self.assertEqual(w['delta_paired_sum_ms'], 0)
        self.assertIsNone(w['delta_elapsed_ms'])
        self.assertEqual(result['unmatched_candidate'][0]['kind'],'held')

    def test_reject_bad_copy_and_clock(self):
        bad = [dict(self.samples[0], outside_opaque_ns=0)] + self.samples[1:]
        with self.assertRaisesRegex(ValueError, 'phase timing'):
            self.align(self.rows, bad)
        with self.assertRaisesRegex(ValueError, 'measured copy'):
            self.align(self.rows, self.samples[1:])
        with self.assertRaisesRegex(ValueError, 'Duplicated'):
            self.align(self.rows, self.samples + self.samples[:1])
        with self.assertRaisesRegex(ValueError, 'unordered'):
            self.align(self.rows[:3] + self.rows[4:], self.samples)

    def test_partial_traces_need_an_explicit_end_and_matching_trailers(self):
        # Truncate the three streams together after the first real batch.
        lines = (self.cap/'phase-wire.bin').read_bytes().splitlines(keepends=True)
        batch = lines[2].split()[3:]
        n, last = len(batch), int(batch[-1])
        self.assertTrue(2 < n < 128)
        tags = (self.cap/'movie-wire.bin').read_bytes().split()[3:3+n]
        trailer = f'BRBLIT/1 {n} {last} '.encode() + b' '.join(lines[-1].split()[3:3+n])+b'\n'
        movie = f'BRMOVIE/1 {n} {last} '.encode() + b' '.join(tags)+b'\n'
        source = base64.b64decode((self.cap/'cpu-wire.bin').read_bytes().split()[3], validate=True)
        raw = HEADER.pack(MAGIC, n, last) + source[HEADER.size:HEADER.size+n*ROW.size]
        cpu = f'BRCPU/1 {n} {last} '.encode()+base64.b64encode(raw)+f' {crc32(raw):08x}\n'.encode()
        prefix = b''.join(lines[:3])
        for end in ('deadline','exited'):
            wire = prefix + f'BRCAD/1 END reason={end} count={n}\n'.encode()+trailer
            parts = wire.splitlines(keepends=True)
            decoder = cp.player.Decoder()
            events = [decoder.take(line) for line in parts[:-1]]
            saved = cp.player.decode_cpu_phases(parts) | dict(status='measured',wire_sha256=cp.digest(wire))
            record, times = cp.player.phases(wire,events,saved)
            rows = cp.player.decode_movie(wire,movie)['rows']
            parsed = decode_cpu(wire,movie,cpu)
            self.assertEqual(parsed['valid_samples'],len(times))
            self.assertEqual(cp.player.physical22.join(parsed,rows)['distinct_images'],n-1)
            r = self.align(rows, record['phases']['samples'])
            self.assertEqual(r['paired_count'], n-1)
            self.assertIsNone(r['matched_windows']['full']['delta_elapsed_ms'])
            for bad in (wire.replace(end.encode(),b'full'), wire.replace(end.encode(),b'failed'),
                        prefix+trailer, wire[:-1]):
                with self.assertRaises(ValueError):
                    cp.player.phases(bad, events, saved)
            with self.assertRaises(ValueError):
                decode_cpu(wire,movie,cpu[:-3]+b'xx\n')
            with self.assertRaises(ValueError):
                decode_cpu(wire,(self.cap/'movie-wire.bin').read_bytes(),cpu)


if __name__ == '__main__':
    unittest.main(verbosity=2)
