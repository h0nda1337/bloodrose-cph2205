// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <atomic>
#include <cerrno>
#include <chrono>

namespace bloodrose::cost {
// One stack record per flush. No shared frame data, clock samples or
// references to image memory escape the synchronous submission.
struct Record {
    using Tick = unsigned long long;
    unsigned number = 0;
    int id = -1;
    unsigned category = 1;  // ContentTint::Layout until a decision exists.
    unsigned fence = 0;
    Tick flushBegin{}, waitBegin{}, waitEnd{}, copyBegin{}, exteriorBegin{};
    Tick digestBegin{}, scaleBegin{}, scaleEnd{}, copyEnd{}, commitBegin{}, commitEnd{};

    void stamp(Tick& dest) const {
        if (!number) return;
        const int saved = errno;
        using Clock = std::chrono::steady_clock;
        static_assert(Clock::is_steady);
        const auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(
                Clock::now().time_since_epoch()).count();
        dest = ns > 0 ? static_cast<Tick>(ns) : 0;
        errno = saved;
    }

    void begin(bool eligible) {
        if (!eligible) return;
        static std::atomic<unsigned> count{0};
        unsigned current = count.load(std::memory_order_relaxed);
        while (current < 128) {
            if (count.compare_exchange_weak(current, current + 1,
                    std::memory_order_relaxed, std::memory_order_relaxed)) {
                number = current + 1;
                stamp(flushBegin);
                break;
            }
        }
    }
};
}  // namespace bloodrose::cost
