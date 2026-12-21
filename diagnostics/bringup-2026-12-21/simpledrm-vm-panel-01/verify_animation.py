#!/usr/bin/env python3
"""Compare captures from the simpledrm VM against the sealed original Motorola animation."""

import argparse
import hashlib
import json
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'motorola-bootanimation-media-01'))
from verify_scanout import MOVIE_SIZE, ZIP_SHA256, PngReader, movie_archive, ppm, runtime_evidence, sample_indices, stock_references


DISPLAY_SIZE = (1080, 2400)


def bloodrose_palette(rgb):
    result = bytearray(rgb)
    result[0::3] = rgb[2::3]
    result[2::3] = rgb[0::3]
    return bytes(result)


def panel_frame(rgba, size=DISPLAY_SIZE):
    width, height = size
    movie_width, movie_height = MOVIE_SIZE
    left = (width - movie_width) // 2
    top = (height - movie_height) // 2
    panel = bytearray(width * height * 3)
    for row in range(movie_height):
        begin = row * movie_width * 4
        pixels = rgba[begin:begin + movie_width * 4]
        rgb = bytearray(movie_width * 3)
        alpha = pixels[3::4]
        if alpha.count(255) == movie_width:
            for channel in range(3):
                rgb[channel::3] = pixels[channel::4]
        else:
            for channel in range(3):
                rgb[channel::3] = bytes((value * opacity + 127) // 255
                                         for value, opacity in zip(pixels[channel::4], alpha, strict=True))
        destination = ((top + row) * width + left) * 3
        panel[destination:destination + len(rgb)] = rgb
    return bytes(panel)


def verify(screenshots, console, bloodrose_color=False):
    display_size, _, _ = ppm(screenshots[0])
    if display_size not in (DISPLAY_SIZE, MOVIE_SIZE):
        raise ValueError('Expected captures at Oppo panel or native Motorola movie geometry')
    indices = tuple(sample_indices(display_size))
    references = tuple((name, sha, bloodrose_palette(samples) if bloodrose_color else samples)
                       for name, sha, samples in stock_references(indices))
    reader = PngReader()
    captures = []
    compared = {}
    with movie_archive() as movie:
        for path in screenshots:
            size, pixels, digest = ppm(path)
            if size != display_size:
                raise ValueError(f'Capture geometry changed: {path}')
            rgb_sha = hashlib.sha256(pixels).hexdigest()
            if rgb_sha not in compared:
                samples = bytes(pixels[offset + channel] for offset, _ in indices for channel in range(3))
                scores = sorted((sum(abs(a - b) for a, b in zip(samples, expected, strict=True)), name, sha)
                                for name, sha, expected in references)
                errors = scores[0][0]
                best = None
                for score, name, frame_sha in scores:
                    if score != errors:
                        break
                    expected = panel_frame(reader.read(movie.read(name)), display_size)
                    if bloodrose_color:
                        expected = bloodrose_palette(expected)
                    if pixels == expected:
                        best = (0, name, frame_sha)
                        break
                    if best is None:
                        different = sum(pixels[offset:offset + 3] != expected[offset:offset + 3]
                                        for offset in range(0, len(pixels), 3))
                        best = (different, name, frame_sha)
                different, name, frame_sha = best
                compared[rgb_sha] = {'closest_movie_frame': name, 'member_sha256': frame_sha,
                                     'sampled_rgb_error_total': errors, 'different_pixels': different}
            captures.append({'capture': path.name, 'capture_sha256': digest, 'rgb_sha256': rgb_sha} | compared[rgb_sha])
    distinct = {row['rgb_sha256'] for row in captures if row['different_pixels'] == 0}
    evidence = runtime_evidence(console, console)
    route = 'br_simpledrm_update:' in console.read_text(errors='replace')
    return {'passed': len(distinct) >= 2 and evidence['passed'] and route, 'zip_sha256': ZIP_SHA256,
            'width': display_size[0], 'height': display_size[1], 'capture_order': 'RGB', 'captures': captures,
            'bootanimation_palette': 'BloodRose dark orange-red' if bloodrose_color else 'Motorola original',
            'exact_distinct_movie_frames': len(distinct), 'android_runtime': evidence, 'simpledrm_update_traced': route}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('vm_output', type=Path)
    parser.add_argument('--bloodrose-color', action='store_true', help='Expect the confirmed dark orange-red bootanimation palette')
    args = parser.parse_args()
    screenshots = sorted(args.vm_output.glob('bootanimation-*.ppm'))
    if not screenshots:
        parser.error('The VM output does not contain any bootanimation captures')
    result = verify(screenshots, args.vm_output / 'guest-console.log', args.bloodrose_color)
    print(json.dumps(result, indent=2))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
