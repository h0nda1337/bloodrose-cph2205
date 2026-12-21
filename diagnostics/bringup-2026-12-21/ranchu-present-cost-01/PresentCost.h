// SPDX-License-Identifier: Apache-2.0
#pragma once
#include "FrameCost.h"

namespace bloodrose::cost {
// All state belongs to a single synchronous presentDisplay stack frame.
// No buffer, FD or layer reference is retained. 0 = no guest presentation.
struct PresentLine {
    unsigned path{}, waits{}, locks{};
    Record::Tick entry{}, destination{}, wait{}, lock{}, flush{};
};

class Present {
    using Tick = Record::Tick;
    PresentLine data{};
    bool valid = Record::sequence().load(std::memory_order_relaxed) < 128;
    Tick previous{};

    Tick now() {
        if (!valid) return 0;
        const int saved = errno;
        using Clock = std::chrono::steady_clock;
        static_assert(Clock::is_steady);
        const auto stamp = std::chrono::duration_cast<std::chrono::nanoseconds>(
                Clock::now().time_since_epoch()).count();
        errno = saved;
        if (stamp <= 0 || static_cast<Tick>(stamp) < previous) {
            valid = false;
            return 0;
        }
        previous = static_cast<Tick>(stamp);
        return previous;
    }

    Tick elapsed(Tick begin) {
        const Tick end = now();
        if (!begin || end <= begin || begin < data.entry) {
            valid = false;
            return 0;
        }
        return end - begin;
    }

    void add(unsigned& count, Tick& total, Tick begin) {
        const Tick delta = elapsed(begin);
        if (!valid || count >= 65535 || delta > ~Tick{0} - total) {
            valid = false;
            return;
        }
        ++count;
        total += delta;
    }

public:
    Present() { data.entry = now(); }
    Present(const Present&) = delete;
    Present& operator=(const Present&) = delete;
    void choose(unsigned path) { data.path = path; }
    Tick start() { return now(); }
    void destination(Tick begin) { data.destination = elapsed(begin); }
    void waited(Tick begin) { add(data.waits, data.wait, begin); }
    void locked(Tick begin) { add(data.locks, data.lock, begin); }
    void beginFlush() {
        if (data.flush) valid = false;
        data.flush = now();
    }
    PresentLine line(Tick drmStart) const {
        if (!valid || !data.entry || !data.destination || data.entry >= data.flush ||
            data.flush > drmStart || data.path < 1 || data.path > 3 ||
            data.waits != data.locks || (data.path == 1 && data.waits != 1) ||
            (data.path == 3 && data.waits)) return PresentLine{4};
        Tick budget = data.flush - data.entry;
        if (data.destination > budget) return PresentLine{4};
        budget -= data.destination;
        if (data.wait > budget || data.lock > budget - data.wait) return PresentLine{4};
        return data;
    }
};
}  // namespace bloodrose::cost
