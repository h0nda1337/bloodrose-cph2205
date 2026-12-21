"""Generate the fixed-contract PID 1 from the previously verified recovery receiver."""

from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess

from volumes import ROOT, VOLUMES, bundle_digest, pins_header


HERE = Path(__file__).resolve().parent
BASE = ROOT / 'probe-source-v4-kernel9-ram-system01'
BASE_HASH = '03177e271af35b37c9db3993d7696c787a797b00af69e90ff771ea77e37a4f38'
SHA_HASH = '45ebc2b6496e6f563a77e6c0c6ba383c803020052a2ef7185ccfa08300a1e5b8'
ZIG = ROOT / 'tools/zig/zig-x86_64-windows-0.17.1/zig.exe'

IDENTITY = '''#include "ram_volumes.h"

static int exact_dt_string(const char *path, const char *expected)
{
    char bytes[128];
    struct statfs fs;
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return 0;
    ssize_t count = fstatfs(fd, &fs) == 0 && fs.f_type == SYSFS_MAGIC ?
                    read(fd, bytes, sizeof(bytes)) : -1;
    close(fd);
    return count == (ssize_t)strlen(expected) + 1 && !memcmp(bytes, expected, (size_t)count);
}

static int physical_identity(void)
{
    struct utsname kernel;
    const char prefix[] = "6.6.89-cph2205-lab-";
    return !uname(&kernel) && !strcmp(kernel.machine, "aarch64") &&
           !strncmp(kernel.release, prefix, sizeof(prefix) - 1) &&
           exact_dt_string("/sys/firmware/devicetree/base/compatible", "mediatek,MT6779") &&
           exact_dt_string("/sys/firmware/devicetree/base/model", "MT6779V/CV");
}'''


def pinned(path, expected):
    data = path.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise RuntimeError(f'Previously verified source changed: {path}')
    return data


def derive(data):
    source = data.decode('utf-8')
    edits = (
        (' * No block device is opened and no persistent partition is mounted or written.',
         ' * Opens private loop devices on verified RAM backing. No physical partition is opened.'),
        ('session_deadline_seconds_from_pid1_start=120', 'session_deadline_seconds_from_pid1_start=240'),
        ('#include "ram_erofs.h"', IDENTITY),
        ('    int erofs_attempted = 0;\n', ''),
        ('    int fd = -1, i, return_bootloader = 0;', '    int fd = -1, i;'),
        ('    lab_deadline += 120000;', '    lab_deadline += 240000;'),
        ('    mount("tmpfs", "/tmp", "tmpfs", MS_NOSUID | MS_NODEV, "size=1060m,mode=0700");',
         '    if (mount("tmpfs", "/tmp", "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC,\n'
         '              "size=16m,mode=0700,noswap"))\n        goto return_android;'),
        ('    host_preflight_valid = load_host_preflight();\n    if (!phase_guard())',
         '    host_preflight_valid = load_host_preflight();\n    if (!phase_guard() || !physical_identity())'),
        ('''            else if (!strcmp(command, "EROFS") && !erofs_attempted && phase_guard()) {
                erofs_attempted = 1;
                if (erofs_trial(fd))
                    break;
            }''', '''            else if (!strcmp(command, "EROVOLUMES") && phase_guard()) {
                volume_trial(fd, deadline, phase_guard);
                lab_pause(500);
                break;
            }'''),
        ('''            else if (!strcmp(command, "BOOTLOADER") && phase_guard()) {
                return_bootloader = 1;
                break;
            }
''', ''),
        ('''    sync();
    /* Linux restart2 API with one fixed mode string; no partition/BCB writes.
     * The syscall is documented in this OPPO kernel's kernel/reboot.c.
     * Actual return to bootloader from this diagnostic remains unverified.
     * If the syscall returns rather than restarting, retain the normal fallback.
     */
    if (return_bootloader)
        syscall(SYS_reboot, LINUX_REBOOT_MAGIC1, LINUX_REBOOT_MAGIC2,
                LINUX_REBOOT_CMD_RESTART2, "bootloader");
''', ''),
    )
    for old, replacement in edits:
        if source.count(old) != 1:
            raise RuntimeError(f'Pinned source edit did not match exactly once: {old!r}')
        source = source.replace(old, replacement)
    return source.encode('utf-8')


def build():
    generated = HERE / 'local-build-01'
    generated.mkdir(exist_ok=True)
    source = generated / 'capture_init.c'
    source.write_bytes(derive(pinned(BASE / 'capture_init.c', BASE_HASH)))
    (generated / 'sha256.h').write_bytes(pinned(BASE / 'sha256.h', SHA_HASH))
    (generated / 'volume_pins.h').write_text(pins_header(VOLUMES), encoding='ascii', newline='\n')
    binary = generated / 'bloodrose-volume-init'
    compiler = str(ZIG if ZIG.is_file() else shutil.which('zig'))
    flags = ['cc', '-target', 'aarch64-linux-musl', '-mcpu=generic', '-std=c11', '-Wall', '-Wextra',
             '-Werror', '-O2', '-static']
    subprocess.run([compiler, *flags, '-I', str(HERE), '-I', str(generated), str(source), '-o', str(binary)],
                   check=True)
    report = {
        'binary': binary.name,
        'target': 'aarch64-linux-musl static PID1',
        'compiler': subprocess.check_output([compiler, 'version'], text=True).strip(),
        'flags': flags,
        'base_capture_init_sha256': BASE_HASH,
        'sha256_implementation_sha256': SHA_HASH,
        'bundle_digest': bundle_digest(VOLUMES),
        'bundle_bytes': sum(v.size for v in VOLUMES),
        'sha256': {path.name: sha256(path.read_bytes()).hexdigest() for path in
                   (binary, source, HERE / 'ram_volumes.h', generated / 'volume_pins.h')},
    }
    (generated / 'build.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(binary)


if __name__ == '__main__':
    build()
