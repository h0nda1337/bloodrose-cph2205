"""Check candidate file types in both policies without loading them in the kernel."""
from argparse import ArgumentParser
from pathlib import Path
import json
import sys

from profiles import ROOT, sha, require

sys.path.insert(0,str(ROOT/'drm-cadence-01'))
from check_access import query, OLD, OLD_SHA

CURRENT=ROOT/'drm-cadence-01/policy-01/cadence.policy30'
PIN='ec2dda32dc75b88ac539b8de52eef6f9d7a4b09c1154cf7c8162422dcb36d7e1'


def audit():
    require(sha(OLD.read_bytes())==OLD_SHA and sha(CURRENT.read_bytes())==PIN,'Unexpected policy')
    tasks=('logd','init','surfaceflinger','bootanim','system_server','vold','ueventd','storaged')
    rules=[(name,'object_r:'+label,'file','open read getattr') for name in tasks
           for label in ('tmpfs','rootfs','vendor_configs_file','vendor_file','system_file')]
    old,now=query(OLD,rules),query(CURRENT,rules)
    require(old==now,'Policy drift')
    matrix={name:{label.split(':')[-1]:all(old[f'{name} {label}:{kind} {permission}']
                                                  for permission in perms.split())
                  for service,label,kind,perms in rules if service==name} for name in tasks}
    require(all(v['vendor_configs_file'] for v in matrix.values()),'Missing consumer')
    return dict(scope='Offline SELinux file access rules only. Does not prove a runtime label, file path '
                'resolution or a live denial. No policy change or load.',vm=OLD_SHA,physical=PIN,
                identical_observed_rules=True,all_of_read_open_getattr=matrix)


if __name__=='__main__':
    cli=ArgumentParser()
    cli.add_argument('--output',type=Path,required=True)
    file=cli.parse_args().output
    report=audit()
    with file.open('x') as f:
        json.dump(report,f,indent=2)
        f.write('\n')
    print('Both policies agree on all',len(report['all_of_read_open_getattr']),'consumers')
