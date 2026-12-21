// SPDX-License-Identifier: Apache-2.0
// Isolated consumer of an existing Android Surface. Creates no layer and
// does not take over any system service on its own.
#include "pipeline.h"
#include "window/window.h"
#include <android/native_window.h>
#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/system_properties.h>
#include <unistd.h>

static int requested(void *unused) {
    (void)unused;
    char exit[PROP_VALUE_MAX] = {0};
    int len = __system_property_get("service.bootanim.exit", exit);
    return len > 0 && strcmp(exit, "0");
}

__attribute__((visibility("default")))
int br_play_surface(ANativeWindow *window, unsigned workers, uint64_t limit,
                    void (*trace)(void *,const struct br_event *)) {
    if (!window || !workers || workers > BR_WORKERS) return EINVAL;
    if (requested(NULL)) return 0;
    int fd = open("/product/media/bootanimation.zip", O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return errno;
    struct stat st;
    if (fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_size != 101413651) {
        close(fd);
        return EBADMSG;
    }
    size_t n = (size_t)st.st_size;
    void *data = mmap(NULL, n, PROT_READ, MAP_PRIVATE, fd, 0);
    int saved = errno;
    close(fd);
    if (data == MAP_FAILED) return saved;
    ANativeWindow_acquire(window);
    struct br_pipeline p = {data, n, workers, 1, limit, window, br_decode, br_post, requested, trace};
    int result = br_play(&p);
    ANativeWindow_release(window);
    munmap(data, n);
    return result;
}
