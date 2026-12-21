"""Verify the two RAM guests separately from the question of scheduler membership."""
from argparse import ArgumentParser
import json
from pathlib import Path
import re
import sys

from profiles import HERE, INIT, ROOT, VENDOR, decode, require, sha
sys.path.insert(0, str(ROOT/'bootanimation-texture-study-01'))
import read_timing

RAM = ROOT/'recovery-volume-bundle-01/handoff/ram14'
BASE = RAM/'candidate-26-cost-observation'
CANDIDATE = RAM/'candidate-28-cpu-profiles'
BASE_SHA = 'b70920ed9b99d2c0a09c99c8c0fd53c0ca0a5731cfae38ca9c21c830066f1dfa'
TRIAL_SHA = '5452a40d9e688e93d4a7761a10e8bdf834f3111bbaedb90ca6c1ac84f7d76055'
KERNEL = '65491815bb01cd97ce6ed94148831a5fc8b96d673a23e3a897285b9d89fd0ab4'
HEADER_PATH = 'source/handoff/bootstrap_assets.generated.h'


def membership(log, pids):
    # The observer and PID namespace are inside the Android guest. Ignore interleaved
    # kernel messages, and never treat an absent marker as proof of membership.
    sections = {name:[] for name in ('BEGIN','BOOT','TOP','SF','FOREGROUND','ONLINE','END')}
    keys = []
    for line in log.splitlines():
        marker = re.fullmatch(r'BRCPU_(\w+)', line.strip())
        if marker:
            keys.append(marker[1])
        elif keys and keys[-1] in sections and keys[-1] not in ('BEGIN','END') and re.fullmatch(r'\d+(?:[ -]\d+)*', line.strip()):
            sections[keys[-1]].append(line.strip())
    complete = keys == list(sections)
    boot, sf = sections['BOOT'], sections['SF']
    return dict(complete=complete, sections=sections, markers=keys,
                player_in_top_app=complete and len(boot)==1 and boot[0] in pids and boot[0] in sections['TOP'],
                compositor_in_foreground=complete and len(sf)==1 and sf[0] in sections['FOREGROUND'])


def check(directory, expected, *, short_run=False):
    def digest(name):
        return sha((directory/name).read_bytes())
    def read(name):
        return json.loads((directory/name).read_bytes())
    metadata, run = read('prepared.json'), read('run.json')
    require(run['passed'] and run['qemu_exit_code']==0 and run['attached_block_drives']==0
            and run['block_inventory_checked_before_cpu_start'] and run['kernel_sha256']==KERNEL
            and digest('prepared.json')==run['prepared_sha256']==expected
            and digest('runtime-init')==metadata['elf_sha256']
            and digest('runtime-panel.dtb')==metadata['dt']['sha256']
            and digest('guest-console.log')==run['console_sha256']
            and digest('offline.json')==run['offline_sha256']
            and run['initrd_sha256']==read('offline.json')['initrd_sha256']==read('archive.json')['initrd_sha256']
            and run['geometry']==[1080,2400,4352] and len(metadata['volumes'])==5
            and run['graphics_overlay']==metadata['graphics_overlay'], 'Invalid guest receipts')
    assets = decode((directory/HEADER_PATH).read_bytes())
    require({k:dict(bytes=len(v),sha256=sha(v)) for k,v in assets.items()}==metadata['assets'],
            'Unexpected guest assets')
    rgb = run['rgb_verification']
    ns = rgb['nested_pid_namespace_runtime']
    if short_run:
        # #31 used the original three-frame cap. Only that sealed run is
        # admissible here. All standard comparisons still require ten frames.
        require(digest('run.json')=='9512ffbdb480f5676314ce6f4d5923c84d35e40e7a2167c67eba48f7e5c4c2ba'
                and rgb['exact_distinct_movie_frames']==3, 'Unexpected short guest')
    count = 3 if short_run else 10
    require(ns['passed'] and rgb['passed'] and rgb['forward_motion_observed'] and
            rgb['panel_fit']['compared_pixels_per_frame']==2592000 and
            rgb['source_frame_order'] == [f'part0/poweron_{i:02}.png' for i in range(count)], 'RGB control changed')
    frames = {}
    for row in rgb['captures']:
        if row['exact_panel_match']:
            name = row['closest_movie_frame']
            require(row['different_pixels']==0 and all(row['outer_edges_with_nonblack_pixels'].values())
                    and Path(row['capture']).name==row['capture']
                    and digest(row['capture'])==row['capture_sha256'], 'Incomplete panel match')
            frames[name] = row['rgb_sha256']
    require(list(frames)==rgb['source_frame_order'], 'Incomplete frame series')
    log = (directory/'guest-console.log').read_text(encoding='utf8', errors='replace')
    errors = re.findall(r'\[\s*T(\d+)\] libprocessgroup: Failed to apply (HighPerformance|MaxPerformance) task profile',log)
    tasks = {k:ns[k] for k in ('kernel_bootanim_exec_pids','kernel_surfaceflinger_exec_pids')}
    roles = {k:[name for tid,name in errors if tid in ids] for k,ids in tasks.items()}
    return metadata, rgb, dict(name=directory.name, run_sha256=digest('run.json'),
        console_sha256=run['console_sha256'], exact_frame_sha256=frames,
        exec_ids=tasks, failed_by_role=roles, failed_profiles=errors,
        failed_stune_tasks=log.count('failed to open /dev/stune/'),
        init_errors=log.count('init: failed to set task profiles'),
        other_profile_read_errors=[line for line in log.splitlines()
                                   if 'Failed to read task profiles from ' in line],
        optional_schedtune_mount_errors=log.count('Failed to mount optional controller schedtune'),
        display_errors=sorted({m[0] for m in re.finditer(
            r'(?:RenderEngine|SurfaceFlinger): Failed to set (?:main|render-engine) task profile', log)}),
        membership=membership(log, ns['android_init_bootanim_service_pids']))


def verify():
    control, rgb, before = check(BASE,BASE_SHA)
    require(before['run_sha256']=='9670425907ee765cce512caf85d086614a8561f6382b3b65070fe31ee0c179e4'
            and len(before['failed_profiles'])==6 and all(before['failed_by_role'].values()),
            'Missing negative control')
    trial, new_rgb, after = check(CANDIDATE,TRIAL_SHA)
    require({k for k in control.keys()|trial.keys() if control.get(k)!=trial.get(k)}
            == {'assets','elf_sha256','elf_bytes'} and rgb['zip_sha256']==new_rgb['zip_sha256']
            and before['exact_frame_sha256']==after['exact_frame_sha256'], 'Unrelated change')
    deployed = decode((HERE/'launcher-01'/HEADER_PATH).read_bytes())
    guest = decode((CANDIDATE/HEADER_PATH).read_bytes())
    require(deployed.keys()==guest.keys() and all(guest[k]==deployed[k] for k in guest if k!=INIT)
            and guest[INIT].endswith(deployed[INIT]) and VENDOR in deployed and
            b'BRCPU_BEGIN' not in deployed[INIT], 'VM to recovery policy mismatch')
    obs = after['membership']
    verified = bool(obs['player_in_top_app'] and obs['compositor_in_foreground']
                    and not any(after[k] for k in ('failed_profiles','init_errors','display_errors','failed_stune_tasks')))
    timing = read_timing.read(CANDIDATE/'guest-console.log')
    return dict(scope='QEMU only. No Oppo speed or frequency inferred.',baseline=before,trial=after,
                cpu_groups_verified=verified,identical_images_and_volumes=True,
                timing_log_records=timing['unique_timing_lines'],timing_markers=timing['startup_markers'])


if __name__=='__main__':
    cli=ArgumentParser()
    cli.add_argument('--output',type=Path,required=True)
    args=cli.parse_args()
    result=verify()
    with args.output.open('x') as f:
        json.dump(result,f,indent=2)
        f.write('\n')
    print(json.dumps({k:v for k,v in result.items() if k not in ('baseline','trial')}))
    print(json.dumps(result['trial']['membership']))
    if not result['cpu_groups_verified']:
        raise SystemExit('No conclusive CPU assignment proof')
