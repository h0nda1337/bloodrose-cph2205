// SPDX-License-Identifier: Apache-2.0
#pragma once
#include "BootScanoutPalette.h"
#include "SimpleDrmCopy.h"
#include <arm_neon.h>

namespace bloodrose::palette::direct {
// Input is the read-only ABGR client target, output an independent retired
// XRGB dumb buffer. Filter in RGB byte order to apply BloodRose's R/B swap.
// This path never reads back from the scanout and never writes to the source.
using Bytes = uint8_t __attribute__((ext_vector_type(8)));
using Pair = uint16_t __attribute__((ext_vector_type(8)));
using Row = std::array<Pair, 540>;

inline Pair loadPair(const uint8_t* p) {
    Bytes bytes;
    __builtin_memcpy(&bytes, p, sizeof(bytes));
    return __builtin_convertvector(bytes, Pair);
}

// Two input pixels produce three outputs with weights (1,5), (3,3),
// (5,1). Four pixels fill exactly three vectors. Clamp at the movie edges.
inline void horizontal(const uint8_t* in, Row& row) {
    constexpr Pair left{5,5,5,5,3,3,3,3}, right{3,3,3,3,5,5,5,5};
    Pair ab = loadPair(in);
    Pair prev = __builtin_shufflevector(ab, ab, 0,1,2,3,0,1,2,3);
    for (int i = 0; i < 180; ++i) {
        Pair cd = loadPair(in + 16*i + 8);
        Pair next = i == 179 ? __builtin_shufflevector(cd, cd, 4,5,6,7,4,5,6,7)
                             : loadPair(in + 16*i + 16);
        Pair aa = __builtin_shufflevector(ab,ab, 0,1,2,3,0,1,2,3);
        Pair pb = __builtin_shufflevector(prev,ab, 4,5,6,7,12,13,14,15);
        Pair bc = __builtin_shufflevector(ab,cd, 4,5,6,7,8,9,10,11);
        Pair cb = __builtin_shufflevector(cd,ab, 0,1,2,3,12,13,14,15);
        Pair dd = __builtin_shufflevector(cd,cd, 4,5,6,7,4,5,6,7);
        Pair cn = __builtin_shufflevector(cd,next, 0,1,2,3,8,9,10,11);
        row[3*i]   = aa*left + pb*(6-left);
        row[3*i+1] = bc*5 + cb;
        row[3*i+2] = dd*right + cn*(6-right);
        prev = cd;
        ab = next;
    }
}

template<int Weight> inline void vertical(const Row& a, const Row& b, uint8_t* out) {
    constexpr Bytes opaque{0,0,0,255,0,0,0,255};
    for (size_t i = 0; i < a.size(); ++i) {
        // Maximum 9198 including rounding. Round once after both axes.
        Pair sums = a[i]*(6-Weight) + b[i]*Weight + 18;
        Bytes pixels = __builtin_convertvector(sums / 36, Bytes) | opaque;
        __builtin_memcpy(out + 8*i, &pixels, sizeof(pixels));
    }
}

inline void cover(const uint8_t* movie, uint32_t pitch, uint8_t* out, uint32_t stride) {
    // First output samples rows 5 and 6 (9 rows cropped at each end).
    // Three consecutive outputs use the previous odd row, a new pair, and
    // the next even row. Reuse both boundary rows for the following triplet.
    alignas(64) Row even, odd;
    horizontal(movie + 5*pitch, odd);
    horizontal(movie + 6*pitch, even);
    for (int i = 0; i < 800; ++i) {
        vertical<5>(odd,even,out);
        horizontal(movie + (7+2*i)*pitch, odd);
        vertical<3>(even,odd,out+stride);
        horizontal(movie + (8+2*i)*pitch, even);
        vertical<1>(odd,even,out+2*stride);
        if (i != 799) out += 3*stride;
    }
}

inline bool black(const uint8_t* row, int count) {
    uint32_t bits = 0;
    for (int i = 0; i < count; ++i) {
        uint32_t pixel;
        __builtin_memcpy(&pixel, row + 4*i, sizeof(pixel));
        bits |= pixel;
    }
    return !(bits & 0x00ffffffu);
}

inline ContentTint DirectTint(const uint8_t* src, uint64_t bytes, uint32_t width,
                              uint32_t height, uint32_t pitch, uint32_t format,
                              uint64_t modifier, std::string_view fingerprint,
                              uint8_t* out, uint32_t stride, uint64_t outBytes) {
    if (fingerprint != kSystemFingerprint) return ContentTint::System;
    uint64_t last = 0;
    using ::ranchu::simpledrm::CheckedSpan;
    if (!src || !out || width != 1080 || height != 2400 || format != kXrgb8888 ||
        modifier || bytes > 64ull*1024*1024 || outBytes > 64ull*1024*1024 ||
        !CheckedSpan(width,height,pitch,0,&last) || last > bytes ||
        !CheckedSpan(width,height,stride,0,&last) || last > outBytes) return ContentTint::Layout;
    constexpr int top = 394, left = 180;
    for (int y = 0; y < 2400; ++y) {
        const auto* row = src + y*pitch;
        if (y < top || y >= top + 1612) {
            if (!black(row,1080)) return ContentTint::Exterior;
        } else if (!black(row,left) || !black(row + 4*(left+720),left)) {
            return ContentTint::Exterior;
        }
    }
    const auto* movie = src + top*pitch + 4*left;
    const auto rows = [&](const auto& consume) {
        std::array<uint8_t, 720*3> rgb;
        for (int y = 0; y < 1612; ++y) {
            const auto* row = movie + y*pitch;
            // Load exactly 16 interleaved RGBA/X pixels. Hash RGB only,
            // preserving the byte order used by all 102 movie digests.
            static_assert(720 % 16 == 0);
            for (int x = 0; x < 720; x += 16) {
                const uint8x16x4_t rgba = vld4q_u8(row + x*4);
                const uint8x16x3_t triplets{{rgba.val[0], rgba.val[1], rgba.val[2]}};
                vst3q_u8(rgb.data() + x*3, triplets);
            }
            if (!consume(rgb)) return false;
        }
        return true;
    };
    // Without the system digest provider defer to the original scalar path.
    FrameDigest digest{};
    if (!TrySystemMovieSha256(rows,digest)) return ContentTint::Layout;
    if (std::find(kBootAnimationRgbDigests.begin(),kBootAnimationRgbDigests.end(),digest) ==
        kBootAnimationRgbDigests.end()) return ContentTint::Content;
    cover(movie,pitch,out,stride);
    return ContentTint::Covered;
}
}  // namespace bloodrose::palette::direct
