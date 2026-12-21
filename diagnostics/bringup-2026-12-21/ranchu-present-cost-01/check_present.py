"""Host-only guest presentation and DRM regression checks with mock Android services."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from render_present import HERE, COST, C, FILES, baseline, instrument, digest, replace
import present_times


def extract(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


def compile_test(tmp, src, code):
    (tmp/'test.cpp').write_text(code)
    env = dict(os.environ, TMPDIR=str(tmp))
    subprocess.run(['clang++-19','-std=c++17','-O1','-Wall','-Wextra','-Werror',
                    '-Wno-unused-variable','-fsanitize=address,undefined',
                    '-fno-sanitize-recover=all','-fno-omit-frame-pointer','-iquote',src,'-c','test.cpp',
                    '-o','test.o'],cwd=tmp,env=env,check=True)
    subprocess.run(['g++','-no-pie','-fsanitize=address,undefined','test.o','-o','test'],
                   cwd=tmp,env=env,check=True)
    return subprocess.check_output([tmp/'test'],cwd=tmp,env=env,text=True).splitlines()


def validate(lines, expected):
    observed = {}
    if len(lines) != len(expected)*2:
        raise ValueError('Unexpected log count')
    for i in range(0,len(lines),2):
        hwc, guest = lines[i:i+2]
        if not hwc.startswith('BRHWCOST/1 ') or not guest.startswith('BRPRESENT/1 ') or len(guest)>180:
            raise ValueError('Incorrect log format')
        cost = present_times.frame_times.record(hwc.split(' ',1)[1],present_times.frame_times.table())
        line = present_times.record(guest.split(' ',1)[1])
        n = cost['attempt']
        if n != line['attempt'] or n in observed:
            raise ValueError('Different call numbers or duplicate')
        if line['submission_ns'] and line['submission_ns'] > cost['timestamps_ns']['flush']:
            raise ValueError('Submission follows DRM flush')
        observed[n] = (line['path'],line['source_waits'],line['source_locks'])
    if list(observed) != list(expected) or observed != expected:
        raise ValueError(('Unexpected path or counter',
                          [(k,v,expected.get(k)) for k,v in observed.items() if expected.get(k)!=v][:10]))
    return dict(emitted_pairs=len(observed), skipped_attempts=[n for n in range(1,129) if n not in observed],
                last_number=max(observed), longest_presentation_line=max(map(len,lines[1::2])))


def guest_test(tmp, src):
    guest = (src/'GuestFrameComposer.cpp').read_text()
    drm = (src/'DrmDisplay.cpp').read_text()
    client = (src/'DrmClient.cpp').read_text()
    # Keep the exact present method, layer wait/lock section, and logging block.
    (tmp/'layer.inc').write_text(extract(guest,'    BRHWC_TRACE("phase=guest.layer.fence.begin")',
                                         '    GrallocBufferView& srcBufferView ='))
    (tmp/'log.inc').write_text(extract(drm, '    if (brCost.number) {',
                                      '    DEBUG_LOG("%s: submitted atomic update,'))
    stub = extract(client,'std::tuple<HWC3::Error, ::android::base::unique_fd> DrmClient::flushToDisplay(',
                   '    ATRACE_CALL();')
    stub += extract(client,'    return mDisplays[displayId]->flush(mFd, inSyncFd, buffer, brPresent);',
                    'std::optional<std::vector<uint8_t>> DrmClient::getEdid')
    stub += extract(guest,'HWC3::Error GuestFrameComposer::presentDisplay(',
                    'bool GuestFrameComposer::canComposeLayer(')
    (tmp/'guest.inc').write_text(stub)
    lines = compile_test(tmp,src,(HERE/'test_present.cpp').read_text())
    direct = ('direct',0,0)
    normal = ('client',1,1)
    expected = {1:direct,2:normal,3:('layers',2,2),4:('layers',0,0),5:('empty',0,0),
                7:normal,8:('layers',1,1),9:direct,10:('invalid',0,0)}
    expected.update({i:normal for i in range(11,129)})
    return validate(lines, expected)


def display_test(tmp, src):
    client = (src/'DrmClient.cpp').read_text()
    display = (src/'DrmDisplay.cpp').read_text()
    methods = extract(client,'std::tuple<HWC3::Error, std::shared_ptr<DrmBuffer>> DrmClient::createSimpleDrmCopy(',
                      'bool DrmClient::handleHotplug')
    methods += extract(display,'std::tuple<HWC3::Error, ::android::base::unique_fd> DrmDisplay::flush(',
                       'bool DrmDisplay::onConnect')
    methods += extract(display,'bool DrmDisplay::onDisconnect','DrmHotplugChange DrmDisplay::checkAndHandleHotplug')
    (tmp/'production.generated.inc').write_text(methods)
    host = (C/'test_host.cpp').read_text()
    host = replace(host, '#include "RetiredScanout.h"', '''#include "RetiredScanout.h"
#include "PresentCost.h"
#include <cstdio>
#define ALOGI(fmt, ...) do { std::printf(fmt "\\n", __VA_ARGS__); errno=EIO; } while(false)''')
    host = replace(host, 'bool copySimpleDrmClientTarget(DrmBuffer& dst){',
                   'bool copySimpleDrmClientTarget(DrmBuffer& dst, ::bloodrose::cost::Record&){')
    host = replace(host, 'flush(Borrow,Borrow,const std::shared_ptr<DrmBuffer>&);',
                   'flush(Borrow,Borrow,const std::shared_ptr<DrmBuffer>&, const ::bloodrose::cost::Present* = nullptr);')
    host = replace(host, 'for(int i=0;i<60;i++)', 'for(int i=0;i<160;i++)')
    lines = compile_test(tmp,src,host)
    if 'release scenarios passed' not in lines[-1]:
        raise ValueError('Buffer release regression')
    return validate(lines[:-1],{i:('direct',0,0) for i in [7,*range(11,129)]})


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(dir=HERE) as temp:
        tmp = Path(temp)
        src = tmp/'hwc3'
        baseline(src)
        before = {p.name:digest(p) for p in src.iterdir() if p.is_file()}
        instrument(src)
        changed = {p.name:digest(p) for p in src.iterdir() if p.is_file() and digest(p)!=before.get(p.name)}
        if set(changed)!=set(FILES):
            raise ValueError('Unexpected modified files')
        previous = (COST/'artifacts-01/review-source/DrmDisplay.cpp').read_text()
        old_line = extract(previous,'        ALOGI("BRHWCOST/1 ', '        errno = saved;')
        if (src/'DrmDisplay.cpp').read_text().count(old_line) != 1:
            raise ValueError('Existing timing record was modified')
        result = dict(scope='Linux host ASan and UBSan with mock gralloc, layer and DRM. '
                            'The synthetic mock calls occupy at least 2 us to ensure clock progress. '
                            'These durations do not estimate device performance.',
                      checks=['client, multiple DEVICE layers, solid, empty and direct calls',
                              'nested presentation, disabled presentation, failed imports and locks',
                              'commit failures, invalid record, errno restoration, unchanged client pixels',
                              'one-to-one successful call IDs and hard stop after 128 attempts'],
                      tests_sha256={n:digest(HERE/n) for n in ['test_present.cpp','check_present.py']},
                      source_sha256=changed, guest=guest_test(tmp,src), display=display_test(tmp,src))
        build = HERE/'artifacts-01/build.json'
        if build.exists():
            if json.loads(build.read_bytes())['source_sha256'] != changed:
                raise ValueError('Tested source differs from the compiled receipt')
            result['matching_build_sha256'] = digest(build)
    if args.output:
        if args.output.resolve().parent != HERE:
            parser.error('Choose an unused path beside the script')
        with args.output.open('x') as f:
            json.dump(result,f,indent=2)
            f.write('\n')
    print(json.dumps({k:v for k,v in result.items() if k != 'source_sha256'}))


if __name__ == '__main__':
    main()
