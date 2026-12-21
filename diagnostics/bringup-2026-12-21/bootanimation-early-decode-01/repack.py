"""Local storage experiment. Rewrite PNG IDAT coding only, retaining the donor ZIP layout."""

import argparse
import collections
import ctypes as c
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_STORED
import zlib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MEDIA = ROOT / "motorola-bootanimation-media-01/motorola-bootanimation-media.erofs.img"
MEDIA_SHA = "41d54efca1159c80895943673591cf91918db378ddba47b2cdf51f246de8c2d5"
ARCHIVE_SHA = "c2a20030b785594d00f418c8f997029b4989c622a6372bae367209644c63d085"
DESC = b"720 1612 30\r\np 1 0 part0\r\np 0 0 part1\r\n"
WIDTH, HEIGHT = 720, 1612
ROW = WIDTH * 4
PNG = b"\x89PNG\r\n\x1a\n"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as f:
        return sha256_stream(f)


def sha256_stream(stream):
    result = sha256()
    for block in iter(lambda: stream.read(2**20), b""):
        result.update(block)
    return result.hexdigest()


def original():
    # This sealed EROFS fixture has one file. Its short tail is inline.
    raw = MEDIA.read_bytes()
    require(sha256(raw).hexdigest() == MEDIA_SHA, "Unexpected media EROFS")
    tail = 101413651 - (len(raw) - 4096)
    blob = raw[4096:] + raw[2179 - tail:2179]
    require(sha256(blob).hexdigest() == ARCHIVE_SHA, "Unexpected donor archive")
    return blob


class PngImage(c.Structure):
    """Public png_image ABI for the simplified reader shipped with libpng 1.6."""
    _fields_ = [("opaque", c.c_void_p)] + [
        (name, c.c_uint32) for name in
        ("version", "width", "height", "format", "flags", "colormap_entries", "warning_or_error")
    ] + [("message", c.c_char * 64)]


lib = c.CDLL("libpng16.so.16")
lib.png_get_libpng_ver.argtypes = [c.c_void_p]
lib.png_get_libpng_ver.restype = c.c_char_p
lib.png_image_begin_read_from_memory.argtypes = [c.POINTER(PngImage), c.c_char_p, c.c_size_t]
lib.png_image_finish_read.argtypes = [c.POINTER(PngImage), c.c_void_p, c.c_void_p, c.c_int32, c.c_void_p]
lib.png_image_free.argtypes = [c.POINTER(PngImage)]
lib.png_image_free.restype = None
LIBPNG = lib.png_get_libpng_ver(None).decode()
require(LIBPNG.startswith("1.6."), "Expected libpng 1.6")


def decode(data, output):
    image = PngImage(version=1)
    ptr = c.byref(image)
    try:
        if not lib.png_image_begin_read_from_memory(ptr, data, len(data)):
            raise ValueError(image.message)
        require((image.width, image.height, image.format) == (WIDTH, HEIGHT, 3), "Expected 8-bit RGBA")
        require(c.sizeof(output) == ROW * HEIGHT, "Unexpected RGBA destination length")
        if not lib.png_image_finish_read(ptr, None, output, 0, None):
            raise ValueError(image.message)
        require(not image.warning_or_error, image.message)
    finally:
        lib.png_image_free(ptr)


def split_png(data):
    require(data.startswith(PNG), "Incorrect PNG signature")
    pos = len(PNG)
    kinds, idats = [], []
    while pos < len(data):
        size, kind = struct.unpack_from(">I4s", data, pos)
        stop = pos + size + 12
        require(stop <= len(data) and zlib.crc32(data[pos + 4:stop - 4]) == struct.unpack_from(">I", data, stop - 4)[0],
                "Invalid PNG chunk or CRC")
        if kind == b"IDAT":
            if not idats:
                first = pos
                kinds.append(kind)
            else:
                require(last == pos, "Discontiguous IDAT chunks")
            last = stop
            idats.append(data[pos + 8:stop - 4])
        else:
            kinds.append(kind)
        pos = stop
    require(kinds == [b"IHDR", b"pHYs", b"IDAT", b"IEND"], "Changed donor PNG chunk layout")
    require(struct.unpack_from(">IIBBBBB", data, 16) == (WIDTH, HEIGHT, 8, 6, 0, 0, 0), "Changed IHDR")
    return data[:first], b"".join(idats), data[last:]


def no_filter(rgba):
    require(len(rgba) == ROW * HEIGHT, "Incorrect row buffer")
    return b"\0" + b"\0".join(rgba[i:i + ROW] for i in range(0, len(rgba), ROW))


def stored_zlib(raw):
    # Deterministic RFC 1950 stream of byte-aligned, uncompressed RFC 1951 blocks.
    blocks = [b"\x78\x01"]
    for start in range(0, len(raw), 65535):
        block = raw[start:start + 65535]
        n = len(block)
        blocks.extend((struct.pack("<BHH", int(start + n == len(raw)), n, n ^ 65535), block))
    blocks.append(struct.pack(">I", zlib.adler32(raw)))
    return b"".join(blocks)


def idat_chunks(payload):
    out = []
    for i in range(0, len(payload), 65536):
        block = b"IDAT" + payload[i:i + 65536]
        out.extend((struct.pack(">I", len(block) - 4), block, struct.pack(">I", zlib.crc32(block))))
    return b"".join(out)


def encode(source):
    before, packed, after = split_png(source)
    pixels = c.create_string_buffer(ROW * HEIGHT)
    decode(source, pixels)
    rgba = pixels.raw
    rows = no_filter(rgba)
    block = stored_zlib(rows)
    require(zlib.decompress(block) == rows, "Stored DEFLATE mismatch")
    payload = before + idat_chunks(block) + after
    prefix, compressed, suffix = split_png(payload)
    require((prefix, compressed, suffix) == (before, block, after), "Non-IDAT PNG modification")
    decode(payload, pixels)
    require(pixels.raw == rgba, "Decoded pixels differ")
    return payload, sha256(rgba).hexdigest(), collections.Counter(zlib.decompress(packed)[::ROW + 1])


def build(destination):
    require(destination.parent == HERE and not destination.exists(), "Choose a fresh local directory")
    donor = original()
    with TemporaryDirectory(dir=HERE) as directory, ZipFile(BytesIO(donor)) as archive:
        stage = Path(directory) / "output"
        stage.mkdir()
        movie = stage / "bootanimation.zip"
        entries = archive.infolist()
        require(archive.read("desc.txt") == DESC and len(entries) == len(set(archive.namelist())) == 105,
                "Changed archive descriptor or member count")
        central = bytearray(donor[archive.start_dir:])
        require(central[-22:-18] == b"PK\x05\x06", "Unexpected ZIP footer")
        frames, filters = {}, collections.Counter()
        pos = 0
        with movie.open("xb") as out:
            for idx, entry in enumerate(entries):
                require(not entry.flag_bits and entry.compress_type == ZIP_STORED, "Requires plain ZIP_STORED")
                n = entry.header_offset
                length = 30 + sum(struct.unpack_from("<HH", donor, n + 26))
                local = bytearray(donor[n:n + length])
                next_header = entries[idx + 1].header_offset if idx + 1 < len(entries) else archive.start_dir
                require(n + length + entry.file_size == next_header and local[:4] == b"PK\x03\x04" and
                        central[pos:pos + 4] == b"PK\x01\x02" and struct.unpack_from("<I", central, pos + 42)[0] == n,
                        "Changed ZIP record structure")
                body = archive.read(entry)
                if entry.filename.endswith(".png"):
                    body, fingerprint, histogram = encode(body)
                    filters.update(histogram)
                    frames[entry.filename] = {"rgba_sha256": fingerprint, "png_sha256": sha256(body).hexdigest()}
                    values = struct.pack("<III", zlib.crc32(body), len(body), len(body))
                    local[14:26] = central[pos + 16:pos + 28] = values
                struct.pack_into("<I", central, pos + 42, out.tell())
                pos += 46 + sum(struct.unpack_from("<HHH", central, pos + 28))
                out.write(local)
                out.write(body)
            require(pos == len(central) - 22 and len(frames) == 102, "Unexpected central directory length")
            struct.pack_into("<I", central, pos + 16, out.tell())
            out.write(central)
        with ZipFile(movie) as check:
            require(check.namelist() == archive.namelist() and check.comment == archive.comment, "ZIP metadata changed")
            for entry in check.infolist():
                data = check.read(entry)
                require(entry.compress_type == ZIP_STORED, "Entry compression changed")
                name = entry.filename
                if name in frames:
                    require(sha256(data).hexdigest() == frames[name]["png_sha256"], "PNG payload changed on disk")
                else:
                    require(data == archive.read(name), "Non-PNG payload changed")
        proof = {
            "scope": "Local donor ZIP storage experiment only, PNG IDAT recoding, no hardware or VM run",
            "image_sha256": MEDIA_SHA, "donor_zip_sha256": ARCHIVE_SHA, "donor_zip_bytes": len(donor),
            "zip_sha256": digest(movie), "zip_bytes": movie.stat().st_size, "path": movie.name,
            "descriptor": DESC.decode().splitlines(), "descriptor_sha256": sha256(DESC).hexdigest(),
            "members": len(entries), "zip_stored": True, "entry_order_preserved": True,
            "non_idat_unchanged": True, "rgba_identical_frames": len(frames), "rgba_bytes": len(frames) * ROW * HEIGHT,
            "donor_scanline_filters": dict(filters), "new_scanline_filter": 0, "deflate": "stored",
            "reader": "libpng " + LIBPNG, "build_script_sha256": digest(Path(__file__)), "frames": frames,
        }
        with (stage / "verification.json").open("x") as f:
            json.dump(proof, f, indent=2)
            f.write("\n")
        stage.rename(destination)
        print(json.dumps({k: v for k, v in proof.items() if k != "frames"}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    build(parser.parse_args().output.resolve())
