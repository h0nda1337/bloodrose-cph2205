"""Read the pinned VM policy with libsepol without loading it into the kernel."""

import argparse
import ctypes as c
from hashlib import sha256
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / 'software-hwc-cuttlefish-01/jit-policy-vm-01/motorola14-oppo31-cf-graphics-jit-vm.policy30'
POLICY_SHA = '4b481c81c55639ed145d1276573bafc9013a58f7942093c040ca1e69688ca2f0'


class AccessDecision(c.Structure):
    _fields_ = [(name, c.c_uint32) for name in ('allowed', 'decided', 'auditallow', 'auditdeny', 'seqno')]


def bind(library, name, args, result):
    symbol = getattr(library, name)
    symbol.argtypes = args
    symbol.restype = result
    return symbol


def audit_policy():
    if sha256(POLICY.read_bytes()).hexdigest() != POLICY_SHA:
        raise RuntimeError('The VM #19 SELinux policy SHA-256 changed')
    lib = c.CDLL('libsepol.so.2')
    libc = c.CDLL('libc.so.6')
    load = bind(lib, 'sepol_set_policydb_from_file', [c.c_void_p], c.c_int)
    fopen = bind(libc, 'fopen', [c.c_char_p, c.c_char_p], c.c_void_p)
    fclose = bind(libc, 'fclose', [c.c_void_p], c.c_int)
    raw = fopen(bytes(POLICY), b'rb')
    if not raw:
        raise RuntimeError('Policy open failed')
    try:
        if load(raw):
            raise RuntimeError('libsepol policy parse failed')
    finally:
        fclose(raw)

    sid_for = bind(lib, 'sepol_context_to_sid', [c.c_char_p, c.c_size_t, c.POINTER(c.c_uint32)], c.c_int)
    class_for = bind(lib, 'sepol_string_to_security_class', [c.c_char_p, c.POINTER(c.c_uint16)], c.c_int)
    bit_for = bind(lib, 'sepol_string_to_av_perm', [c.c_uint16, c.c_char_p, c.POINTER(c.c_uint32)], c.c_int)
    compute = bind(lib, 'sepol_compute_av', [c.c_uint32, c.c_uint32, c.c_uint16, c.c_uint32,
                                           c.POINTER(AccessDecision)], c.c_int)

    def sid(domain):
        context = f'u:r:{domain}:s0'.encode('ascii')
        identifier = c.c_uint32()
        if sid_for(context, len(context) + 1, c.byref(identifier)) or not identifier.value:
            raise RuntimeError(f'Could not resolve {context!r}')
        return identifier.value

    probes = [('kernel', 'kernel', 'capability', 'sys_boot'), ('kernel', 'kernel', 'capability', 'sys_admin'),
              ('kernel', 'kernel', 'capability', 'kill'), ('kernel', 'init', 'process', 'sigkill'),
              ('init', 'kernel', 'process', 'sigchld'), ('kernel', 'init', 'process', 'transition')]
    matrix = {}
    for source, target, kind, permission in probes:
        cls = c.c_uint16()
        bit = c.c_uint32()
        decision = AccessDecision()
        if (class_for(kind.encode(), c.byref(cls)) or bit_for(cls, permission.encode(), c.byref(bit)) or
                compute(sid(source), sid(target), cls, bit, c.byref(decision))):
            raise RuntimeError(f'Could not evaluate {source} {target} {kind} {permission}')
        matrix[f'{source} {target}:{kind} {permission}'] = bool(decision.allowed & bit.value)
    return {'policy_sha256': POLICY_SHA, 'kernel_policy_loaded': False, 'access_vector_matrix': matrix}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--receipt', type=Path, required=True)
    args = parser.parse_args()
    if not args.receipt.resolve().is_relative_to(Path(__file__).resolve().parent):
        parser.error('Use a fresh receipt in the handoff directory')
    data = audit_policy()
    with args.receipt.open('x', encoding='utf-8') as receipt:
        json.dump(data, receipt, indent=2)
        receipt.write('\n')
    print(json.dumps(data, indent=2))


if __name__ == '__main__':
    main()
