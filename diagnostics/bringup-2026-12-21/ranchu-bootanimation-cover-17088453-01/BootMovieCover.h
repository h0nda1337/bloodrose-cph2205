/* SPDX-License-Identifier: Apache-2.0 */
#pragma once

#include <algorithm>
#include <array>
#include <cstdint>

namespace bloodrose::palette {

// 720 x 1612 at 3/2 scale is 1080 x 2418. Crop nine output rows at each end.
// Pixel centers in the source are at (4 * output - 1) / 6. Keep fractions
// until both axes have been filtered, so each channel is rounded just once.
struct CoverSample {
  int first;
  int second;
  int weight;
};

constexpr CoverSample MovieCoverSample(int output, int extent) {
  const int sixths = std::max(0, 4 * output - 1);
  const int first = sixths / 6;
  return {first, std::min(first + 1, extent - 1), sixths % 6};
}

// Only call after verifying the full centered source and its black exterior
// on a validated 1080 x 2400 XRGB scanout. Row padding and X are untouched.
inline void CoverKnownMotorolaMovie(uint8_t* destination, uint32_t pitch) {
  constexpr int width = 1080, height = 2400;
  constexpr int movieWidth = 720, movieHeight = 1612;
  constexpr int left = (width - movieWidth) / 2;
  constexpr int top = (height - movieHeight) / 2;
  constexpr int crop = (movieHeight * 3 / 2 - height) / 2;
  static constexpr auto horizontal = []() constexpr {
    std::array<CoverSample, width> samples{};
    for (int x = 0; x < width; ++x) samples[x] = MovieCoverSample(x, movieWidth);
    return samples;
  }();

  using Row = std::array<uint16_t, width * 3>;
  Row rows[2];
  int rowNumbers[2] = {-1, -1};
  auto horizontalRow = [&](int y) -> const Row& {
    const int slot = y % 2;
    Row& row = rows[slot];
    if (rowNumbers[slot] == y) return row;
    const uint8_t* source = destination + uint64_t(top + y) * pitch + left * 4;
    for (int x = 0; x < width; ++x) {
      const auto sample = horizontal[x];
      const auto* a = source + sample.first * 4;
      const auto* b = source + sample.second * 4;
      // XRGB memory is B,G,R,X. Reverse B/R to apply the approved palette.
      for (int c = 0; c < 3; ++c) {
        row[x * 3 + c] = a[2 - c] * (6 - sample.weight) + b[2 - c] * sample.weight;
      }
    }
    rowNumbers[slot] = y;
    return row;
  };

  auto writeRow = [&](int y) {
    const auto sample = MovieCoverSample(y + crop, movieHeight);
    const Row& a = horizontalRow(sample.first);
    const Row& b = horizontalRow(sample.second);
    uint8_t* out = destination + uint64_t(y) * pitch;
    for (int x = 0; x < width; ++x) {
      for (int c = 0; c < 3; ++c) {
        const int i = x * 3 + c;
        out[x * 4 + c] = (a[i] * (6 - sample.weight) + b[i] * sample.weight + 18) / 36;
      }
    }
  };

  // Enlarge in place. Source rows are always closer to the middle than
  // the destination. The two center outputs share both center source rows;
  // render that pair last, with both expanded rows retained in the cache.
  for (int y = 0; y < height / 2 - 1; ++y) writeRow(y);
  for (int y = height - 1; y > height / 2; --y) writeRow(y);
  writeRow(height / 2 - 1);
  writeRow(height / 2);
}
}  // namespace bloodrose::palette
