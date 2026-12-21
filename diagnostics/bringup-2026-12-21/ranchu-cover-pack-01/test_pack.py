"""Compare the real E filter and the proposed loop's x86 lane model on the pinned ZIP."""
import argparse
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import platform
import shutil
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from render_pack import BASE, E, HEADER, HERE, LAB, ORACLE, PROFILE, digest, new, read, require, verify

TEST = HERE/'test-host/arm_neon.h'
TEST_PIN = '59b5c91704431910e6ae42c914b3e9bc12b13eede396c7ac66f7866952e26e58'
INPUTS = {
    E/'test_vector.py':'d13b1eecfe8c8a492bbff70ef898690a581ba81cf65908709cd7596f6f5bb049',
    E/'test_copy.cpp':'5a9851c44f2a9799e2e731efe20a2debd4b21c329c8f68b44d058b4627dfd455',
    E/'verify_copy.py':'549870a60f838bc4b05543e19973938a4013d9660948d29dcee6d08236285b7d',
    LAB/'test_direct.py':'d2dd9c7a8f86b66456085b58af9684476e1631e3b3199f110255dae9e1e68605',
    LAB/'direct.cpp':'977447397b30fd4cc8495512f14f2c163cb3488fc606968b7c286ce228b9192c',
    PROFILE/'comparison.json':ORACLE, TEST:TEST_PIN,
}


def run(output):
    verify()
    require(platform.machine() == 'x86_64', 'Use the x86_64 host for the lane-model test')
    for path,pin in INPUTS.items():
        read(path,pin)
    sys.path.insert(0,str(E))
    import test_vector,verify_copy
    lab = test_vector.lab
    with TemporaryDirectory(prefix='br-tint-model-') as tmp:
        root = Path(tmp)
        headers = root/'model'
        headers.mkdir()
        shutil.copyfile(HERE/HEADER,headers/HEADER)
        shutil.copyfile(TEST,headers/TEST.name)
        def pair(folder):
            # The harness normally compares an older scalar scale filter against E.
            # Here both libraries use E's exact vector cover and SHA provider.
            previous = folder/'previous'
            proposed = folder/'proposed'
            previous.mkdir()
            proposed.mkdir()
            old = test_vector.library(previous)
            with patch.object(test_vector,'HERE',headers):
                candidate = test_vector.library(proposed)
            def dispatch(mode,*args):
                return (candidate if mode else old)(1,*args)
            return dispatch
        with patch.object(lab,'library',pair), redirect_stdout(io.StringIO()):
            lab.main(argparse.Namespace(output=root/'pixels.json',repeats=1))
        result = json.loads((root/'pixels.json').read_bytes())
        require(result['frames'] == 102 and result['all_pixels_oracle'] and
                result['all_x_padding_source_bytes_checked'] and len(result['controls']) == 4 and
                len({row['frame'] for row in result['measurements']}) == 102, 'Incomplete movie oracle')
        # Stage the original DrmBuffer entry method and the new header for the
        # existing DMA ioctl stub and ASan/UBSan tests. No ARM ELF is fabricated.
        spec = json.loads((BASE/'build.json').read_bytes())
        report = {'source_sha256':{HEADER:digest(HERE/HEADER),
                                   'DrmBuffer.cpp':spec['source_sha256']['DrmBuffer.cpp']}}
        art = root/'artifacts-01'
        review = art/'review-source'
        review.mkdir(parents=True)
        for path in (HERE/HEADER, TEST, BASE/'review-source/DrmBuffer.cpp'):
            shutil.copyfile(path,review/path.name)
        (art/'build.json').write_text(json.dumps(report))
        shutil.copyfile(E/'test_copy.cpp',root/'test_copy.cpp')
        with patch.object(verify_copy,'HERE',root), redirect_stdout(io.StringIO()):
            verify_copy.verify(root/'entry.json')
        check = json.loads((root/'entry.json').read_bytes())
        require(check['passed'] and 'overlays at four exterior boundaries' in check['cases'],
                'Missing exterior rejection evidence')
        receipt = dict(scope='x86_64 host. E versus exact loop with test-only LD4/ST3 lane semantics. '
                             'No ARM execution or performance measurement.',
                       source_sha256={HEADER:digest(HERE/HEADER),'test_pack.py':digest(Path(__file__)),
                                      'test-host/arm_neon.h':digest(TEST),'E.header':digest(E/HEADER)},
                       input_pins={str(k.relative_to(HERE.parent)):v for k,v in INPUTS.items()},
                       frames=result['frames'],zip_sha256=result['zip_sha256'],controls=result['controls'],
                       all_pixels_oracle=True,visible_rgb_pixels=102*1080*2400,
                       all_x_padding_source_bytes_checked=True,input_pitches=[4320,4335,4352],
                       source_offsets=[0,9,17],output_pitches=[4371,4352,4320],output_offset=7,
                       matched_e_output_bytes=True,asan_ubsan_entry=check['cases'],
                       entry_method_sha256=check['method_sha256'],arm_executed=False)
        verify()
        with output.open('x') as out:
            json.dump(receipt,out,indent=2)
            out.write('\n')
        print('All 102 frames, exterior guards, DMA failures, padding and 264384000 RGB pixels passed.',
              digest(output))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    run(new(parser.parse_args().output.absolute()))
