#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Build and audit profile 9 from the packaged #25 recovery. No device access."""
import argparse
import copy
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
REF = HERE.parent
ROOT = REF.parent
PACKAGE = ROOT / 'physical-kernel25-ui-20261215T051636Z/package'
IDENTITY = REF / 'cph2205-ft3518-identity-02'
COMPATIBLE = 'bloodrose,cph2205-ft3518-touch'
OUTPUT = HERE / 'DT04-overlay-09-ft3518-touch.dtbo'
TABLE = HERE / 'recovery-dtbo.table'
REPORT = HERE / 'verification.json'
PARENT_SHA = '7247604d2c02e1105e4f0d2af631be6cb799eda2de093dce05a80b2c968a054e'
DTB_SHA = 'f07365003a67517551c502d77eb45229a8b299d21a39e57b76d8be316f0f52cf'
TABLE_SHA = '8553e37af3503deda8347814604f58938ceb4cf74c4dced694e78dfe6f4faaff'


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pin(path, digest):
    data = path.read_bytes()
    require(sha(data) == digest, 'Unexpected input ' + path.name)
    return data


def load(path, digest):
    pin(path, digest)
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def replace_last(dt, raw, replacement):
    """Profile 9 is last. Change only its payload, size and the total table size."""
    header, records = dt.table(raw)
    require(len(records) == 10 and header[2:6] == (32, 32, 10, 32), 'Wrong DTBO format')
    size, offset, idx, *other = records[9][0]
    require(idx == 9 and offset + size == len(raw), 'Unexpected profile 9 location')
    out = bytearray(raw[:offset] + replacement)
    struct.pack_into('>I', out, 4, len(out))
    struct.pack_into('>I', out, header[5] + 9 * header[3], len(replacement))
    new_header, new_records = dt.table(bytes(out))
    require(new_header[2:] == header[2:] and records[:9] == new_records[:9] and
            new_records[9][0][1:] == records[9][0][1:] and new_records[9][1] == replacement,
            'Changed table metadata or unrelated profile')
    return bytes(out)


def verify_delta(previous, candidate, path):
    expected = copy.deepcopy(previous)
    node = expected[path]
    require(node['status'] == b'disabled\0' and node['compatible'] == b'focaltech,fts\0'
            and node.pop('interrupts') == struct.pack('>4I', 1, 2, 1, 0), 'Unexpected parent client')
    node.update(status=b'okay\0', compatible=COMPATIBLE.encode() + b'\0')
    require(expected == candidate, 'Change outside the three approved FocalTech properties')


def check_pins(dt, mux, merged):
    bus = merged[mux.BUS]
    child = merged[mux.BUS + '/Focaltech@38']
    gt = merged[mux.BUS + '/gt1151@14']
    names = bus['pinctrl-names'].split(b'\0')
    default = dt.handles(merged)[dt.be(bus['pinctrl-0'])]
    require(bus['compatible'] == b'mediatek,mt6779-i2c\0' and bus['status'] == b'okay\0'
            and names[0] == b'default' and names[5] == b'ts_i2c_mode'
            and bus['pinctrl-0'] == bus['pinctrl-5'] and default == mux.MUX
            and merged[default + '/pins_cmd_dat']['pinmux'] == struct.pack('>2I', 0x3301, 0x3401),
            'I2C0 pin state differs from #11')
    pinmux = struct.unpack('>2I', merged[default + '/pins_cmd_dat']['pinmux'])
    enabled = [path for path, node in merged.items() if path.startswith(mux.BUS + '/')
               and node.get('status', b'okay\0') != b'disabled\0']
    require(enabled == [mux.BUS + '/Focaltech@38'] and gt['status'] == b'disabled\0'
            and child['compatible'] == COMPATIBLE.encode() + b'\0' and child['status'] == b'okay\0'
            and dt.be(child['reg']) == 0x38 and child['chip-name'] == b'FT3518\0'
            and 'interrupts' not in child and 'interrupts-extended' not in child,
            'Expected exactly one polling client')
    require(child['enable2v8_gpio'] == struct.pack('>3I', 36, 4, 1)
            and child['reset-gpio'] == struct.pack('>3I', 36, 58, 0)
            and child['irq-gpio'] == struct.pack('>3I', 36, 1, 0x2002)
            and not any(p.endswith('-supply') for p in child), 'Unexpected GPIO/supply data')
    panel = struct.unpack('>2I', child['touchpanel,panel-coords'])
    display = struct.unpack('>2I', child['touchpanel,display-coords'])
    require(panel == (4320, 9600) and display == (1080, 2400)
            and child['high_resolution_support'] == b'' and 'high_resolution_support_x8' not in child,
            'Unexpected coordinate mode')
    return dict(enabled=enabled, gt1151='disabled', interrupts=False, interrupts_extended=False,
                pinctrl_0=default, pinctrl_0_equals_5=True, pinmux=list(pinmux),
                panel=list(panel), display=list(display), high_resolution_support=True,
                high_resolution_support_x8=False, preserved_gpio_cells={
                    k: list(struct.unpack('>3I', child[k])) for k in ('reset-gpio', 'enable2v8_gpio', 'irq-gpio')})


def build():
    iid = load(IDENTITY / 'verify_probe_overlay.py',
               '5672798a3e1d8171a9abc1200cc700240e5e4de0011a28e7a91140ef48678e5c')
    pin(iid.REFERENCE / 'verify_mux_overlay.py',
        'f5569ed475cd98b962395bff11c5bb8a8f484e93d2022454ce3aa8b8045ce1f0')
    mux = iid.load_mux()
    dt = mux.input_parser()
    parser = load(ROOT / 'reference-uefi/scripts/recovery_image.py',
                  '83258d9c098cd0fdf3fc66e7751fef18659f429bd2a9d8412b5e6f21fe781211')
    manifest = json.loads(pin(PACKAGE / 'build.json',
                              '01137733920233c54f3281d1214f301dca7f6da32318b34d30bd3c0643f13f3c'))
    parent = parser.AndroidV2(pin(PACKAGE / 'recovery.img', PARENT_SHA)).components
    require(manifest['kernel_build'] == 25 and manifest['candidate_sha256'] == PARENT_SHA
            and sha(gzip.decompress(parent['kernel'])) == manifest['kernel_sha256']
            and not parent['second'], 'Wrong recovery package')
    base = pin(mux.DT04 / 'dtb.table', DTB_SHA)
    raw = parent['recovery_dtbo']
    require(parent['dtb'] == base and sha(raw) == TABLE_SHA, 'Unexpected #25 tables')
    _, bases = dt.table(base)
    _, overlays = dt.table(raw)
    _, original = dt.table(pin(mux.DT04 / 'recovery-dtbo.table',
                               'ffebda201edab60128e1282d05b5e4f8f9589bf068a0152fa9987fcdb6f19b12'))
    parent_mux = pin(mux.OUTPUT, '51cf2032e5e407cd194722d87cbb7bd8ea4b81a0412c5fcf9a914950405f9b85')
    require(len(bases) == 1 and len(overlays) == len(original) == 10
            and overlays[:9] == original[:9] and overlays[9][1] == parent_mux
            and overlays[9][0][2:] == original[9][0][2:], 'Wrong DT04 lineage')
    identity = pin(iid.FDT, '99d3432fd434bad4f429b295ca4c3aaf38876fdef080d109a59971607cf4d5b4')
    prior = json.loads(pin(iid.REPORT, '13201b0aa6780dd85013e8eff2b0ca4070be0382b7d2771c1609656aeef64511'))
    transport_sha = mux.verify_physical(dt)
    pin_sha = iid.readback_scope(mux, dt)
    require(prior['overlay_sha256'] == sha(identity) and prior['parent_mux_physical_verification_sha256'] == pin_sha,
            'Identity overlay lineage mismatch')
    with TemporaryDirectory(dir=HERE, prefix='check-') as tmp:
        dtb, overlay, merged = (Path(tmp) / x for x in ('base.dtb', 'input.dtbo', 'out.dtb'))
        dtb.write_bytes(bases[0][1])
        overlay.write_bytes(identity)
        mux.run('fdtput', '-t', 's', overlay, iid.DEVICE, 'compatible', COMPATIBLE)
        result = overlay.read_bytes()
        new = dt.fdt(result)
        expected = dt.fdt(identity)
        require(expected[iid.DEVICE]['compatible'] == iid.COMPATIBLE.encode() + b'\0', 'Wrong identity binding')
        expected[iid.DEVICE]['compatible'] = COMPATIBLE.encode() + b'\0'
        require(new == expected, 'Identity metadata changed')
        verify_delta(dt.fdt(parent_mux), new, iid.DEVICE)
        table = replace_last(dt, raw, result)
        _, rebuilt = dt.table(table)

        def merge(blob):
            overlay.write_bytes(blob)
            mux.run('fdtoverlay', '-i', dtb, '-o', merged, overlay)
            data = merged.read_bytes()
            return dt.fdt(data), sha(data)

        profiles = []
        for i, ((meta, before), (_, after)) in enumerate(zip(overlays, rebuilt)):
            first, first_sha = merge(before)
            last, last_sha = merge(after)
            if i == 9:
                verify_delta(first, last, mux.BUS + '/Focaltech@38')
                pins = check_pins(dt, mux, last)
            else:
                require(first == last and first_sha == last_sha, 'Unrelated merged DT changed')
            require(dt.handles(first) == dt.handles(last), 'Phandle mapping changed')
            profiles.append(dict(index=i, id_rev_custom=list(meta[2:]), old_overlay_sha256=sha(before),
                                 new_overlay_sha256=sha(after), old_merged_sha256=first_sha,
                                 new_merged_sha256=last_sha, merged_delta=dt.diff(first, last)))
    receipt = dict(scope='Offline DT04 for kernel #26, no runtime touch or electrical verification',
                   dtc=mux.run('fdtoverlay', '-V').decode().strip(), parent_recovery=str((PACKAGE / 'recovery.img').relative_to(ROOT)),
                   parent_recovery_sha256=PARENT_SHA, parent_kernel_build=25, dtb_table_sha256=DTB_SHA,
                   parent_recovery_dtbo_sha256=TABLE_SHA, identity_overlay_sha256=sha(identity),
                   transport11_receipt_sha256=transport_sha, pinmux11_receipt_sha256=pin_sha,
                   overlay_sha256=sha(result), overlay_size=len(result), recovery_dtbo_sha256=sha(table),
                   recovery_dtbo_size=len(table), compatible=COMPATIBLE, pin_review=pins, profiles=profiles)
    return {OUTPUT: result, TABLE: table, REPORT: (json.dumps(receipt, indent=2) + '\n').encode()}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Reconstruct and compare all three files')
    args = parser.parse_args()
    if not args.check:
        require(not any(p.exists() for p in (OUTPUT, TABLE, REPORT)), 'Outputs exist, use --check')
    for path, data in build().items():
        if args.check:
            require(path.read_bytes() == data, 'Artifact differs: ' + path.name)
        else:
            with path.open('xb') as stream:
                stream.write(data)
        print(sha(data), len(data), path.name)
