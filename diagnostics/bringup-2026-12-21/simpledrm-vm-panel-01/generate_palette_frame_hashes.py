#!/usr/bin/env python3
"""Fingerprint the centered RGB content of each frame in the pinned Motorola ZIP."""

import argparse
from hashlib import sha256
from pathlib import Path

from verify_animation import MOVIE_SIZE, ZIP_SHA256, PngReader, movie_archive, panel_frame, ppm


def fingerprints():
    reader = PngReader()
    with movie_archive() as archive:
        names = sorted(name for name in archive.namelist() if name.endswith('.png'))
        if len(names) != 102 or archive.read('desc.txt').splitlines() != [b'720 1612 30', b'p 1 0 part0', b'p 0 0 part1']:
            raise ValueError('Unexpected animation frame manifest')
        return {name: sha256(panel_frame(reader.read(archive.read(name)), MOVIE_SIZE)).digest() for name in names}


def centered_capture_hash(path):
    (width, height), pixels, _ = ppm(path)
    movie_width, movie_height = MOVIE_SIZE
    if (width, height) not in (MOVIE_SIZE, (1080, 2400)):
        raise ValueError('Unknown scanout geometry')
    left = (width - movie_width) // 2 * 3
    top = (height - movie_height) // 2
    full_stride, content_stride = width * 3, movie_width * 3
    first, last = top * full_stride, (top + movie_height) * full_stride
    if any(pixels[:first]) or any(pixels[last:]):
        raise ValueError('Unexpected pixels above or below the centered frame')
    digest = sha256()
    for offset in range(first, last, full_stride):
        if any(pixels[offset:offset + left]) or any(pixels[offset + left + content_stride:offset + full_stride]):
            raise ValueError('Unexpected pixels outside the centered frame')
        digest.update(pixels[offset + left:offset + left + content_stride])
    return digest.digest()


def header(frames):
    lines = ['// Fingerprints of the Motorola bootanimation RGB frame contents.',
             f'// bootanimation.zip sha256: {ZIP_SHA256}', '#pragma once', '', '#include <array>', '#include <cstdint>',
             '', 'namespace bloodrose::palette {', 'using FrameDigest = std::array<uint8_t, 32>;',
             f'inline constexpr std::array<FrameDigest, {len(frames)}> kBootAnimationRgbDigests = {{{{']
    for name, value in frames.items():
        lines.append('    {' + ', '.join(f'0x{byte:02x}' for byte in value) + f'}},  // {name}')
    lines.extend(['}};', '}  // namespace bloodrose::palette', ''])
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--verify-capture', nargs=2, action='append', default=[], metavar=('PPM', 'ZIP_MEMBER'))
    args = parser.parse_args()
    frames = fingerprints()
    for capture, name in args.verify_capture:
        if name not in frames or centered_capture_hash(Path(capture)) != frames[name]:
            raise ValueError(f'{capture} does not match {name} and its black borders')
    with args.output.open('x', encoding='ascii', newline='\n') as out:
        out.write(header(frames))
    print(f'Wrote {len(frames)} frame hashes and checked {len(args.verify_capture)} measured captures')


if __name__ == '__main__':
    main()
