"""Generate the C index from the original local ZIP without extracting any PNGs."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import struct
import sys
from zipfile import ZipFile, ZIP_STORED

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REPACK = ROOT / 'bootanimation-early-decode-01'
SHA_HEADER = ROOT / 'drm-movie-observer-01/launcher-01/source/sha256.h'
SHA_PIN = '45ebc2b6496e6f563a77e6c0c6ba383c803020052a2ef7185ccfa08300a1e5b8'
REPACK_PIN = 'c068b82db0791b5f73db041254f791ac6c80371e2f94e9f2e4f4954e4097dbb9'
ZIP_PIN = 'c2a20030b785594d00f418c8f997029b4989c622a6372bae367209644c63d085'
LENGTH = 101413651
NAMES = sorted(f'part{int(i>=61)}/poweron_{i:02d}.png' for i in range(102))
LOCAL = struct.Struct('<4s5H3I2H')
sys.dont_write_bytecode = True


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def original():
    require(sha256((REPACK/'repack.py').read_bytes()).hexdigest() == REPACK_PIN, 'Repack source changed')
    sys.path.insert(0, str(REPACK))
    import repack
    require(Path(repack.__file__).resolve() == REPACK/'repack.py', 'Unexpected media provider')
    return repack.original()


def entries(raw):
    require(len(raw) == LENGTH and sha256(raw).hexdigest() == ZIP_PIN, 'Unknown archive')
    rows = []
    with ZipFile(BytesIO(raw)) as archive:
        members = archive.infolist()
        require(sorted(z.filename for z in members) == sorted([*NAMES,'part0/','part1/','desc.txt']),
                'Unexpected entries or duplicate name')
        require(archive.read('desc.txt') == b'720 1612 30\r\np 1 0 part0\r\np 0 0 part1\r\n',
                'Wrong animation descriptor')
        offsets = {}
        end = 0
        for item in sorted(members, key=lambda z: z.header_offset):
            require(item.header_offset == end, 'Gap or overlapping members')
            sig, _, flags, method, _, _, crc, stored, size, namesz, extra = LOCAL.unpack_from(raw,end)
            at = end + LOCAL.size
            name = raw[at:at+namesz].decode('ascii')
            start = at + namesz + extra
            end = start + size
            require(sig == b'PK\x03\x04' and not flags and flags == item.flag_bits and
                    method == item.compress_type == ZIP_STORED and name == item.filename and
                    crc == item.CRC and size == stored == item.compress_size == item.file_size and
                    end <= archive.start_dir and archive.read(item) == raw[start:end],
                    'Local and central directory disagree')
            if name in NAMES:
                require(size >= 45 and raw[start:start+16] == b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR'
                        and struct.unpack_from('>IIBB',raw,start+16) == (720,1612,8,6)
                        and raw[end-8:end-4] == b'IEND', 'Unexpected PNG layout')
                offsets[name] = (start, size, int(name.split('_')[-1][:-4]))
        require(end == archive.start_dir,'Central directory boundary')
        rows = [offsets[name] for name in NAMES]
    require([r[2] for r in rows] == [*range(61),100,101,*range(61,100)], 'Playback order changed')
    return rows


def generate(raw):
    sha = SHA_HEADER.read_bytes()
    require(sha256(sha).hexdigest() == SHA_PIN, 'Local C SHA-256 source changed')
    rows = entries(raw)
    table = ['/* Generated metadata only. Regenerate with generate.py. */',
             f'#define BR_ZIP_BYTES {LENGTH}u',
             f'static const char br_zip_sha[] = "{ZIP_PIN}";',
             'static const struct br_entry br_entries[] = {']
    table.extend('    {%du, %du, %du},' % row for row in rows)
    table.append('};\n')
    outputs = {'movie_table.inc':'\n'.join(table).encode('ascii'), 'movie_sha.inc':sha}
    for name, data in outputs.items():
        path = HERE/name
        if path.exists():
            require(path.read_bytes() == data, 'Generated copy differs: ' + name)
        else:
            with path.open('xb') as f:
                f.write(data)
    return rows


if __name__ == '__main__':
    print(len(generate(original())), 'ZIP_STORED entries verified', ZIP_PIN)
