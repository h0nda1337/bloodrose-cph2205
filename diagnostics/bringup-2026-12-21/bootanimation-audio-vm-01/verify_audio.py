"""Check the donor audio selector, VM comparison and diskless visual-only diagnostic."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RAM = ROOT / 'recovery-volume-bundle-01/handoff/ram14'
sys.path.insert(0, str(ROOT / 'system-apexd-erofs-01'))
from build_system_apexd import erofs_mount

VM15 = RAM / 'candidate-15-motorola-health'
VM16 = RAM / 'candidate-16-full-product-loader-02'
VM17 = RAM / 'candidate-17-ram-installd'
VM18 = RAM / 'candidate-18-full-product-visual'
SOUND = 'persist.sys.bootanim.play_sound'


def sha(value):
    return hashlib.sha256(value).hexdigest()


def audit_code(path, expected, start, end, needles):
    data = path.read_bytes()
    assert sha(data) == expected
    text = subprocess.check_output(['aarch64-linux-gnu-objdump', '-dC', f'--start-address={start}',
                                    f'--stop-address={end}', path], text=True)
    for needle in needles:
        assert re.search(needle, text), needle
    return data


def asset(candidate, name):
    text = (candidate / 'source/handoff/bootstrap_assets.generated.h').read_text()
    ident = re.search(r'\{"/' + re.escape(name) + r'", (asset_\d+),', text)[1]
    body = re.search(r'unsigned char ' + ident + r'\[\] = \{(.*?)\};', text, re.S)[1]
    value = bytes(int(v, 16) for v in re.findall(r'0x[\da-f]{2}', body))
    manifest = json.loads((candidate / 'prepared.json').read_text())['assets'][name]
    assert sha(value) == manifest['sha256'] and len(value) == manifest['bytes']
    return value


def check_run():
    control = (VM17 / 'guest-console.log').read_text(errors='replace')
    log = (VM18 / 'guest-console.log').read_bytes()
    text = log.decode(errors='replace')
    done = json.loads((VM18 / 'run.json').read_text())
    assert done['console_sha256'] == sha(log)
    assert done['passed'] and done['qemu_exit_code'] == 0 and not done['attached_block_drives']
    rgb = done['rgb_verification']
    assert rgb['passed'] and rgb['exact_distinct_movie_frames'] >= 3
    assert 'processing action (ro.boot.hardware=bloodrose_virt && early-init)' in text
    assert 'mSoundFileName string is /product/media/bootsound.mp3' in control and 'soundplay called' in control
    assert "Service media.audio_flinger didn't start" in control and 'BootAnimationShownTiming' not in control
    assert 'mSoundFileName string is /product/media/bootsound.mp3' in text
    assert 'soundplay called' not in text and "Service media.audio_flinger didn't start" not in text
    assert 'BootAnimationShownTiming' in text and 'folder0 pictures count is 61' in text
    return {'vm17_audio_waits': control.count("Service media.audio_flinger didn't start"),
            'vm17_shown': False, 'vm18_audio_waits': 0, 'vm18_mp3_discovered': True, 'vm18_shown': True,
            'vm18_exact_different_frames': rgb['exact_distinct_movie_frames'], 'palette': rgb['bootanimation_palette'],
            'vm18_android_boot_complete': done['framework_probe']['boot_completed_observed'],
            'console_sha256': sha(log), 'run_sha256': sha((VM18 / 'run.json').read_bytes())}


def main():
    assert __debug__
    with erofs_mount(ROOT / 'donor/system_ext_a.img') as ext:
        path = ext / 'lib64/libunisocbootanimation.so'
        plugin = audit_code(path, '6db6b21977ec9f23677b5b1987254bf0500cc80d128eef594f1338f93905b0a7',
                            0x100d0, 0x10690, [
                                r'105cc:.*adr\s+x0, 2184', r'105d4:.*mov\s+w1, #0x1',
                                r'105dc:.*property_get_bool@plt', r'105e4:.*b.eq\s+10664',
                                r'10664:.*mov\s+w0, wzr', r'101e0:.*MediaPlayer::MediaPlayer\(',
                                r'10364:.*MediaPlayer::setDataSource\(', r'1037c:.*MediaPlayer::prepare\(',
                                r'103a8:.*MediaPlayer::start\('])
        assert plugin[0x2184:0x21a4] == (SOUND + '\0').encode()
    with erofs_mount(ROOT / 'donor/system_a.img') as system:
        lib = system / 'system/lib64'
        boot = audit_code(lib / 'libbootanimation.so', 'b406031576b8be9ee5fab5c7bb7b3c44b5a9f23bcab012bb614bc0eb4f57b9d9',
                          0x15740, 0x157b4, [r'1576c:.*\[x8, #32\]', r'15770:.*blr\s+x8',
                                             r'15774:.*cbz\s+w0, 157a4', r'1579c:.*\[x8, #16\]',
                                             r'157a0:.*blr\s+x8', r'157b0:.*strchr@plt'])
        media = audit_code(lib / 'libmedia.so', '888bd86ae15cc5da9a721e07c0087a92c51ee22e798f66fe280e88a9cc746563',
                           0x49820, 0x49a10, [r'499f4:.*AudioSystem::newAudioUniqueId\(',
                                                r'49a0c:.*AudioSystem::acquireAudioSessionId\('])
        client = (lib / 'libaudioclient.so').read_bytes()
        assert sha(client) == '8b5be212a40a8cf660b8ae31e755b85e37599949ffa81b1400793dfd83733c15'
        assert b'media.audio_flinger\0' in client and b'media.player\0' in media
        assert b'service audioserver /system/bin/audioserver' in (system / 'system/etc/init/audioserver.rc').read_bytes()
        assert b'service media /system/bin/mediaserver' in (system / 'system/etc/init/mediaserver.rc').read_bytes()
    with erofs_mount(ROOT / 'donor/product_a.img') as product:
        mp3 = sha((product / 'media/bootsound.mp3').read_bytes())
        movie = sha((product / 'media/bootanimation.zip').read_bytes())
        assert mp3 == 'ccdb5f11131dca5747b7aa8b503740d85e34291872a9bc054ec8bd3cdde36dcc'
        assert movie == 'c2a20030b785594d00f418c8f997029b4989c622a6372bae367209644c63d085'
    previous = (VM15 / 'guest-console.log').read_text(errors='replace')
    current = (VM16 / 'guest-console.log').read_text(errors='replace')
    assert 'no bootanimation sound resource' in previous and 'BootAnimationShownTiming' in previous
    assert 'BootAnimationShownTiming' not in current
    assert 'mSoundFileName string is /product/media/bootsound.mp3' in current
    pid = re.search(r'\s+(\d+)\s+\d+ D BootAnimation: soundplay called', current)[1]
    flinger = re.findall(r'\s+' + pid + r'\s+' + pid + r" W ServiceManagerCppClient: Service media\.audio_flinger didn't start", current)
    assert len(flinger) == 5 and 'service audioserver not found' in current
    old = json.loads((VM17 / 'prepared.json').read_text())
    new = json.loads((VM18 / 'prepared.json').read_text())
    exceptions = {'elf_sha256', 'elf_bytes', 'assets', 'silent_boot_diagnostic', 'silent_boot_diagnostic_rc_sha256'}
    assert {k:v for k,v in new.items() if k not in exceptions} == {k:v for k,v in old.items() if k not in exceptions}
    assert old['assets'].keys() == new['assets'].keys()
    assert [k for k in old['assets'] if old['assets'][k] != new['assets'][k]] == ['bloodrose/init.rc']
    option = (HERE / 'vm-visual-only.rc').read_bytes()
    assert new['silent_boot_diagnostic'] is True and new['silent_boot_diagnostic_rc_sha256'] == sha(option)
    assert b'on early-init && property:ro.boot.hardware=bloodrose_virt\n' in option
    assert b'    setprop persist.sys.bootanim.play_sound false\n' in option
    assert asset(VM18, 'bloodrose/init.rc') == option + b'\n' + asset(VM17, 'bloodrose/init.rc')
    assert option in (VM18 / 'runtime-init').read_bytes() and option not in (VM17 / 'runtime-init').read_bytes()
    assert 'androidboot.hardware=bloodrose_virt' in current
    result = {'verified_offline': True, 'plugin_elf': sha(plugin), 'libbootanimation': sha(boot),
              'libmedia': sha(media), 'libaudioclient': sha(client), 'zip': movie, 'mp3': mp3,
              'vm16_animation_pid': pid, 'vm16_missing_flinger_same_main_thread': len(flinger),
              'property': SOUND, 'default': True, 'vm18_value': False,
              'vm17_vs_vm18_changed_android_assets': ['bloodrose/init.rc'], 'selector_rc': sha(option),
              'system_volume_and_all_other_volumes_identical': new['volumes'] == old['volumes'],
              'vm_guard': 'ro.boot.hardware=bloodrose_virt', 'ram_only': True}
    (HERE / 'verification.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
    if (VM18 / 'run.json').is_file():
        runtime = check_run()
        (HERE / 'runtime.json').write_text(json.dumps(runtime, indent=2) + '\n')
        print(json.dumps(runtime, indent=2))


if __name__ == '__main__':
    main()
