"""Restore the donor's modern CPU profiles when running without schedtune."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
INIT = 'bloodrose/init.rc'
VENDOR = 'vendor/etc/task_profiles.json'
HEADER = 'dffd6c183b2d69e743a435e1cf5a0adcb9ed74a6146831b4b7aafb5f03945fff'
BASE = ROOT / 'drm-movie-observer-01/launcher-01/source/handoff/bootstrap_assets.generated.h'
SYSTEM = ROOT / 'erofs-vndk31-tar-03/system_a-vndk31-experimental.erofs.img'
PINS = {
    'cgroups.json':'fa66bdef82590c22f473d9c4188ff18870c4c8d6c25e2dc2c9fbe7f6c458fcab',
    'task_profiles.json':'754e9b3563af12195a0a5b71e8f3257136fd61a48d4ed6b20b9ce8e8f54f9ad1',
    'task_profiles/task_profiles_30.json':'5e601087c56c10205a8be25352e717325af72db4f442d290ca63fdd155d48299',
    'task_profiles/cgroups_30.json':'161b4354ba862af4f24808d5ced6716bd20ee7af5ef76efe9efafc92879fce65',
    'init/hw/init.rc':'5da006c70c6f2aa6d55e2d42fa0e7c0c8e6191554f68e4bfe6554bab28c85ba5',
}
PERF = {
    'HighEnergySaving':'background', 'NormalPerformance':'system',
    'ServicePerformance':'system-background', 'HighPerformance':'foreground',
    'MaxPerformance':'top-app', 'RealtimePerformance':'rt',
    'CameraServicePerformance':'camera-daemon', 'NNApiHALPerformance':'nnapi-hal',
    'Dex2oatPerformance':'dex2oat',
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return sha256(data).hexdigest()


def read_inputs():
    require(Path('/proc/self/ns/mnt').readlink() != Path('/proc/1/ns/mnt').readlink(),
            'Use the private WSL mount namespace')
    with SYSTEM.open('rb') as f:
        from hashlib import file_digest
        require(file_digest(f, 'sha256').hexdigest() ==
                '728e0adc6a2b10c5ab9e3d15a7c1882da4349503cecfa13fe4b2bd5109d45113', 'Unexpected system')
    with TemporaryDirectory(prefix='br-profiles-') as tmp:
        path = Path(tmp)
        subprocess.run(['mount','-t','erofs','-o','loop,ro,nodev,noexec,nosuid', SYSTEM, path], check=True)
        try:
            files = {name:(path/'system/etc'/name).read_bytes() for name in PINS}
            require({name:sha(data) for name,data in files.items()} == PINS, 'Changed donor profiles')
            lib = (path/'system/lib64/libprocessgroup.so').read_bytes()
            require(sha(lib) == 'c684c6d950ee139b11ced280a52978c5cfa2750c30025a7468a41fccc6085937'
                    and b'/vendor/etc/task_profiles.json\0' in lib, 'Unexpected task profile loader')
            return files
        finally:
            subprocess.run(['umount',path],check=True)


def task_profiles(files):
    primary = json.loads(files['task_profiles.json'])
    old = json.loads(files['task_profiles/task_profiles_30.json'])
    cpu = json.loads(files['cgroups.json'])['Cgroups']
    require([(d['Controller'],d['Path']) for d in cpu if d['Controller'] in ('cpu','cpuset')] ==
            [('cpu','/dev/cpuctl'),('cpuset','/dev/cpuset')], 'Controller paths changed')
    require(json.loads(files['task_profiles/cgroups_30.json'])['Cgroups'][0]['Optional'] is True,
            'The legacy controller is now required')
    base = {p['Name']:p for p in primary['Profiles']}
    result = []
    for p in old['Profiles']:
        name = p['Name']
        if name in PERF:
            require(p['Actions'][0]['Params']['Controller'] == 'schedtune', name)
            action = {'Name':'JoinCgroup', 'Params':{'Controller':'cpu','Path':PERF[name]}}
        else:
            require(name in ('CpuPolicySpread','CpuPolicyPack'), 'Unexpected legacy policy')
            action = {'Name':'SetAttribute', 'Params':{'Name':'UClampLatencySensitive',
                                                       'Value':str(int(name == 'CpuPolicySpread'))}}
        require(base[name]['Actions'] == [action], 'Unexpected modern action ' + name)
        result.append(base[name])
    require(len(result) == len(set(p['Name'] for p in result)) == 11, 'Missing override')
    return (json.dumps({'Profiles':result}, separators=(',',':'))+'\n').encode('ascii')


def actions(files):
    # Preserve Android's system-owned tasks/procs and default scheduler weights.
    stock = {line.strip() for line in files['init/hw/init.rc'].decode().splitlines()}
    commands = []
    for controller, paths in [('cpuctl',sorted(set(PERF.values()))),
                              ('cpuset',['foreground','top-app','background','system-background'])]:
        for name in paths:
            path = '/dev/'+controller+'/'+name
            commands.append('mkdir '+path)
            if controller == 'cpuset':
                for part in ('cpus','mems'):
                    commands.append(f'copy /dev/cpuset/{part} {path}/{part}')
            for f in ('tasks','cgroup.procs'):
                commands += [f'chown system system {path}/{f}', f'chmod 0664 {path}/{f}']
    for cmd in commands:
        require(cmd in stock, 'Command absent from donor init ' + cmd)
    require(len(set(commands)) == len(commands), 'Repeated action')
    return ('on init\n' + ''.join('    '+cmd+'\n' for cmd in commands)+'\n').encode('ascii')


def decode(header):
    text = header.decode('ascii')
    rows = re.findall(r'\{"/([^"]+)", (asset_\d+), sizeof\(\2\), "([a-f0-9]{64})"\}', text)
    require(len(rows) == text.count('static const unsigned char asset_') > 0, 'Incomplete header')
    values = {}
    for name, key, expected in rows:
        body = re.search(r'unsigned char '+key+r'\[\] = \{(.*?)\};',text,re.S)[1]
        data = bytes(int(x,16) for x in re.findall(r'0x([0-9a-f]{2})',body))
        require(sha(data) == expected and name not in values, 'Corrupt asset ' + name)
        values[name] = data
    return values


def encode(values):
    lines = ['/* Local RAM-only Android init assets with CPU profiles. */']
    entries = []
    for index, (name,data) in enumerate(values.items()):
        key = 'asset_' + str(index)
        lines.append(f'static const unsigned char {key}[] = {{')
        for i in range(0,len(data),24):
            lines.append('    '+', '.join(f'0x{x:02x}' for x in data[i:i+24])+',')
        lines.append('};')
        entries.append(f'    {{"/{name}", {key}, sizeof({key}), "{sha(data)}"}},')
    lines += ['static const struct bootstrap_asset bootstrap_assets[] = {',*entries,'};']
    return ('\n'.join(lines)+'\n').encode('ascii')


def derive(files, vm_prefix=b''):
    control = BASE.read_bytes()
    require(sha(control) == HEADER, 'Unexpected launcher baseline')
    original = decode(control)
    require(VENDOR not in original and list(original)[0] == INIT and
            b'ro.product.first_api_level=30\n' in original['vendor/build.prop'], 'Wrong profile selection')
    updated = dict(original)
    updated[INIT] = vm_prefix + actions(files) + original[INIT]
    updated[VENDOR] = task_profiles(files)
    header = encode(updated)
    require(decode(header) == updated, 'Asset serialization mismatch')
    return header, updated
