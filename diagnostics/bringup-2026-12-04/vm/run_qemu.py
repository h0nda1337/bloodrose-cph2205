"""Run the isolated ARM64 guest with RAM or a pinned read-only donor image."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'reference-uefi/scripts'))
from recovery_image import Entry, pack_newc, parse_newc


KERNEL = ROOT / 'kernel-build/candidate-simpledrm-kernel-10-retry-02/Image'
KERNEL11 = ROOT / 'kernel-build/candidate-local-xattr-kernel11-01'
KERNEL12_FSVERITY = ROOT / 'kernel-build/kernel12-fsverity-local-01'
POLICY = ROOT / 'selinux-cil-audit-01/motorola14-oppo31.policy30'
KERNEL_SHA = '8086498486499c9f3b0a69e4938ca114d4f9cbbf508bf58b5cbe09954a611923'
POLICY_SHA = '5f88c4b3e8f7b1c8773dfd40e10871734a59a40e773047abe766a6836907050a'
MANAGER_PROFILES = ('manager', 'manager-ping')
ANDROID_PROFILES = {
    'android-init': {
        'system_sha': '3bd2618207afce98d90194441592f8f686885f725496ebd9f1b8b667f82bef78',
        'rc': HERE / 'android-init-lab.rc',
        'rc_sha': 'f5fb4d32a4a4cf14ff47397b787ac944e01afde3eb5614fe9d5afce1eb33fb40',
        'observation_limit': 18,
    },
    'android-coldboot': {
        'system_sha': 'c8efc9324ff1c08f37da8ca4d4b336d66062ddc0735952230127fda2676521fa',
        'rc': HERE / 'android-coldboot-lab.rc',
        'rc_sha': 'b2682f16fff29c91451c70eade67669a10cc833b56dd1cd5ed95d9d5def50cd8',
        'observation_limit': 24,
    },
    'android-services': {
        'system_sha': 'c8efc9324ff1c08f37da8ca4d4b336d66062ddc0735952230127fda2676521fa',
        'rc': HERE / 'android-services-lab.rc',
        'rc_sha': '0cd56575fd4e78ae3f13a3b67d83d39cc0fe3801a7adea47aa5be6c4f6f0d470',
        'observation_limit': 30,
    },
    'android-services-cpuset': {
        'system_sha': 'c8efc9324ff1c08f37da8ca4d4b336d66062ddc0735952230127fda2676521fa',
        'rc': HERE / 'android-services-cpuset-lab.rc',
        'rc_sha': '7329af21f937bac84c175828e2c898ca9f5283bd95316c0a19a6a79201a94cd3',
        'observation_limit': 30,
    },
    'android-apex': {
        'rc': HERE / 'android-apex-lab.rc',
        'rc_sha': '242aea192af9a08718dea91d8d0f151ccb9eef7d82187af8e7e24886612e2d3b',
        'observation_limit': 55,
    },
    'android-linkerconfig': {
        'rc': HERE / 'android-linkerconfig-lab.rc',
        'rc_sha': '18a502cd2fae305082a6a4fee2830111028e8b15ca570b44f4eed6922a1fa1ff',
        'observation_limit': 55,
    },
    'android-normal-apex': {
        'rc': HERE / 'android-normal-apex-lab.rc',
        'rc_sha': 'a4212838827f03d7dc569e2a68964a7c2913fea23d7db6308968e67263bb03a2',
        'observation_limit': 55,
    },
    'android-full-art': {
        'rc': HERE / 'android-full-art-lab.rc',
        'rc_sha': '3e94dc8e1147844cf4b251087e4f0d0149cc342915fb7c1a0d84175d6a1d3e1c',
        'observation_limit': 90,
    },
    'android-full-odsign': {
        'rc': HERE / 'android-full-odsign-lab.rc',
        'rc_sha': 'bf30f9ca3db6b19edc6221e2b468c3e7116038943bbe3d1251bc8e7ff18fd8d4',
        'observation_limit': 100,
    },
    'android-full-runtime': {
        'rc': HERE / 'android-full-runtime-lab.rc',
        'rc_sha': 'a84da2da9342fd881288c6aa193292baca18347465ffb79a8a00988b68ce2651',
        'observation_limit': 100,
    },
    'android-full-runtime-tools': {
        'rc': HERE / 'android-full-runtime-tools-lab.rc',
        'rc_sha': '182f297309470585eae4ff36e22e5563bf32ba5eddc67b016bdce5d5141843c7',
        'observation_limit': 130,
    },
    'android-full-zygote': {
        'rc': HERE / 'android-full-zygote-lab.rc',
        'rc_sha': '9f30390c2e6d7bec39933dcab4ca421bd28fbfb9020b83f36086b4b0419492a0',
        'observation_limit': 180,
    },
    'android-full-zygote-rlimit': {
        'rc': HERE / 'android-full-zygote-rlimit-lab.rc',
        'rc_sha': '6e19e08edc940f96ca318dc5fad67f556b7fa7caf3f6075ee0618e2e9cb37b0c',
        'observation_limit': 180,
    },
    'android-full-fsverity': {
        'rc': HERE / 'android-full-fsverity-lab.rc',
        'rc_sha': '1a1d6555c357c413562965a82130d61a35d3f071f82cebacd0a02868e82057d0',
        'observation_limit': 210,
    },
    'android-full-stock-binder': {
        'rc': HERE / 'android-full-stock-binder-lab.rc',
        'rc_sha': '229fedc4944e95e23fc3173b5bae642c86e34b5afd2fc911f3283612239cd5e3',
        'observation_limit': 210,
    },
    'android-full-headless': {
        'rc': HERE / 'android-full-headless-lab.rc',
        'rc_sha': '2ba474a70a8057b27cbd3b8de9444514d1bdf7b2bf1ae291454da01d24ea68a5',
        'observation_limit': 230,
    },
    'android-full-storage': {
        'rc': HERE / 'android-full-storage-lab.rc',
        'rc_sha': 'f1f709d6a7271a5d2995ad86ab54c5b44a734e1664f3df6167b837e4943027e1',
        'observation_limit': 265,
    },
    'android-full-hidl': {
        'rc': HERE / 'android-full-hidl-lab.rc',
        'rc_sha': '88b674eb4ddfd28ff0ed8614249544129d25a93c179f356da1a4481c0e5458a6',
        'observation_limit': 280,
    },
}
ANDROID_SERVICE_PROFILES = ('android-services', 'android-services-cpuset')
ODSIGN_PROFILE = 'android-full-odsign'
RUNTIME_PROFILE = 'android-full-runtime'
RUNTIME_TOOLS_PROFILE = 'android-full-runtime-tools'
ZYGOTE_PROFILE = 'android-full-zygote'
ZYGOTE_RLIMIT_PROFILE = 'android-full-zygote-rlimit'
FSVERITY_PROFILE = 'android-full-fsverity'
STOCK_BINDER_PROFILE = 'android-full-stock-binder'
HEADLESS_PROFILE = 'android-full-headless'
STORAGE_PROFILE = 'android-full-storage'
HIDL_PROFILE = 'android-full-hidl'
STORAGE_PROFILES = (STORAGE_PROFILE, HIDL_PROFILE)
HEADLESS_PROFILES = (HEADLESS_PROFILE, *STORAGE_PROFILES)
STOCK_BINDER_PROFILES = (STOCK_BINDER_PROFILE, *HEADLESS_PROFILES)
KERNEL12_PROFILES = (FSVERITY_PROFILE, *STOCK_BINDER_PROFILES)
SYSTEM_EXT_PROFILES = (ODSIGN_PROFILE, RUNTIME_PROFILE, RUNTIME_TOOLS_PROFILE, ZYGOTE_PROFILE,
                       ZYGOTE_RLIMIT_PROFILE, *KERNEL12_PROFILES)
FULL_SYSTEM_PROFILES = ('android-full-art', *SYSTEM_EXT_PROFILES)
NORMAL_APEX_PROFILES = ('android-normal-apex', *FULL_SYSTEM_PROFILES)
APEX_PROFILES = ('android-apex', 'android-linkerconfig', *NORMAL_APEX_PROFILES)
SYSTEM_PROFILES = (*MANAGER_PROFILES, *ANDROID_PROFILES)
PROFILES = ('baseline', 'transition', 'missing-policy', *SYSTEM_PROFILES)
APEX_SYSTEM = ROOT / 'system-apex-bootstrap-erofs-01/system-apex-bootstrap.erofs.img'
APEX_LINKER_SYSTEM = ROOT / 'system-apex-linker-erofs-01/system-apex-linker.erofs.img'
APEX_LINKER_CONFIG_SYSTEM = ROOT / 'system-apex-linker-config-erofs-01/system-apex-linker-config.erofs.img'
NORMAL_APEX_SYSTEM = ROOT / 'system-apex-normal-erofs-01/system-apex-normal.erofs.img'
FULL_SYSTEM = ROOT / 'erofs-vndk31-tar-03/system_a-vndk31-experimental.erofs.img'
FULL_SYSTEM_SIZE = 940756992
FULL_SYSTEM_SHA = '728e0adc6a2b10c5ab9e3d15a7c1882da4349503cecfa13fe4b2bd5109d45113'
FULL_SYSTEM_EXT = ROOT / 'donor/system_ext_a.img'
FULL_SYSTEM_EXT_SIZE = 427909120
FULL_SYSTEM_EXT_SHA = '95e1cf3958b65ebf0dd31289ce0387e465168431e68c20b0934247e4b04843fc'
RUNTIME_DEX = HERE / 'art-dex-smoke/bloodrose-runtime.dex'
RUNTIME_DEX_SHA = '2ad2948ada2e25aaae09a2a8e5b10beb260d27517713badb96ede8ba65c42704'
RUNTIME_TOOLS = HERE / 'runtime-tools-erofs-01/shell-client.erofs'
RUNTIME_TOOLS_SHA = '62f0f272db2a3895c3feb0f7637000b2991fe6f691fe4078bf416c70f4e008f0'
TARGET_VENDOR_SELINUX = ROOT / 'target/vendor-selinux'
TARGET_VENDOR_CONTEXTS = {
    'plat_sepolicy_vers.txt': 'c1be93ff1e96d84c1d4f3cffbaa3654adfe996bb2c8263733d4f6aabed72b37f',
    'vendor_file_contexts': '1a56d28bb3e15cb1775e4210938a82845bf693738da3c274f673ebdf17113b37',
    'vendor_property_contexts': '0b65f9c4c0c6f2d8e2dc7e74c51dc788770f0727c1279fc14e780cc7b8f6e2ee',
}
OPPO_PROPERTIES = ROOT / 'target/vendor-props-f72-read-01/verification.json'
MOTOROLA_PRODUCT = ROOT / 'donor-metadata/product_a/product_a/etc/build.prop'
APEX_VENDOR_PROPS = HERE / 'android-apex-vendor.prop'
APEX_PRODUCT_PROPS = HERE / 'android-apex-product.prop'


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(path):
    with path.open('rb') as data:
        return hashlib.file_digest(data, 'sha256').hexdigest()


def save_json(path, object_to_save):
    with path.open('x', encoding='utf-8', newline='\n') as output:
        json.dump(object_to_save, output, indent=2)
        output.write('\n')


def prop_values(path):
    lines = path.read_text(encoding='utf-8').splitlines()
    return dict(line.split('=', 1) for line in lines if '=' in line and not line.lstrip().startswith('#'))


def apex_trial_properties():
    require(digest(OPPO_PROPERTIES) == '7caa76fc86c8fc08dd51bd0b76410b22efc52c5ff55bb9e8429ebb290dc1d7a7',
            'Oppo property capture changed')
    require(digest(MOTOROLA_PRODUCT) == 'c18f386de92771d8582078e3af722755f332b8053efb3b405a29211335fea7ee',
            'Motorola product properties changed')
    target = json.loads(OPPO_PROPERTIES.read_bytes())['selected_live_values']
    donor = prop_values(MOTOROLA_PRODUCT)
    require(prop_values(APEX_VENDOR_PROPS) == target, 'VM vendor selectors must match the observed Oppo values')
    key = 'ro.product.vndk.version'
    require(prop_values(APEX_PRODUCT_PROPS) == {key: donor[key]}, 'VM product selector must match the Motorola value')
    return (('vendor/build.prop', APEX_VENDOR_PROPS), ('product/etc/build.prop', APEX_PRODUCT_PROPS))


def target_vendor_contexts():
    for name, expected in TARGET_VENDOR_CONTEXTS.items():
        path = TARGET_VENDOR_SELINUX / name
        require(digest(path) == expected, 'Changed captured Oppo SELinux metadata')
        yield f'vendor/etc/selinux/{name}', path


def initrd(profile, output, binary, system, client):
    payload = binary.read_bytes()
    require(payload[:6] == b'\x7fELF\x02\x01' and payload[18:20] == b'\xb7\x00' and 0 < len(payload) < 2**20,
            'Expected the compiled AArch64 guest init')
    require(digest(POLICY) == POLICY_SHA and POLICY.stat().st_size == 1222836, 'Mixed policy changed')
    entries = []

    def add(name, mode, data=b'', major=0, minor=0):
        count = 2 if stat.S_ISDIR(mode) else 1
        fields = (len(entries) + 1, mode, 0, 0, count, 0, len(data), 0, 0, major, minor, len(name) + 1, 0)
        entries.append(Entry(name, fields, data))

    for directory in ('dev', 'proc', 'sys'):
        add(directory, stat.S_IFDIR | 0o755)
    add('dev/console', stat.S_IFCHR | 0o600, major=5, minor=1)
    add('dev/kmsg', stat.S_IFCHR | 0o600, major=1, minor=11)
    add('dev/ttyAMA0', stat.S_IFCHR | 0o600, major=204, minor=64)
    add('init', stat.S_IFREG | 0o755, payload)
    if profile != 'missing-policy':
        add('policy.bin', stat.S_IFREG | 0o400, POLICY.read_bytes())
    if profile in SYSTEM_PROFILES:
        for directory in ('system', 'linkerconfig'):
            add(directory, stat.S_IFDIR | 0o755)
    if profile in FULL_SYSTEM_PROFILES:
        add('system-disk', stat.S_IFDIR | 0o755)
        normal = ANDROID_PROFILES['android-normal-apex']
        require(digest(normal['rc']) == normal['rc_sha'], 'Normal APEX RC changed')
    elif profile in SYSTEM_PROFILES:
        add('dev/loop0', stat.S_IFBLK | 0o600, major=7, minor=0)
        add('system-sm.erofs', stat.S_IFREG | 0o400, system.read_bytes())
    if profile in (*MANAGER_PROFILES, *ANDROID_SERVICE_PROFILES, *NORMAL_APEX_PROFILES):
        add('binderlab', stat.S_IFDIR | 0o755)
    if profile in ANDROID_PROFILES:
        for directory in ('bloodrose', 'data', 'vendor', 'odm', 'system_ext', 'product', 'apex', 'mnt'):
            add(directory, stat.S_IFDIR | 0o755)
        add('etc', stat.S_IFLNK | 0o777, b'/system/etc')
        config = ANDROID_PROFILES[profile]
        require(digest(config['rc']) == config['rc_sha'], 'Android init lab RC changed')
        add('bloodrose/init.rc', stat.S_IFREG | 0o444, config['rc'].read_bytes())
    if profile in APEX_PROFILES:
        add('product/etc', stat.S_IFDIR | 0o755)
        for name, source in apex_trial_properties():
            add(name, stat.S_IFREG | 0o444, source.read_bytes())
    if profile in NORMAL_APEX_PROFILES:
        add('metadata', stat.S_IFDIR | 0o755)
    if profile in FULL_SYSTEM_PROFILES:
        add('bloodrose/normal-apex.rc', stat.S_IFREG | 0o444, normal['rc'].read_bytes())
        add('vendor/etc', stat.S_IFDIR | 0o755)
        add('vendor/etc/selinux', stat.S_IFDIR | 0o755)
        for name, path in target_vendor_contexts():
            add(name, stat.S_IFREG | 0o444, path.read_bytes())
    if profile in (ZYGOTE_RLIMIT_PROFILE, *KERNEL12_PROFILES):
        zygote = ANDROID_PROFILES[ZYGOTE_PROFILE]
        require(digest(zygote['rc']) == zygote['rc_sha'], 'Zygote RC changed')
        add('bloodrose/zygote.rc', stat.S_IFREG | 0o444, zygote['rc'].read_bytes())
    if profile in KERNEL12_PROFILES:
        rlimit = ANDROID_PROFILES[ZYGOTE_RLIMIT_PROFILE]
        require(digest(rlimit['rc']) == rlimit['rc_sha'], 'Zygote rlimit RC changed')
        add('bloodrose/zygote-rlimit.rc', stat.S_IFREG | 0o444, rlimit['rc'].read_bytes())
    if profile in STOCK_BINDER_PROFILES:
        fsverity = ANDROID_PROFILES[FSVERITY_PROFILE]
        require(digest(fsverity['rc']) == fsverity['rc_sha'], 'fs-verity RC changed')
        add('bloodrose/fsverity.rc', stat.S_IFREG | 0o444, fsverity['rc'].read_bytes())
    if profile in HEADLESS_PROFILES:
        stock_binder = ANDROID_PROFILES[STOCK_BINDER_PROFILE]
        require(digest(stock_binder['rc']) == stock_binder['rc_sha'], 'Stock Binder RC changed')
        add('bloodrose/stock-binder.rc', stat.S_IFREG | 0o444, stock_binder['rc'].read_bytes())
    if profile in STORAGE_PROFILES:
        headless = ANDROID_PROFILES[HEADLESS_PROFILE]
        require(digest(headless['rc']) == headless['rc_sha'], 'Headless RC changed')
        add('bloodrose/headless.rc', stat.S_IFREG | 0o444, headless['rc'].read_bytes())
        add('storage', stat.S_IFDIR | 0o755)
    if profile == HIDL_PROFILE:
        storage = ANDROID_PROFILES[STORAGE_PROFILE]
        require(digest(storage['rc']) == storage['rc_sha'], 'Storage RC changed')
        add('bloodrose/storage.rc', stat.S_IFREG | 0o444, storage['rc'].read_bytes())
        hidl = HERE / 'hidl-manager-lab-v1.rc'
        require(digest(hidl) == '2334163b031e075410d2d12c9970248d0165b2dee7115e7287354b824b436410',
                'HIDL manager RC changed')
        add('bloodrose/hidl.rc', stat.S_IFREG | 0o444, hidl.read_bytes())
    if profile == RUNTIME_PROFILE:
        require(digest(RUNTIME_DEX) == RUNTIME_DEX_SHA, 'The ART bytecode fixture changed')
        add('bloodrose/bloodrose-runtime.dex', stat.S_IFREG | 0o444, RUNTIME_DEX.read_bytes())
    if profile in ('manager-ping', RUNTIME_TOOLS_PROFILE):
        add('guest-tools', stat.S_IFDIR | 0o755)
        add('dev/loop1', stat.S_IFBLK | 0o600, major=7, minor=1)
        add('client-sm.erofs', stat.S_IFREG | 0o400, client.read_bytes())
    raw = pack_newc(entries)
    require(parse_newc(raw) == entries, 'Round trip of the guest initramfs failed')
    with output.open('xb') as out:
        out.write(gzip.compress(raw, mtime=0))
    return [row.name for row in entries]


def request_qmp_quit(link):
    try:
        link.sendall(b'{"execute":"quit","id":"bounded-capture"}\n')
    except OSError:
        pass


def verify_qmp_readonly_disks(link, incoming, messages, expected):
    link.sendall(b'{"execute":"query-named-block-nodes","id":"verify-readonly-donor"}\n')
    while len(messages) < 128:
        reply = json.loads(incoming.readline(65536))
        messages.append(reply)
        require('error' not in reply, 'QEMU rejected donor disk verification')
        if reply.get('id') == 'verify-readonly-donor':
            nodes = {row['node-name']: row.get('ro') for row in reply['return']}
            require(nodes == expected, 'Unexpected guest block device or writable donor image')
            return
    raise ValueError('Missing QEMU donor block verification')


def qmp_run(command, address, transcript, diagnostic, observation_limit, readonly_disks):
    messages = []
    with transcript.open('xb') as stdout, diagnostic.open('xb') as stderr:
        with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr) as vm:
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as link:
                    until = time.monotonic() + 8
                    while True:
                        try:
                            link.connect(str(address))
                            break
                        except (FileNotFoundError, ConnectionRefusedError):
                            if vm.poll() is not None or time.monotonic() >= until:
                                raise RuntimeError('QEMU exited before the private monitor became available')
                            time.sleep(0.05)
                    link.settimeout(30 if observation_limit is None else observation_limit + 5)
                    with link.makefile('rb') as incoming:
                        greeting = json.loads(incoming.readline(65536))
                        require('QMP' in greeting, 'Unexpected QMP greeting')
                        messages.append(greeting)
                        link.sendall(b'{"execute":"qmp_capabilities","id":"capabilities"}\n')
                        if readonly_disks:
                            verify_qmp_readonly_disks(link, incoming, messages, readonly_disks)
                        link.sendall(b'{"execute":"cont","id":"boot"}\n')
                        timer = None
                        if observation_limit is not None:
                            timer = threading.Timer(observation_limit, request_qmp_quit, args=(link,))
                            timer.start()
                        try:
                            while len(messages) < 128:
                                data = incoming.readline(65536)
                                if not data:
                                    break
                                message = json.loads(data)
                                messages.append(message)
                                require('error' not in message, 'QEMU monitor rejected an operation')
                                if message.get('event') == 'SHUTDOWN':
                                    break
                        finally:
                            if timer is not None:
                                timer.cancel()
                                timer.join()
                return vm.wait(timeout=5), messages
            except BaseException:
                if vm.poll() is None:
                    vm.kill()
                    vm.wait(timeout=5)
                raise


def selected_kernel(build):
    if build == 10:
        require(digest(KERNEL) == KERNEL_SHA, 'Verified #10 kernel hash differs')
        return KERNEL, KERNEL_SHA
    if build == 12:
        verification = KERNEL12_FSVERITY / 'verification.json'
        require(digest(verification) == '8e9b116d0ecd32d5105c91e3cdc03488e724083e56204eb58b75ba3d8953cee3',
                'Kernel #12 fs-verity proof changed')
        report = json.loads(verification.read_bytes())
        kernel = KERNEL12_FSVERITY / 'Image'
        kernel_sha = report['files']['Image']['sha256']
        require(report['config_symbol_delta'] == {'FS_VERITY_BUILTIN_SIGNATURES': ['n', 'y']}
                and digest(kernel) == kernel_sha, 'Verified fs-verity #12 kernel required')
        return kernel, kernel_sha
    report = json.loads((KERNEL11 / 'verification.json').read_bytes())
    kernel, config = KERNEL11 / 'Image', KERNEL11 / 'candidate.config'
    require(report['kernel_build'] == 11 and report['source_tree'] == '33cfe67a37fee98da211a6e4c0ee45464ffdd37a'
            and report['normalized_changes']['TMPFS_XATTR'] == ['n', 'y'] and report['embedded_config_verified']
            and digest(kernel) == report['image_sha256'] and digest(config) == report['normalized_config_sha256'],
            'Kernel #11 verified artifacts required')
    return kernel, report['image_sha256']


def run(profile, destination, kernel_build, system, system_sha, client, client_sha, cpu):
    require(sys.platform.startswith('linux'), 'Run the virtual guest in Linux WSL')
    require((kernel_build == 12) == (profile in KERNEL12_PROFILES), 'Use #12 only in the dedicated fs-verity guest')
    kernel, kernel_sha = selected_kernel(kernel_build)
    android = ANDROID_PROFILES.get(profile)
    full_disk = profile in FULL_SYSTEM_PROFILES
    system_limit_mib = 192 if profile in APEX_PROFILES else 64
    binary = HERE / ('qemu-init-manager' if profile in SYSTEM_PROFILES else 'qemu-init')
    if profile in KERNEL12_PROFILES:
        binary = HERE / 'qemu-init-manager-fsverity'
    if full_disk:
        require(kernel_build in (11, 12) and system and system.resolve() == FULL_SYSTEM
                and system.stat().st_size == FULL_SYSTEM_SIZE and system_sha == FULL_SYSTEM_SHA
                and digest(system) == FULL_SYSTEM_SHA, 'The VM needs the verified full Motorola system with Oppo VNDK31')
    elif profile in SYSTEM_PROFILES:
        require(kernel_build == 11 and system and system.resolve().is_relative_to(ROOT)
                and 0 < system.stat().st_size <= system_limit_mib * 1024**2 and digest(system) == system_sha,
                'This profile needs kernel #11 and an exact project-local EROFS volume')
    else:
        require(system is None and system_sha is None, 'These profiles use the initramfs only')
    if profile in SYSTEM_EXT_PROFILES:
        require(FULL_SYSTEM_EXT.stat().st_size == FULL_SYSTEM_EXT_SIZE
                and digest(FULL_SYSTEM_EXT) == FULL_SYSTEM_EXT_SHA, 'The VM needs the exact Motorola system_ext')
    if profile in APEX_PROFILES and not full_disk:
        accepted_systems = (APEX_SYSTEM,)
        if profile == 'android-linkerconfig':
            accepted_systems += (APEX_LINKER_SYSTEM, APEX_LINKER_CONFIG_SYSTEM)
        elif profile == 'android-normal-apex':
            accepted_systems = (NORMAL_APEX_SYSTEM,)
        require(system.resolve() in accepted_systems, 'APEX bootstrap needs the verified mixed stock volume')
        stock = json.loads((system.resolve().parent / 'verification.json').read_bytes())
        require(system_sha == stock['image']['sha256'], 'APEX bootstrap volume changed after verification')
    elif android and not full_disk:
        require(system_sha == android['system_sha'], 'Android init needs the verified stock EROFS fixture')
    if profile == RUNTIME_TOOLS_PROFILE:
        require(client and client.resolve() == RUNTIME_TOOLS and client_sha == RUNTIME_TOOLS_SHA
                and digest(client) == RUNTIME_TOOLS_SHA, 'The runtime-tools EROFS fixture is required')
    elif profile == 'manager-ping':
        require(client and client.resolve().is_relative_to(HERE) and 0 < client.stat().st_size <= 4 * 1024**2
                and digest(client) == client_sha, 'A verified VM client EROFS fixture is required')
    else:
        require(client is None and client_sha is None, 'Unexpected client volume')
    dest = destination.resolve()
    require(dest.is_relative_to(HERE) and not dest.exists(), 'Use a fresh local lab output directory')
    dest.mkdir()
    initramfs = dest / 'initramfs-vm-only.cpio.gz'
    inventory = initrd(profile, initramfs, binary, system, client)
    serial, error = dest / 'guest-console.log', dest / 'qemu.stderr'
    boot_profile = profile
    if profile in ANDROID_SERVICE_PROFILES:
        boot_profile = 'android-services'
    elif profile == 'android-coldboot':
        boot_profile = 'android-init'
    elif profile in ('android-apex', 'android-linkerconfig'):
        boot_profile = 'android-apex'
    elif profile in (RUNTIME_PROFILE, ZYGOTE_PROFILE, ZYGOTE_RLIMIT_PROFILE):
        boot_profile = ODSIGN_PROFILE
    elif profile in STOCK_BINDER_PROFILES:
        boot_profile = FSVERITY_PROFILE
    cmdline = (f'rdinit=/init earlycon=pl011,mmio32,0x09000000 console=ttyAMA0,115200 '
               f'panic=2 enforcing=1 bloodrose.vm={boot_profile}')
    observation_limit = None
    if android:
        cmdline += ' loglevel=7 androidboot.init_rc=/bloodrose/init.rc androidboot.hardware=bloodrose_virt'
        cmdline += ' audit=1 printk.devkmsg=on tp_printk trace_event=signal:signal_generate,signal:signal_deliver'
        if profile in (ZYGOTE_RLIMIT_PROFILE, *KERNEL12_PROFILES):
            cmdline += ',sched:sched_process_exec'
        if profile in HEADLESS_PROFILES:
            cmdline += ',task:task_rename'
        if profile in KERNEL12_PROFILES:
            cmdline += ' kprobe_event=r:fsverity_lock_ret,keyctl_restrict_keyring,ret=$retval:s64,task=$comm:string'
        if profile == HIDL_PROFILE:
            cmdline += ';r:hidl_ctx_mgr,binder_ioctl_set_ctx_mgr,ret=$retval:s64,task=$comm:string'
        observation_limit = android['observation_limit']
    else:
        cmdline += ' loglevel=6'
    with tempfile.TemporaryDirectory(prefix='br-vm-') as scratch:
        address = Path(scratch) / 'qmp.sock'
        if full_disk:
            memory = '2048M'
        else:
            memory = '1280M' if profile in APEX_PROFILES else '768M'
        arguments = ['/usr/bin/qemu-system-aarch64', '-S', '-machine', 'virt-8.2,gic-version=3', '-cpu', cpu,
                     '-smp', '2', '-m', memory, '-nodefaults', '-display', 'none', '-serial', 'stdio', '-monitor', 'none',
                     '-nic', 'none', '-no-reboot', '-qmp', f'unix:{address},server=on,wait=off',
                     '-kernel', str(kernel), '-initrd', str(initramfs), '-append', cmdline]
        stock_images = []
        if full_disk:
            arguments += ['-device', 'nvme,id=br-controller,serial=BloodRoseSystem']
            stock_images.append((FULL_SYSTEM, 'br-file', 'br-system', FULL_SYSTEM_SHA))
        if profile in SYSTEM_EXT_PROFILES:
            stock_images.append((FULL_SYSTEM_EXT, 'br-ext-file', 'br-system-ext', FULL_SYSTEM_EXT_SHA))
        readonly_nodes = {}
        for namespace, (path, file_node, raw_node, _) in enumerate(stock_images, 1):
            donor_file = json.dumps({'driver': 'file', 'filename': str(path), 'node-name': file_node,
                                     'read-only': True})
            donor_disk = json.dumps({'driver': 'raw', 'file': file_node, 'node-name': raw_node,
                                     'read-only': True})
            readonly_nodes.update({file_node: True, raw_node: True})
            arguments += ['-blockdev', donor_file, '-blockdev', donor_disk, '-device',
                          f'nvme-ns,bus=br-controller,drive={raw_node},nsid={namespace}']
        code, events = qmp_run(arguments, address, serial, error, observation_limit, readonly_nodes)
    log = serial.read_text(encoding='utf-8', errors='replace')
    terminal = [row['data'] for row in events if row.get('event') == 'SHUTDOWN']
    version = subprocess.check_output([arguments[0], '--version'], text=True).splitlines()[0]
    summary = {'profile': profile, 'kernel_build': kernel_build, 'kernel_sha256': kernel_sha,
               'policy_sha256': POLICY_SHA if 'policy.bin' in inventory else None, 'system_fixture_sha256': system_sha,
               'client_fixture_sha256': client_sha,
               'rc_fixture_sha256': android['rc_sha'] if android else None,
               'vm_property_fixtures': ({name: digest(path) for name, path in apex_trial_properties()}
                                        if profile in APEX_PROFILES else {}),
               'initrd_sha256': digest(initramfs), 'guest_init_sha256': digest(binary), 'initramfs_entries': inventory,
               'qemu_version': version, 'machine': 'virt-8.2', 'cpu': cpu, 'exit_code': code, 'qmp_terminal': terminal,
               'host_observation_limit_seconds': observation_limit,
               'kernel_command_line': cmdline,
               'guest_log_sha256': digest(serial), 'boot_banner_lines': [line for line in log.splitlines() if 'Linux version 6.6.89-cph2205-lab-' in line],
               'guest_markers': list(dict.fromkeys(line.split('BLOODROSE_VM ', 1)[1] for line in log.splitlines() if 'BLOODROSE_VM ' in line)),
               'virtual_readonly_stock_images': {path.name: checksum for path, _, _, checksum in stock_images},
               'target_vendor_selinux_files': ({name: digest(path) for name, path in target_vendor_contexts()}
                                               if full_disk else {}),
               'runtime_dex_sha256': RUNTIME_DEX_SHA if profile in (RUNTIME_PROFILE, RUNTIME_TOOLS_PROFILE) else None,
               'host_block_device_passthrough': False, 'guest_network_enabled': False,
               'physical_oppo_operated': False}
    if not full_disk:
        summary['guest_network_disks_and_device_passthrough'] = False
    save_json(dest / 'qmp-events.json', events)
    save_json(dest / 'receipt.json', summary)
    print(json.dumps(summary, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('profile', choices=PROFILES)
    parser.add_argument('output', type=Path)
    parser.add_argument('--kernel-build', type=int, choices=(10, 11, 12), default=10)
    parser.add_argument('--system', type=Path)
    parser.add_argument('--system-sha')
    parser.add_argument('--client', type=Path)
    parser.add_argument('--client-sha')
    parser.add_argument('--cpu', choices=('cortex-a57', 'cortex-a55', 'cortex-a76', 'max'), default='cortex-a57')
    args = parser.parse_args()
    run(args.profile, args.output, args.kernel_build, args.system, args.system_sha, args.client, args.client_sha, args.cpu)


if __name__ == '__main__':
    main()
