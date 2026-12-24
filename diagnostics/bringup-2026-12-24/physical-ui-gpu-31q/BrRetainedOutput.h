// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <array>
#include <cstdint>
#include "br_layers.h"

// Each DisplayInfo owns exactly one private destination. begin() consumes
// its receipt, including when CLIENT, an error or a fallback follows.
// The only publishing path is a successful flush of DEVICE composition.
// The previous transform applies outside the new band only if unchanged.
struct BrRetainedOutput {
    using Matrix = std::array<float, 16>;
    uint64_t serial = 0;
    uint32_t pitch = 0;
    bool transformed = false;
    Matrix matrix{};

    br_retained begin(bool primary, uint32_t newPitch, bool apply, const Matrix& color) {
        const uint64_t prev = serial;
        serial = 0;
        const bool eligible = primary && newPitch == pitch && apply == transformed &&
                              (!apply || color == matrix);
        pitch = newPitch;
        transformed = apply;
        matrix = color;
        return {eligible ? prev : 0, 0, 0};
    }
    static bool valid(const br_retained& rows, int32_t height) {
        return rows.first >= 0 && rows.first < rows.limit && rows.limit <= height;
    }
    void finish(bool primary, bool flushed, bool composed,
                const br_retained& rows, int32_t height) {
        serial = primary && flushed && composed && valid(rows, height) ? rows.serial : 0;
    }
};
