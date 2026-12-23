// Host harness for examples/esphome/mfd_framebuffer.h (tests/test_esphome_decoder.py):
//   harness WIDTH HEIGHT MIRROR_X MIRROR_Y INVERT < image.qoi > panel.raw
// decodes a QOI image from stdin onto a zeroed 4-bit panel buffer and writes the
// buffer to stdout; exits 1 if the decoder refuses the image. With a sixth
// argument, the first image's size in bytes, a second follows it and is decoded over it.
// The area the last one changed goes to stderr: x0 y0 x1 y1, or nothing.
#include <cstdio>
#include <cstdlib>
#include <vector>

#include "mfd_framebuffer.h"

int main(int argc, char **argv) {
  if (argc != 6 && argc != 7)
    return 2;
  std::vector<uint8_t> data;
  for (int c; (c = std::getchar()) != EOF;)
    data.push_back(static_cast<uint8_t>(c));
  const int width = std::atoi(argv[1]), height = std::atoi(argv[2]);
  const size_t stride = static_cast<size_t>(width + 1) / 2;
  std::vector<uint8_t> buffer(stride * static_cast<size_t>(height), 0);
  const mfd::Panel4 panel{buffer.data(),         stride, width, height, std::atoi(argv[3]) != 0,
                          std::atoi(argv[4]) != 0, static_cast<uint8_t>(std::atoi(argv[5]) != 0 ? 0xFF : 0x00)};
  const size_t first = argc == 7 ? static_cast<size_t>(std::atoi(argv[6])) : data.size();
  mfd::Changed changed;
  if (!mfd::decode_qoi(panel, data.data(), first, changed))
    return 1;
  if (first < data.size() && !mfd::decode_qoi(panel, data.data() + first, data.size() - first, changed))
    return 1;
  if (!changed.empty())
    std::fprintf(stderr, "%d %d %d %d", changed.x0, changed.y0, changed.x1, changed.y1);
  std::fwrite(buffer.data(), 1, buffer.size(), stdout);
  return 0;
}
