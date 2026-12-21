"""Check the host-side cover oracle against real centered captures and stock pixels."""

from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from verify_panel_cover import (DISPLAY_SIZE, MOVIE_SIZE, PngReader, bloodrose_palette, cover_frame,
                                cover_references, lit_edges, movie_archive, panel_frame, ppm, verify_cover)


def check_pixel(source, result, x, y):
    # Direct two-dimensional product of the exact rational weights, independent
    # of the integer phase tables and both native implementations.
    sx = min(719, max(0, Fraction(2 * x + 1, 3) - Fraction(1, 2)))
    sy = min(1611, max(0, Fraction(2 * (y + 9) + 1, 3) - Fraction(1, 2)))
    w, h = MOVIE_SIZE
    sx0, sy0 = int(sx), int(sy)
    dx, dy = sx - sx0, sy - sy0
    weights = [(sx0, sy0, (1 - dx) * (1 - dy)), (min(w - 1, sx0 + 1), sy0, dx * (1 - dy)),
               (sx0, min(h - 1, sy0 + 1), (1 - dx) * dy), (min(w - 1, sx0 + 1), min(h - 1, sy0 + 1), dx * dy)]
    expected = bytes(int(Fraction(1, 2) + sum(weight * source[(b * w + a) * 3 + c] for a, b, weight in weights))
                     for c in range(3))
    offset = (y * DISPLAY_SIZE[0] + x) * 3
    assert result[offset:offset + 3] == expected, (x, y)


def main():
    here = Path(__file__).resolve().parent
    old = here.parent / 'recovery-volume-bundle-01/handoff/ram14/candidate-09'
    console = old / 'guest-console.log'
    centered = [old / 'bootanimation-15.ppm', old / 'bootanimation-18.ppm']
    inventory = json.loads((old / 'run.json').read_text())['rgb_verification']['captures']
    old_sha = {row['capture']: row['capture_sha256'] for row in inventory if row['different_pixels'] == 0}
    assert all(old_sha[path.name] == ppm(path)[2] for path in centered)
    covered = cover_references()
    assert covered and not verify_cover(centered, console)['exact_distinct_movie_frames']
    header = b'P6\n1080 2400\n255\n'
    coords = [(x, y) for x in (0, 1, 2, 3, 179, 180, 539, 717, 1078, 1079)
              for y in (0, 1, 2, 393, 394, 1199, 1200, 2006, 2398, 2399)]
    paths = []
    with TemporaryDirectory(prefix='br-cover-controls-') as tmp, movie_archive() as movie:
        reader = PngReader()
        for i in range(2):
            name = f'part0/poweron_{i:02}.png'
            source = panel_frame(reader.read(movie.read(name)), MOVIE_SIZE)
            warm = bloodrose_palette(source)
            result = cover_frame(warm)
            for x, y in coords:
                check_pixel(warm, result, x, y)
            assert all(lit_edges(result).values())
            assert covered[sha256(result).hexdigest()][0][0] == name
            assert sha256(cover_frame(source)).hexdigest() not in covered
            altered = bytearray(result)
            altered[-1] ^= 1
            assert sha256(altered).hexdigest() not in covered
            path = Path(tmp) / f'{i}.ppm'
            path.write_bytes(header + result)
            paths.append(path)
        positive = verify_cover(paths, console)
        assert positive['exact_distinct_movie_frames'] == 2 and positive['forward_motion_observed']
        assert not verify_cover(paths[:1] * 2, console)['forward_motion_observed']
        assert not verify_cover(paths[::-1], console)['forward_motion_observed']
    print(json.dumps({'scope': 'host-only original ZIP and stored PPM controls', 'passed': True,
                      'unique_reference_hashes': len(covered), 'old_centered_captures_rejected': [p.name for p in centered],
                      'old_capture_sha256': [old_sha[p.name] for p in centered], 'analytical_rgb_points_checked': 2 * len(coords),
                      'wrong_palette_frames_rejected': 2, 'single_edge_byte_mutations_rejected': 2,
                      'synthetic_exact_cover_frames': positive['source_frame_order'], 'all_four_edges_have_artwork': True,
                      'duplicate_and_reversed_intro_rejected_as_forward_motion': True}, indent=2))


if __name__ == '__main__':
    main()
