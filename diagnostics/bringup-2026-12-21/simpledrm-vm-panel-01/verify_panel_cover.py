"""Independent reference for the BloodRose panel-filling Motorola animation."""

import ctypes as C
from fractions import Fraction
from functools import cache
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from verify_animation import DISPLAY_SIZE, MOVIE_SIZE, PngReader, ZIP_SHA256, bloodrose_palette, movie_archive, panel_frame, ppm
from verify_scanout import runtime_evidence


def axis(source, viewport):
    # Center the scaled full frame behind the viewport. Measure sampling
    # positions at pixel centers with exact rational arithmetic.
    scaled = Fraction(source * 3, 2)
    crop = (scaled - viewport) / 2
    positions = [min(source - 1, max(0, (i + crop + Fraction(1, 2)) * source / scaled - Fraction(1, 2)))
                 for i in range(viewport)]
    first = [int(value) for value in positions]
    weights = [(value - lower) * 6 for value, lower in zip(positions, first, strict=True)]
    if any(weight.denominator != 1 for weight in weights):
        raise ValueError('Reference coordinates are not representable as sixths')
    return (C.c_uint16 * viewport)(*first), (C.c_uint8 * viewport)(*map(int, weights))


@cache
def sampler():
    with TemporaryDirectory(prefix='bloodrose-cover-reference-') as tmp:
        library = Path(tmp) / 'reference.so'
        subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2', '-shared', '-fPIC',
                        str(Path(__file__).with_name('panel_cover_reference.c')), '-o', str(library)], check=True)
        function = C.CDLL(str(library)).panel_cover_rgb
    function.argtypes = [C.c_void_p, C.c_void_p, C.POINTER(C.c_uint16), C.POINTER(C.c_uint8),
                         C.POINTER(C.c_uint16), C.POINTER(C.c_uint8)]
    function.restype = C.c_int
    return function, *axis(MOVIE_SIZE[0], DISPLAY_SIZE[0]), *axis(MOVIE_SIZE[1], DISPLAY_SIZE[1])


def cover_frame(source_rgb):
    if len(source_rgb) != MOVIE_SIZE[0] * MOVIE_SIZE[1] * 3:
        raise ValueError('Expected RGB at native movie size')
    scale, *coordinates = sampler()
    output = C.create_string_buffer(DISPLAY_SIZE[0] * DISPLAY_SIZE[1] * 3)
    if not scale(source_rgb, output, *coordinates):
        raise MemoryError('Could not allocate reference interpolator storage')
    return output.raw


@cache
def cover_references():
    reader = PngReader()
    references = {}
    with movie_archive() as movie:
        names = sorted(name for name in movie.namelist() if name.endswith('.png'))
        if len(names) != 102 or movie.read('desc.txt').splitlines() != [b'720 1612 30', b'p 1 0 part0', b'p 0 0 part1']:
            raise ValueError('Unexpected pinned Motorola animation manifest')
        for name in names:
            png = movie.read(name)
            rgb = panel_frame(reader.read(png), MOVIE_SIZE)
            digest = sha256(cover_frame(bloodrose_palette(rgb))).hexdigest()
            references.setdefault(digest, []).append((name, sha256(png).hexdigest()))
    return references


def lit_edges(rgb):
    width, height = DISPLAY_SIZE
    stride = width * 3
    column = lambda x: any(any(rgb[x * 3 + c::stride]) for c in range(3))
    return {'left': column(0), 'right': column(width - 1),
            'top': any(rgb[:stride]), 'bottom': any(rgb[(height - 1) * stride:])}


def verify_cover(screenshots, console):
    references = cover_references()
    captures, exact, sequence = [], set(), []
    for path in screenshots:
        size, pixels, file_sha = ppm(path)
        if size != DISPLAY_SIZE:
            raise ValueError(f'Expected native Oppo scanout geometry: {path}')
        rgb_sha = sha256(pixels).hexdigest()
        matches = references.get(rgb_sha, [])
        row = {'capture': path.name, 'capture_sha256': file_sha, 'rgb_sha256': rgb_sha,
               'exact_panel_match': bool(matches), 'outer_edges_with_nonblack_pixels': lit_edges(pixels)}
        if matches:
            name, member_sha = matches[0]
            row.update(closest_movie_frame=name, member_sha256=member_sha, different_pixels=0)
            exact.add(rgb_sha)
            sequence.append(name)
        captures.append(row)
    # A later part0 frame or a transition to part1 proves forward motion.
    # In the repeating part1, two distinct frames may straddle a loop.
    advanced = any(a != b and (a < b or a.startswith('part1/') and b.startswith('part1/'))
                   for a, b in zip(sequence, sequence[1:]))
    evidence = runtime_evidence(console, console)
    route = 'br_simpledrm_update:' in console.read_text(errors='replace')
    return {'passed': len(exact) >= 2 and advanced and route and evidence['passed'],
            'width': DISPLAY_SIZE[0], 'height': DISPLAY_SIZE[1], 'capture_order': 'RGB',
            'zip_sha256': ZIP_SHA256, 'bootanimation_palette': 'BloodRose dark orange-red',
            'panel_fit': {'source_size': list(MOVIE_SIZE), 'uniform_scale': '3/2', 'scaled_size': [1080, 2418],
                          'crop_top': 9, 'crop_bottom': 9, 'compared_pixels_per_frame': 1080 * 2400,
                          'interpolation': 'bilinear at pixel centers, rounded once per channel'},
            'exact_distinct_movie_frames': len(exact), 'source_frame_order': sequence,
            'forward_motion_observed': advanced, 'captures': captures, 'android_runtime': evidence,
            'simpledrm_update_traced': route}
