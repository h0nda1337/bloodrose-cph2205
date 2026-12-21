// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <memory>
#include <utility>

namespace ranchu::simpledrm {
// Per-display owner. The caller serializes presents and hotplug transitions.
template <typename Buffer>
class RetiredScanout {
    using Ptr = std::shared_ptr<Buffer>;
    Ptr active_;
    Ptr spare_;

 public:
    const Ptr& active() const { return active_; }

    template <typename Compatible, typename Allocate>
    Ptr writable(Compatible compatible, Allocate allocate) {
        if (spare_ && !compatible(*spare_)) spare_.reset();
        if (!spare_) spare_ = allocate();
        return spare_;
    }

    // Call only after a synchronous atomic commit of the replacement.
    void presented(const Ptr& next, bool recyclableActive) {
        if (active_ == next) return;
        if (spare_ == next) spare_.reset();
        if (recyclableActive) spare_ = std::move(active_);
        active_ = next;
    }

    void disconnected(bool completed) {
        if (completed) {
            active_.reset();
            spare_.reset();
        }
    }
};
}  // namespace ranchu::simpledrm
