// SPDX-License-Identifier: Apache-2.0
// Adapted to the existing little-endian FB with R,G,B,A bytes.
// The libyuv ARGBRect contract is full 32-bit pixels and a byte stride.
int DoFill(const BufferSpec& dst, const Color& color) {
  ATRACE_CALL();
  if (!dst.buffer || dst.sampleBytes != 4 || dst.width <= 0 || dst.height <= 0 ||
      dst.strideBytes <= 0 || dst.width > dst.strideBytes / 4 ||
      dst.height > INT32_MAX / dst.strideBytes ||
      dst.cropX < 0 || dst.cropY < 0 || dst.cropWidth <= 0 || dst.cropHeight <= 0 ||
      dst.cropWidth > dst.width - dst.cropX || dst.cropHeight > dst.height - dst.cropY) {
    return -1;
  }
  const auto byte = [](float f) -> uint32_t {
    if (!(f > 0.0f)) return 0;
    return f >= 1.0f ? 255u : static_cast<uint32_t>(f * 255.0f);
  };
  const uint32_t rgba = byte(color.r) | (byte(color.g) << 8) |
                        (byte(color.b) << 16) | (byte(color.a) << 24);
  return libyuv::ARGBRect(dst.buffer, dst.strideBytes, dst.cropX, dst.cropY,
                          dst.cropWidth, dst.cropHeight, rgba);
}

// A display-frame resize can expose old pixels outside the bottom device layer.
// Keep the full-screen path untouched, including the boot movie. Subsequent
// layers, such as the navigation bar, paint on the initialized border.
int ClearUncovered(uint8_t* dst, int width, int height, int stride,
                   int left, int top, int right, int bottom) {
  if (!dst || width <= 0 || height <= 0 || stride <= 0 ||
      width > stride / 4 || height > INT32_MAX / stride ||
      left < 0 || top < 0 || right <= left || bottom <= top ||
      right > width || bottom > height) return -1;
  if (!left && !top && right == width && bottom == height) return 0;
  auto clear = [&](int x, int y, int w, int h) {
    if (!w || !h) return 0;
    return libyuv::ARGBRect(dst, stride, x, y, w, h, 0xff000000u);
  };
  if (clear(0, 0, width, top) ||
      clear(0, bottom, width, height - bottom) ||
      clear(0, top, left, bottom - top) ||
      clear(right, top, width - right, bottom - top)) return -1;
  return 0;
}
