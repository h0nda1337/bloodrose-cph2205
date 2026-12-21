"""Local only. Generate numeric fingerprints from the sealed movie and check QEMU captures."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
VM = ROOT / 'recovery-volume-bundle-01/handoff/ram14/candidate-26-cost-observation'
sys.path[:0] = [str(ROOT / name) for name in ('bootanimation-early-media-01', 'simpledrm-vm-panel-01')]
from frame_times import table
from verify_panel_cover import (MOVIE_SIZE, DISPLAY_SIZE, ZIP_SHA256, PngReader, movie_archive,
                                panel_frame, bloodrose_palette, cover_frame, ppm)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def offsets():
    for y in range(75, 2400, 150):
        for x in range(45, 1080, 90):
            yield y * 1080 + x


def samples(rgb):
    require(len(rgb) == 1080 * 2400 * 3, 'Wrong RGB geometry')
    return [int.from_bytes(rgb[3*i:3*i+3], 'big') for i in offsets()]


def fingerprint(pixels):
    h = 14695981039346656037
    for p in pixels:
        h = ((h ^ p) * 1099511628211) & ((1 << 64) - 1)
    return f'{h:016x}'


def references():
    reader = PngReader()
    names = table()
    with movie_archive() as movie:
        require(sorted(n for n in movie.namelist() if n.endswith('.png')) == names, 'Movie changed')
        for name in names:
            src = panel_frame(reader.read(movie.read(name)), MOVIE_SIZE)
            rgb = cover_frame(bloodrose_palette(src))
            yield name, samples(rgb), sha256(rgb).hexdigest()


def check_vm(rows):
    run = json.loads((VM / 'run.json').read_bytes())
    require(run['passed'], 'Guest run incomplete')
    captures = run['rgb_verification']['captures']
    checked = []
    for row in captures:
        size, rgb, digest = ppm(VM / row['capture'])
        require(size == DISPLAY_SIZE and digest == row['capture_sha256'], 'Capture changed')
        tag = rows.get(fingerprint(samples(rgb)), 0)
        whole = sha256(rgb).hexdigest()
        if row['exact_panel_match']:
            require(1 <= tag <= 102 and table()[tag-1] == row['closest_movie_frame']
                    and whole == row['rgb_sha256'], 'Capture disagrees with oracle')
        elif not any(rgb):
            require(tag == 103, 'Black capture misclassified')
        else:
            require(tag == 0, 'Unexpected partial match')
        checked.append(dict(capture=row['capture'], rgb_sha256=whole, tag=tag))
    require([c['tag'] for c in checked] == [103, 1, 0, *range(2, 11)],
            'Expected black, frame 00, an unmatched capture, then 01 through 09')
    return checked


def generate():
    rows = {}
    names = []
    for tag, (name, pixels, whole) in enumerate(references(), 1):
        sig = fingerprint(pixels)
        require(sig not in rows and any(pixels), f'Ambiguous signature for {name} and {rows.get(sig)}')
        rows[sig] = tag
        names.append(dict(tag=tag, movie=name, signature=sig, full_rgb_sha256=whole))
    black = fingerprint([0] * len(list(offsets())))
    require(len(rows) == 102 and black not in rows, 'Incomplete or ambiguous table')
    rows[black] = 103
    return dict(scope='Offline sampled ID only. An unsampled change may go undetected. Never use for access decisions or pixel verification.',
                zip_sha256=ZIP_SHA256, samples_per_frame=len(list(offsets())), frames=names,
                black_signature=black, captures=check_vm(rows))


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = generate()
    with args.output.open('x', encoding='utf-8') as f:
        json.dump(result, f, indent=2)
        f.write('\n')
    print(len(result['frames']), 'unique reference IDs, VM tags', [r['tag'] for r in result['captures']])
