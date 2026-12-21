"""Recheck the unmodified #26 baseline or the single-property VM variant."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import re

from prepare_timing import CONTROL, RAM, RECEIPT, checkpoint, verify, base, require
from read_timing import read
from verify_nested_rgb import verify_nested


def verify_run(folder):
    control = folder == CONTROL
    if control:
        checkpoint()
        require(base.digest(folder/'run.json') == '9670425907ee765cce512caf85d086614a8561f6382b3b65070fe31ee0c179e4',
                'VM control changed')
    else:
        require(verify(folder) == json.loads((folder/'timing-prepared.json').read_bytes()),
                'Unexpected isolated diagnostic')
    prepared, archive, offline, run = [json.loads((folder/(key+'.json')).read_bytes()) for key in
                                      ('prepared','archive','offline','run')]
    require(run['passed'] and run['qemu_exit_code'] == 0 and run['attached_block_drives'] == 0 and
            run['block_inventory_checked_before_cpu_start'] and run['geometry'] == [1080,2400,4352] and
            run['kernel_sha256'] == '65491815bb01cd97ce6ed94148831a5fc8b96d673a23e3a897285b9d89fd0ab4',
            'Expected the tested diskless VM')
    require(archive['runtime_elf_sha256'] == prepared['elf_sha256'] == base.digest(folder/'runtime-init') and
            archive['policy_sha256'] == '1046a2188797dacf31fa786dad2cd2f84aff9d6d5f95946729e060af713c27be' and
            archive['bundle_sha256'] == prepared['bundle_sha256'] and
            archive['initrd_sha256'] == offline['initrd_sha256'] == run['initrd_sha256'] and
            offline['immutable_image_count'] == 5 and run['prepared_sha256'] == base.digest(folder/'prepared.json')
            and run['offline_sha256'] == base.digest(folder/'offline.json'), 'VM receipt mismatch')
    console = folder/'guest-console.log'
    parsed = read(console)
    require(parsed['log_sha256'] == run['console_sha256'], 'Changed console')
    frames = sorted(folder.glob('bootanimation-*.ppm'), key=lambda p:int(p.stem.split('-')[-1]))
    rgb = verify_nested(frames,console,True,True)
    require(rgb == run['rgb_verification'] and rgb['passed'] and rgb['exact_distinct_movie_frames'] >= 3,
            'Panel verification failed')
    nested = rgb['nested_pid_namespace_runtime']
    pid, = nested['android_movie_and_timing_pids']
    tid, = nested['kernel_bootanim_exec_pids']
    require(parsed['startup_markers'] == [{'pid':int(pid), 'logger':'disable' if control else 'enable'}]
            and bool(parsed['rows']) == (not control), 'Missing logger or player records')
    lines = console.read_text(errors='replace').splitlines()
    task_lines = [s for s in lines if re.search(r'\[\s*T'+re.escape(tid)+r'\]',s)]
    return {'scope':'QEMU only. Exact RGB, player property and timing. No elapsed-time inference for hardware.',
            'reference_vm':control,'control_sha256':RECEIPT, 'run_sha256':base.digest(folder/'run.json'),
            'matched_frames':rgb['source_frame_order'], 'runtime':nested, 'logger':parsed,
            'bootanim_profile_failure_seen':any('Failed to apply MaxPerformance task profile' in s for s in task_lines),
            'bootanim_missing_stune_seen':any('failed to open /dev/stune/top-app/tasks' in s for s in task_lines)}


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('--candidate',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    folder=args.candidate.resolve()
    require(folder.parent == RAM,'Expected a candidate in ram14')
    result=verify_run(folder)
    with args.output.open('x') as f:
        json.dump(result,f,indent=2)
        f.write('\n')
    print('Captured', len(result['matched_frames']), 'frames and', result['logger']['unique_timing_lines'],
          'native timing samples')
