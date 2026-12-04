#!/usr/bin/env python3
"""Test the read-only enumeration predicate against a local fake sysfs tree."""

from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


HERE = Path(__file__).resolve().parent
WRAPPER = '''\
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "i2c0_sysfs.h"
int main(int argc, char **argv)
{
    return argc == 2 && !i2c0_transport_phase(STDOUT_FILENO, argv[1]) ? 0 : 1;
}
'''


def link_of_node(device, node):
    device.mkdir(parents=True)
    (device / 'of_node').symlink_to(node, target_is_directory=True)


def check(binary, root, expected, marker):
    run = subprocess.run([str(binary), str(root)], capture_output=True, text=True)
    if run.returncode != expected or marker not in run.stdout:
        raise RuntimeError(f'Unexpected enumeration predicate: {run.stdout} {run.stderr}')


def main():
    with TemporaryDirectory(prefix='i2c0-sysfs-fixture-') as folder:
        temp = Path(folder)
        source = temp / 'fixture.c'
        binary = temp / 'fixture'
        source.write_text(WRAPPER)
        subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-I', str(HERE), str(source), '-o', str(binary)], check=True)
        root = temp / 'sys'
        node = root / 'firmware/devicetree/base/soc/i2c0@11007000'
        node.mkdir(parents=True)
        (node / 'compatible').write_bytes(b'mediatek,mt6779-i2c\0')
        for name in ('Focaltech@38', 'gt1151@14'):
            (node / name).mkdir()
            (node / name / 'status').write_bytes(b'disabled\0')
        platform = root / 'bus/platform/devices/11007000.i2c0'
        link_of_node(platform, node)
        (platform / 'driver').symlink_to('../../../drivers/i2c-mt65xx')
        i2c = root / 'bus/i2c/devices'
        link_of_node(i2c / 'i2c-0', node.parent)
        link_of_node(i2c / 'i2c-11', node)
        (i2c / '0-0038').symlink_to('unrelated-i2c0-client')
        check(binary, root, 0, 'i2c0_adapter=i2c-11')
        (i2c / '11-0038').symlink_to('unexpected-i2c0-client')
        check(binary, root, 1, 'i2c0_client_38_absent=no')
        (i2c / '11-0038').unlink()
        (node / 'gt1151@14/status').write_bytes(b'okay\0')
        check(binary, root, 1, 'i2c0_client_14_disabled=no')
        (node / 'gt1151@14/status').write_bytes(b'disabled\0')
        (platform / 'driver').unlink()
        check(binary, root, 1, 'i2c0_native_driver_bound=no')
        (platform / 'driver').symlink_to('../../../drivers/i2c-mt65xx')
        link_of_node(i2c / 'i2c-12', node)
        check(binary, root, 1, 'i2c0_adapter_matches=2')
    print('PASS dynamic adapter, unrelated client, present client, available client DT, missing driver, duplicate adapter')


if __name__ == '__main__':
    main()
