"""Check the byte-for-byte public snapshot without connecting to a phone."""
from pathlib import Path, PurePosixPath
import hashlib
import json

ROOT = Path(__file__).resolve().parents[1]


def verify():
    doc = json.loads((ROOT / 'PUBLICATION-MANIFEST.json').read_bytes())
    if doc['repository'] != 'h0nda1337/bloodrose-cph2205' or doc['schema_version'] != 1:
        raise ValueError('Unexpected release schema')
    seen = set()
    for row in doc['files']:
        name = row['path']
        path = PurePosixPath(name)
        if name in seen or '..' in path.parts or path.is_absolute() or '\\' in name:
            raise ValueError(name)
        seen.add(name)
        file = ROOT / path
        if file.is_symlink() or not file.resolve().is_relative_to(ROOT):
            raise ValueError(name)
        data = file.read_bytes()
        raw = b'blob ' + str(len(data)).encode() + b'\0' + data
        if (len(data) != row['bytes'] or
                hashlib.sha256(data).hexdigest() != row['sha256'] or
                hashlib.sha1(raw).hexdigest() != row['git_blob_sha1']):
            raise ValueError('File mismatch: ' + name)
    print(doc['latest_progress_date'], len(seen), 'public files verified')


if __name__ == '__main__':
    verify()
