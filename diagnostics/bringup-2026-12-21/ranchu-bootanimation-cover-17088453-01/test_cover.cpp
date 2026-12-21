/* SPDX-License-Identifier: Apache-2.0 */
#include "BootScanoutPalette.h"
#include <array>
#include <chrono>
#include <vector>

using namespace bloodrose::palette;

// Render a known frame through the actual guard and in-place scaler. The
// reference reads immutable donor RGBA and computes all four weights directly.
extern "C" int verify(const uint8_t* rgba, int width, int height, int pitch,
                      int negative, double* milliseconds) {
  const int top = (height - 1612) / 2, left = (width - 720) / 2;
  std::vector<uint8_t> storage(pitch * height + 33, 0xCD);
  uint8_t* panel = storage.data() + 11;
  for (int y = 0; y < height; ++y) {
    for (int x = 0; x < width; ++x) {
      auto* p = panel + y * pitch + x * 4;
      p[0] = p[1] = p[2] = 0;
      p[3] = uint8_t(3 * x + 7 * y);
      if (y < top || y >= top + 1612 || x < left || x >= left + 720) continue;
      const auto* s = rgba + ((y - top) * 720 + x - left) * 4;
      for (int c = 0; c < 3; ++c) p[c] = s[2 - c];
    }
  }
  if (negative == 1) panel[(top + 400) * pitch + (left + 300) * 4 + 1] ^= 1;
  if (negative == 2) panel[(height - 1) * pitch + (width - 1) * 4] ^= 1;
  const uint64_t span = (height - 1) * pitch + width * 4;
  const auto before = storage;
  auto start = std::chrono::steady_clock::now();
  const auto decision = TintKnownXrgbMovie(panel, span - (negative == 3), width, height,
      negative == 4 ? width * 4 - 1 : pitch, negative == 5 ? 0 : kXrgb8888,
      negative == 6 ? 1 : 0, negative == 7 ? "ColorOS" : kSystemFingerprint);
  *milliseconds = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - start).count();
  if (negative) {
    const ContentTint expected[] = {ContentTint::Applied, ContentTint::Content, ContentTint::Exterior,
      ContentTint::Layout, ContentTint::Layout, ContentTint::Layout, ContentTint::Layout, ContentTint::System};
    return decision == expected[negative] && storage == before ? 0 : 10 + negative;
  }
  if (decision != (width == 1080 ? ContentTint::Covered : ContentTint::Applied)) return 1;
  // Separate, floating point inverse pixel-center transform + immutable source.
  // Round coordinates to sixths to express each bilinear phase exactly.
  auto axis = [](int position, int crop, int extent) {
    double v = (position + crop + 0.5) / 1.5 - 0.5;
    v = std::min<double>(extent - 1, std::max(0.0, v));
    const int i = static_cast<int>(v);
    return std::array<int,3>{i, std::min(extent - 1, i + 1),
                             static_cast<int>((v - i) * 6 + 0.5)};
  };
  for (int y = 0; y < height; ++y) {
    auto sy = axis(y, 9, 1612);
    for (int x = 0; x < width; ++x) {
      auto sx = axis(x, 0, 720);
      auto* p = panel + y * pitch + x * 4;
      for (int c = 0; c < 3; ++c) {
        int expected;
        if (width == 720) {
          expected = rgba[(y * width + x) * 4 + c];
        } else {
          const auto pixel = [&](int row, int col) { return rgba[(row * 720 + col) * 4 + c]; };
          int sum = pixel(sy[0],sx[0]) * (6-sx[2]) * (6-sy[2])
                  + pixel(sy[0],sx[1]) * sx[2] * (6-sy[2])
                  + pixel(sy[1],sx[0]) * (6-sx[2]) * sy[2]
                  + pixel(sy[1],sx[1]) * sx[2] * sy[2];
          expected = (sum + 18) / 36;
        }
        if (p[c] != expected) return 2;
      }
      if (p[3] != uint8_t(3 * x + 7 * y)) return 3;
    }
    if (memcmp(panel + y * pitch + width * 4,
               before.data() + 11 + y * pitch + width * 4, pitch - width * 4)) return 4;
  }
  return memcmp(storage.data(), before.data(), 11) ||
         memcmp(panel + pitch * height, before.data() + 11 + pitch * height, 22) ? 5 : 0;
}
