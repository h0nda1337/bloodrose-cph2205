"""Pinned, ordered EROFS inputs for the recovery volume transport."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
PAGE = 4096
IMAGE_MAGIC = bytes.fromhex('e2e1f5e0')


@dataclass(frozen=True)
class Volume:
    name: str
    path: Path
    size: int
    sha: str
    witness: str


VOLUMES = (
    Volume('system', ROOT / 'erofs-vndk31-tar-03/system_a-vndk31-experimental.erofs.img',
           940756992, '728e0adc6a2b10c5ab9e3d15a7c1882da4349503cecfa13fe4b2bd5109d45113',
           'system/build.prop'),
    Volume('system-ext', ROOT / 'donor/system_ext_a.img', 427909120,
           '95e1cf3958b65ebf0dd31289ce0387e465168431e68c20b0934247e4b04843fc', 'etc/build.prop'),
    Volume('bootmedia', ROOT / 'motorola-bootanimation-media-01/motorola-bootanimation-media.erofs.img',
           101416960, '41d54efca1159c80895943673591cf91918db378ddba47b2cdf51f246de8c2d5',
           'bootanimation.zip'),
    Volume('graphics', ROOT / 'software-hwc-cuttlefish-01/vendor-overlay-02/cf14-17088453-graphics-vendor.erofs.img',
           26038272, 'f397c305dbbf6d98558d2d4fefccaf944d23d447d3bf172358b581525cf02e8b',
           'etc/vintf/manifest.xml'),
    Volume('private-graphics', ROOT / ('software-egl-cuttlefish-01/surfaceflinger-private-libgui-ab-fixture-02/'
                                      'surfaceflinger-private-libgui.erofs.img'), 5775360,
           '05a790faddcab0df51af2299da31545243dc1a49a2c466ddadc9946dd7030d3c', 'surfaceflinger'),
)


def bundle_digest(volumes):
    rows = ''.join(f'{v.name} {v.size} {v.sha} {v.witness}\n' for v in volumes)
    return sha256(rows.encode('ascii')).hexdigest()


def pins_header(volumes):
    source = [f'#define VOLUME_BUNDLE_DIGEST "{bundle_digest(volumes)}"',
              f'#define VOLUME_BUNDLE_BYTES UINT64_C({sum(v.size for v in volumes)})',
              'static const struct volume_pin volume_pins[] = {']
    source.extend(f'    {{"{v.name}", UINT64_C({v.size}), "{v.sha}", "{v.witness}"}},' for v in volumes)
    source.append('};')
    return '\n'.join(source) + '\n'


def validate_stream(volume, stream):
    """Read all pinned bytes before opening a real transport and keep this fd for upload."""
    head = stream.read(1028)
    if volume.size < PAGE or volume.size % PAGE or head != bytes(1024) + IMAGE_MAGIC:
        raise ValueError(f'{volume.name}: expected a partitionless, aligned EROFS image')
    digest = sha256(head)
    total = len(head)
    while chunk := stream.read(1024 * 1024):
        digest.update(chunk)
        total += len(chunk)
        if total > volume.size:
            raise ValueError(f'{volume.name}: image is larger than its pin')
    if total != volume.size or digest.hexdigest() != volume.sha:
        raise ValueError(f'{volume.name}: size or SHA-256 differs from its pin')
    stream.seek(volume.size - 512)
    if stream.read(8) == b'EFI PART':
        raise ValueError(f'{volume.name}: backup GPT found')
    stream.seek(0)
