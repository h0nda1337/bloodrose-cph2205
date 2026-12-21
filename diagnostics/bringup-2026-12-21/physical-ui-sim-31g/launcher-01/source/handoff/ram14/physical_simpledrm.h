/* SPDX-License-Identifier: BSD-2-Clause */

#include <ctype.h>
#include <limits.h>
#include <stdbool.h>
#include "lk_platform.generated.h"

/* The CPH2205 kernel registers a non-DT platform device from the LK framebuffer tag. */
static int physical_lk_card(dev_t *number)
{
    struct statfs sys;
    struct stat of_node;
    char device[PATH_MAX], driver[PATH_MAX], expected_card[PATH_MAX];
    if (statfs("/sys", &sys) || sys.f_type != SYSFS_MAGIC ||
        !realpath("/sys/class/drm/card0/device", device) || !lk_platform_device(device) ||
        !realpath("/sys/class/drm/card0/device/driver", driver) ||
        strcmp(driver, "/sys/bus/platform/drivers/simple-framebuffer") ||
        !lstat("/sys/class/drm/card0/device/of_node", &of_node) || errno != ENOENT)
        return volume_failure(ENODEV);
    int length = snprintf(expected_card, sizeof(expected_card), "%s/drm/card0", device);
    if (length < 0 || (size_t)length >= sizeof(expected_card) ||
        !volume_same_path("/sys/class/drm/card0", expected_card) ||
        volume_device("/sys/class/drm/card0/dev", number) || *number != makedev(226, 0))
        return volume_failure(ENODEV);
    return 0;
}
