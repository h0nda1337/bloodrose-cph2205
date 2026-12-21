// SPDX-License-Identifier: Apache-2.0
// Host-only comparison of the physical ABGR -> tinted XRGB pixel path.
#include <chrono>
#include "BootScanoutPalette.h"
#include "SimpleDrmCopy.h"
#include "direct.generated.h"

using namespace bloodrose::palette;
using namespace ranchu::simpledrm;

extern "C" int run(int mode, const uint8_t* source, uint64_t sourceBytes,
                   uint32_t sourcePitch, uint32_t offset, uint8_t* destination,
                   uint64_t destinationBytes, uint32_t destinationPitch,
                   uint32_t width, uint32_t height, int otherSystem, double* ms) {
  const auto start = std::chrono::steady_clock::now();
  const auto system = otherSystem ? std::string_view("other") : kSystemFingerprint;
  uint64_t sourceEnd = 0, destinationEnd = 0;
  if (!source || !destination || !CheckedSpan(width, height, sourcePitch, offset, &sourceEnd) ||
      !CheckedSpan(width, height, destinationPitch, 0, &destinationEnd) ||
      sourceEnd > sourceBytes || destinationEnd > destinationBytes) return -1;
  int result = -1;
  if (mode && width == 1080 && height == 2400 && system == kSystemFingerprint) {
    result = int(DirectTint(source + offset, sourceBytes - offset, width, height, sourcePitch,
                            kXrgb8888, 0, system, destination, destinationPitch));
  }
  if (!mode || result != int(ContentTint::Covered)) {
    if (!AbgrToXrgb(source, sourceBytes, sourcePitch, offset, destination, destinationBytes,
                    destinationPitch, width, height)) return -1;
    // Full-size DirectTint already checked the exterior and digest. A rejection
    // requires only the stock conversion for this precisely matched geometry.
    if (!mode || result < 0)
      result = int(TintKnownXrgbMovie(destination, destinationBytes, width, height,
                                      destinationPitch, kXrgb8888, 0, system));
  }
  *ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - start).count();
  return result;
}
