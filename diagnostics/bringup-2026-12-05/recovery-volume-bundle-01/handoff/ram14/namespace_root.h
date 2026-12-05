/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef BLOODROSE_RAM14_NAMESPACE_ROOT_H
#define BLOODROSE_RAM14_NAMESPACE_ROOT_H

#include <sys/mount.h>
#include <unistd.h>

/* Caller has an isolated, non-propagating mount namespace and a staged root
 * that is itself a mountpoint. The enclosing initramfs is never removed. */
static int install_namespace_root(const char *staged)
{
    if (chdir(staged) || mount(".", "/", NULL, MS_MOVE, NULL) || chroot(".") || chdir("/"))
        return -1;
    return 0;
}

#endif
