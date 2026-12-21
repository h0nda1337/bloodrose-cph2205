"""Generate a private #21 diagnostic variant in memory. No kernel build."""
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / 'kernel-build/kernel21-display-movie-01'
DRIVER_PIN = '980f8c77c981afd6cd172edc6cef2cc76a7b7340ffaaa773d9c28a03a68f816a'
CONFIG_PIN = '724f56e7356618243131b452838ac23d96eebfb2e31f4cf2ec00a3f9ef27c15f'


def once(code, old, new):
    if code.count(old) != 1:
        raise ValueError('Diagnostic source anchor changed: ' + old)
    return code.replace(old, new)


def kernel():
    raw = (BASE / 'simpledrm.c').read_bytes()
    config = (BASE / 'candidate.config').read_bytes()
    if sha256(raw).hexdigest() != DRIVER_PIN or sha256(config).hexdigest() != CONFIG_PIN:
        raise ValueError('Unknown driver or configuration')
    if not {b'CONFIG_SMP=y', b'CONFIG_ARM64_4K_PAGES=y', b'CONFIG_NR_CPUS=32'} <= set(config.splitlines()):
        raise ValueError('Incompatible CPU or page configuration')
    code = raw.decode()
    declaration = 'static void br_cadence_copied('
    headers = (HERE / 'cpu_record.h').read_text() + '\n' + (HERE / 'cpu_sample.h').read_text()
    code = once(code, declaration, headers + '\n' + declaration)
    guard = '\tif (!READ_ONCE(sdev->br_cadence_enabled) || READ_ONCE(br_cadence_count) >= BR_CADENCE_CAP)\n\t\treturn;'
    code = once(code, '\tunsigned long flags;\n\n' + guard,
                '\tstruct br_cpu_row sample = {};\n\tunsigned long flags;\n\n' + guard +
                '\n\tbr_cpu_sample(&sample);')
    publish = '\t\tbr_phase_publish(phase, br_cadence_count, br_cadence_ns[br_cadence_count]);'
    code = once(code, publish, publish +
                '\n\t\tbr_cpu_publish(&sample, br_cadence_count, br_cadence_ns[br_cadence_count]);')
    name = '\tif (offset == BR_MOVIE_OFFSET) {'
    code = once(code, name, '''\tif (offset == BR_CPU_OFFSET) {
\t\tif (size < sizeof(br_cpu))
\t\t\treturn -EINVAL;
\t\tspin_lock_irqsave(&br_cadence_lock, flags);
\t\tmemcpy(dst, &br_cpu, sizeof(br_cpu));
\t\tspin_unlock_irqrestore(&br_cadence_lock, flags);
\t\treturn sizeof(br_cpu);
\t}
''' + name)
    attr = '__BIN_ATTR(bloodrose_recovery_cadence, 0400, br_phase_read, NULL, '
    code = once(code, attr + 'PAGE_SIZE);', attr + 'BR_CPU_OFFSET + sizeof(br_cpu));')
    reset = '\tmemset(&br_movie, 0, sizeof(br_movie));'
    code = once(code, reset, '\tmemset(&br_cpu, 0, sizeof(br_cpu));\n' + reset)
    return code


if __name__ == '__main__':
    print(sha256(kernel().encode()).hexdigest())
