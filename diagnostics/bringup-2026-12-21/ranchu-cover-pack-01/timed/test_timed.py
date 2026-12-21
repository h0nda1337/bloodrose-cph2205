"""Run the previous presentation and geometry tests against the new private copy."""
import argparse
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from unittest.mock import patch

from build_timed import PACK, ORIG, reference, render_present, original, install, inventory, read, require, digest
from inspect_timed import inspection, fresh

TEST_FILES = {
    ORIG/'check_paths.py': 'd0425a6c8be8afdefc28ce9d694df71cc84092cdb1e15c7f66f0e38842367071',
    ORIG/'check_pixels.py': '3fbe0b8ea03a0f54fb5796b646592f245b767a6ac2efac9dd0b90d0e162bd9b4',
    ORIG/'check_present.py': 'a0cab6ddea0f7c2011362f2196b7273f451bbca3a3aedaf3bbb00adec3ef723a',
    ORIG/'test_present.cpp': '6ff164a50f8b16f52a122677986073323c026b3274b07f0a51cbe6a1d38ee90f',
    ORIG/'present_times.py': '1bc87dff66a90542d4a708a09dc73c58e972d286d3306d70219d0acc321860b6',
    PACK/'test-host/arm_neon.h': '59b5c91704431910e6ae42c914b3e9bc12b13eede396c7ac66f7866952e26e58',
    PACK/'test_arm64.py': '72e7ced0e32a10efaa2c782b5bc6cd906eb88d1f4645a66763ebb7b79bf6eded',
    PACK/'test_arm64.c': '7c46acceab6dac56891d8a561fefdbac834232033ca86360ccdcfe39845ba143',
}


def test(folder, out, arm):
    for name,pin in TEST_FILES.items():
        read(name,pin)
    report = inspection(folder)
    if arm:
        import test_arm64
        # Reuse the same isolated test with this variant's different ARM64 addresses.
        with patch.object(test_arm64,'check',inspection):
            test_arm64.test(folder,out)
        return
    import check_present, check_paths, check_pixels
    prior = reference()
    expected = json.loads((folder/'build.json').read_bytes())['source_sha256']
    with TemporaryDirectory(prefix='br-hwc-instrumented-test-') as tmp:
        root = Path(tmp)
        base = original(root/'reference',prior)
        def host_instrument(src):
            install(src,prior,base)
            require({k:digest(src/k) for k in expected} == expected,'Tested files differ from built files')
            # Available to x86_64 test compilation only. No effect on Android build.
            shutil.copyfile(PACK/'test-host/arm_neon.h',src/'arm_neon.h')
        src = root/'hwc3'
        render_present.baseline(src)
        host_instrument(src)
        guest = check_present.guest_test(root,src)
        display = check_present.display_test(root,src)
        entry = check_paths.copy_test(root,src)
        require(guest['emitted_pairs'] == 127 and guest['last_number'] == 128 and
                display['emitted_pairs'] == 119 and display['last_number'] == 128 and
                entry['overlays_rejected'] == 4, 'Unexpected timing tests')
        print('PASS paired presentation logs and DMA/geometry fault cases',flush=True)
        with patch.object(check_pixels,'HERE',root),patch.object(check_pixels,'instrument',host_instrument):
            check_pixels.main(root/'test-pixels.json')
        raw = json.loads((root/'test-pixels.json').read_bytes())
        require(raw['source_sha256'] == expected and raw['frames'] == raw['ordered_stage_times_checked'] == 102
                and raw['all_x_padding_source_bytes_checked'],'Unexpected pixel path')
        result = dict(scope='x86_64 lane model, full-pixel oracle, synthetic HWC logs, mocked DRM and DMA. No timing inference.',
                      compositor_sha256=report['compositor_sha256'],build_sha256=report['build_receipt_sha256'],
                      source_sha256=expected,sanitizers=['address','undefined'],presentation=guest,
                      display=display,copy_and_exterior=entry,
                      pixels={key:raw[key] for key in ('zip_sha256','frames','controls','matched_ids',
                                'ordered_stage_times_checked','all_pixels_oracle','all_x_padding_source_bytes_checked')},
                      system_vm_used=False,physical_device_used=False)
    with out.open('x') as stream:
        json.dump(result,stream,indent=2)
        stream.write('\n')
    print('Timed host verification SHA-256',digest(out))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--input',required=True,type=Path)
    cli.add_argument('--output',required=True,type=Path)
    cli.add_argument('--arm-user',action='store_true')
    cmd = cli.parse_args()
    test(cmd.input.absolute(),fresh(cmd.output.absolute()),cmd.arm_user)
