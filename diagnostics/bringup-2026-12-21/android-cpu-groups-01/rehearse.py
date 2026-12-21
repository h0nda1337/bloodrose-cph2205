"""Compare #21 RAM startup with and without CPU groups, entirely offline."""
from argparse import ArgumentParser
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from profiles import HEADER, HERE, INIT, ROOT, VENDOR, decode, require, sha
sys.path[:0] = [str(ROOT/'drm-phase-cost-01'), str(ROOT/'drm-movie-probe-01')]
from rehearse_movie import (check_kernel, capture, fixture, prepare_run, profile_data, Replay,
                            stream, trailer)
from physical_movie import movement


def check_variant(tmp):
    link = check_kernel()
    old, before, saved = fixture(tmp, 'movie-vector', 21)
    new, after, files = fixture(tmp, 'movie-cpu', 21)
    a, hashes = profile_data('movie-vector')
    b, updated = profile_data('movie-cpu')
    require(hashes == updated and a['display_report'] == b['display_report'] and
            all(old[k] == new[k] for k in ('kernel_sha256','policy_sha256','volume_manifest_sha256')),
            'The comparison changed the kernel, volumes, observer or policy')
    require(before['inherited_sections'] == after['inherited_sections'] and
            before['cmdline_delta'] == after['cmdline_delta'] and
            saved.keys() == files.keys() and all(saved[k][0] == files[k][0] for k in files) and
            sorted(k for k in files if files[k] != saved[k]) == ['fixtures/self.pin','init'],
            'Unexpected changes outside RAM launcher and its measurement')
    key = 'handoff/bootstrap_assets.generated.h'
    sa, sb = a['pinned_source_sha256'],b['pinned_source_sha256']
    require(sa.keys() == sb.keys() and [k for k in sa if sa[k] != sb[k]] == [key] and
            sa[key] == HEADER, 'Unexpected changes to other launcher sources')
    raw = (HERE/'launcher-01/source'/key).read_bytes()
    require(sha(raw) == sb[key], 'Unexpected bootstrap header')
    contents = decode(raw)
    require(sha(contents[VENDOR]) == b['cpu_profiles_sha256'] and sha(contents[INIT]) == b['cpu_setup_sha256']
            and b'BRCPU_BEGIN' not in contents[INIT] and b'persist.sys.animation.log' not in contents[INIT],
            'Guest-only observers must stay in the VM')
    folder = tmp/'movie-cpu'
    tags = [103,*range(1,103),*range(62,87)]
    phase = stream(128, 'full')+trailer(128).replace(b'7000000,2', b'3700000,1')
    movie = b'BRMOVIE/1 128 6450000000 '+b' '.join(str(n).encode() for n in tags)+b'\n'
    def synthetic(preflight,volumes,after_staged):
        require({v.name:v.sha for v in volumes} == hashes, 'Unpinned volume')
        mock = Replay(b'BRDISPLAY/2 BEGIN kernel=21\nBRDISPLAY/2 STATE outcome=applied-stable\n'
                      b'BRDISPLAY/2 CONTINUE\n'+phase+movie)
        after_staged(mock, {'marker':'synthetic CPU trial', 'staged':True})
        require(not mock.rx.read() and mock.tx.getvalue() == b'BRDISPLAY/2 READY\nBRDISPLAY/2 ACK\n',
                'Unexpected handoff')
        return {'staged':True}
    with patch.object(capture,'capture_staged',synthetic):
        require(prepare_run.collect(folder) == 0, 'Invalid mock transfer')
    cap = folder/'capture'
    require((cap/'movie-wire.bin').read_bytes() == movie and (cap/'phase-wire.bin').read_bytes() == phase,
            'Incomplete recording')
    test = movement(json.loads((cap/'movies.json').read_bytes())['rows'])
    require(test['paired_loop']['first']['count'] == 24 and test['windows']['introduction']['count'] == 60,
            'Unexpected pairing')
    return dict(physical_execution=False,control=old,experimental=new,link=link,
                changed_source=key,unchanged_volume_sha256=hashes,synthetic_samples=len(tags),
                synthetic_repeated_pairs=len(test['paired_loop']['pairs']))


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    out = parser.parse_args().output.resolve()
    require(out.parent == HERE and not out.exists() and __debug__, 'Enable assertions and use a new path')
    with TemporaryDirectory(dir=HERE) as tmp:
        result = check_variant(Path(tmp))
    with out.open('x') as f:
        json.dump(result,f,indent=2)
        f.write('\n')
    print('Two local recovery fixtures checked, synthetic stream decoded')
