#!/usr/bin/env python3
"""Check local QMP PPM scanouts against the sealed Motorola movie and optional guest evidence."""

import argparse
import ctypes as C
import hashlib
import io
import itertools
import json
from pathlib import Path
import re
import zipfile


HERE = Path(__file__).resolve().parent
IMAGE = HERE / 'motorola-bootanimation-media.erofs.img'
IMAGE_SIZE = 101_416_960
ZIP_SHA256 = 'c2a20030b785594d00f418c8f997029b4989c622a6372bae367209644c63d085'
PRODUCT_PATH = '/product/media/bootanimation.zip'
MOVIE_SIZE = (720, 1612)
SAMPLE_WIDTH = 75
SAMPLE_HEIGHT = 113
PPM_HEADER = re.compile(rb'\AP6\s+(\d{1,4})\s+(\d{1,4})\s+255\r?\n')
EXEC = re.compile(r'sched_process_exec: filename=/system/bin/(surfaceflinger|bootanimation) '
                  r'pid=(\d+) old_pid=\2\b')
BOOTANIM = re.compile(r'^\d\d-\d\d\s+[\d:.]+\s+(\d+)\s+\d+\s+\w\s+BootAnimation\s*:\s*(.*)$')
KERNEL_SUFFIX = re.compile(r'\[\s*\d+\.\d+\]\[')


class PngImage(C.Structure):
    _fields_ = [('opaque', C.c_void_p), ('version', C.c_uint32), ('width', C.c_uint32),
                ('height', C.c_uint32), ('format', C.c_uint32), ('flags', C.c_uint32),
                ('colormap_entries', C.c_uint32), ('warning_or_error', C.c_uint32),
                ('message', C.c_char * 64)]


class PngReader:
    def __init__(self):
        lib = C.CDLL('libpng16.so.16')
        self.begin = lib.png_image_begin_read_from_memory
        self.begin.argtypes = (C.POINTER(PngImage), C.c_void_p, C.c_size_t)
        self.begin.restype = C.c_int
        self.finish = lib.png_image_finish_read
        self.finish.argtypes = (C.POINTER(PngImage), C.c_void_p, C.c_void_p, C.c_int32, C.c_void_p)
        self.finish.restype = C.c_int
        self.free = lib.png_image_free
        self.free.argtypes = (C.POINTER(PngImage),)
        self.free.restype = None

    def read(self, contents):
        image = PngImage(version=1)
        try:
            if not self.begin(C.byref(image), contents, len(contents)):
                raise ValueError(image.message.decode(errors='replace'))
            if (image.width, image.height) != MOVIE_SIZE:
                raise ValueError('Unexpected stock frame geometry')
            image.format = 3  # PNG_FORMAT_RGBA
            data = C.create_string_buffer(image.width * image.height * 4)
            if not self.finish(C.byref(image), None, data, 0, None):
                raise ValueError(image.message.decode(errors='replace'))
            return data.raw
        finally:
            self.free(C.byref(image))


def movie_archive():
    # The sealed image stores the first extent contiguously and the 787-byte tail inline.
    with IMAGE.open('rb') as image:
        if IMAGE.stat().st_size != IMAGE_SIZE:
            raise ValueError('Unexpected media image size')
        image.seek(4096)
        contents = image.read(101_412_864)
        image.seek(1392)
        contents += image.read(787)
    if hashlib.sha256(contents).hexdigest() != ZIP_SHA256:
        raise ValueError('Media image does not contain the sealed ZIP')
    return zipfile.ZipFile(io.BytesIO(contents))


def ppm(path):
    data = path.read_bytes()
    header = PPM_HEADER.match(data)
    if not header:
        raise ValueError(f'Expected a QMP P6 screendump: {path}')
    width, height = map(int, header.groups())
    pixels = data[header.end():]
    if not (64 <= width <= 4096 and 64 <= height <= 4096 and len(pixels) == width * height * 3):
        raise ValueError(f'Malformed QMP PPM geometry: {path}')
    return (width, height), pixels, hashlib.sha256(data).hexdigest()


def sample_indices(size):
    # BootAnimation uses the native movie dimensions on a stable logical surface, centered
    # at integer coordinates. A smaller scanout only sees the window through that surface.
    width, height = size
    movie_width, movie_height = MOVIE_SIZE
    left, top = int((width - movie_width) / 2), int((height - movie_height) / 2)
    for gy, gx in itertools.product(range(SAMPLE_HEIGHT), range(SAMPLE_WIDTH)):
        x = width * (2 * gx + 1) // (2 * SAMPLE_WIDTH)
        y = height * (2 * gy + 1) // (2 * SAMPLE_HEIGHT)
        movie_x, movie_y = x - left, y - top
        frame_index = None
        if 0 <= movie_x < movie_width and 0 <= movie_y < movie_height:
            frame_index = (movie_y * movie_width + movie_x) * 4
        yield (y * width + x) * 3, frame_index


def frame_signature(pixels, indices):
    result = bytearray()
    for _, index in indices:
        if index is None:
            result.extend((0, 0, 0))
            continue
        red, green, blue, alpha = pixels[index:index + 4]
        result.extend((channel * alpha + 127) // 255 for channel in (red, green, blue))
    return bytes(result)


def compare(first, second):
    differences = [abs(left - right) for left, right in zip(first, second, strict=True)]
    return {
        'rgb_mae': round(sum(differences) / len(differences), 4),
        'channel_errors_gt_12': round(sum(delta > 12 for delta in differences) / len(differences), 6),
    }


def stock_references(indices):
    reader = PngReader()
    with movie_archive() as archive:
        frames = sorted(name for name in archive.namelist() if name.endswith('.png'))
        if archive.read('desc.txt').splitlines() != [b'720 1612 30', b'p 1 0 part0', b'p 0 0 part1']:
            raise ValueError('Unexpected bootanimation descriptor')
        if len(frames) != 102:
            raise ValueError('Unexpected bootanimation frame count')
        for name in frames:
            data = archive.read(name)
            yield name, hashlib.sha256(data).hexdigest(), frame_signature(reader.read(data), indices)


def runtime_evidence(trace, logcat):
    started = {'surfaceflinger': set(), 'bootanimation': set()}
    for process, pid in EXEC.findall(trace.read_text(errors='replace')):
        started[process].add(pid)
    loaded, timing = set(), set()
    for line in logcat.read_text(errors='replace').splitlines():
        match = BOOTANIM.fullmatch(KERNEL_SUFFIX.split(line, 1)[0].rstrip())
        if match:
            pid, message = match.groups()
            if message == f'{PRODUCT_PATH} is loaded successfully':
                loaded.add(pid)
            if re.fullmatch(r'Boot(?:Logo)?AnimationShownTiming start time:\s*\d+\s*ms', message):
                timing.add(pid)
    matching_pids = started['bootanimation'] & loaded & timing
    return {'surfaceflinger_exec_pids': sorted(started['surfaceflinger']),
            'bootanimation_exec_movie_and_timing_pids': sorted(matching_pids),
            'passed': bool(started['surfaceflinger'] and matching_pids)}


def verify(screenshots, trace, logcat, channel_order='rgb'):
    captures = [ppm(path) for path in screenshots]
    picture_sizes = {size for size, _, _ in captures}
    if len(picture_sizes) != 1:
        raise ValueError('Use scanouts from one stable logical display mode')
    size = picture_sizes.pop()
    indices = tuple(sample_indices(size))
    references = list(stock_references(indices))
    results, hits = [], []
    channels = (2, 1, 0) if channel_order == 'bgr' else (0, 1, 2)
    for path, (_, pixels, digest) in zip(screenshots, captures, strict=True):
        signature = bytes(pixels[index + channel] for index, _ in indices for channel in channels)
        scores = [(compare(signature, expected), name, image_hash) for name, image_hash, expected in references]
        best, name, image_hash = min(scores, key=lambda item: (item[0]['rgb_mae'], item[0]['channel_errors_gt_12']))
        # Android allocates an RGB565 window, so the comparison allows RGB quantization.
        matches = best['rgb_mae'] <= 4 and best['channel_errors_gt_12'] <= 0.005
        results.append({'capture': str(path), 'sha256': digest, 'closest_member': name,
                        'member_sha256': image_hash, 'matches': matches, **best})
        if matches:
            hits.append((signature, name))
    distinct_frames = any(left_name != right_name and compare(left, right)['rgb_mae'] > 1
                          for (left, left_name), (right, right_name) in itertools.combinations(hits, 2))
    evidence = runtime_evidence(trace, logcat) if trace else None
    return {'scope': 'QMP scanout with native centered movie and stable unrotated display mode',
            'width': size[0], 'height': size[1], 'zip_sha256': ZIP_SHA256, 'captures': results,
            'capture_channel_order': channel_order,
            'two_distinct_stock_frame_matches': distinct_frames, 'guest_runtime': evidence,
            'android_bootanimation_verified': bool(distinct_frames and evidence and evidence['passed'])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('screenshots', nargs='+', type=Path)
    parser.add_argument('--trace', type=Path, help='guest ftrace with sched_process_exec')
    parser.add_argument('--logcat', type=Path, help='same guest capture, logcat -b all -v threadtime')
    parser.add_argument('--channel-order', choices=('rgb', 'bgr'), default='rgb',
                        help='Interpret the captured channels explicitly before comparison')
    args = parser.parse_args()
    if bool(args.trace) != bool(args.logcat):
        parser.error('Provide both --trace and --logcat, or neither for pixel comparison only')
    receipt = verify(args.screenshots, args.trace, args.logcat, args.channel_order)
    print(json.dumps(receipt, indent=2))
    key = 'android_bootanimation_verified' if args.trace else 'two_distinct_stock_frame_matches'
    return 0 if receipt[key] else 1


if __name__ == '__main__':
    raise SystemExit(main())
