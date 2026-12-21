/* SPDX-License-Identifier: Apache-2.0 */
#include <chrono>
#include <cstdint>

using Clock = std::chrono::steady_clock;
static thread_local Clock::time_point marks[3];
static thread_local bool system_digest;
static void mark_phase(unsigned i) { marks[i] = Clock::now(); }

#pragma GCC visibility push(default)
#include "../ranchu-bootanimation-cover-17088453-01/test_cover.cpp"

extern "C" bool used_provider() { return system_digest; }
extern "C" int apply(uint8_t* data, uint64_t span, uint32_t width, uint32_t height,
                     uint32_t pitch, unsigned, double* out) {
    const auto start = Clock::now();
    auto result = TintKnownXrgbMovie(data, span, width, height, pitch, kXrgb8888, 0, kSystemFingerprint);
    const auto end = Clock::now();
    out[0] = std::chrono::duration<double, std::milli>(marks[1] - marks[0]).count();
    out[1] = std::chrono::duration<double, std::milli>(marks[2] - marks[1]).count();
    out[2] = std::chrono::duration<double, std::milli>(end - marks[2]).count();
    out[3] = std::chrono::duration<double, std::milli>(end - start).count();
    return static_cast<int>(result);
}
#pragma GCC visibility pop
