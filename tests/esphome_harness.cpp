// Host harness for examples/esphome/mfd_framebuffer.h (tests/test_esphome_decoder.py):
//   harness WIDTH HEIGHT MIRROR_X MIRROR_Y INVERT < image.qoi > panel.raw
// decodes a QOI image from stdin onto a zeroed 4-bit panel buffer and writes the
// buffer to stdout; exits 1 if the decoder refuses the image.
#include <cstdio>
#include <cstdlib>
#include <vector>

#include "mfd_framebuffer.h"

int main(int argc, char **argv) {
  if (argc != 6)
    return 2;
  std::vector<uint8_t> data;
  for (int c; (c = std::getchar()) != EOF;)
    data.push_back(static_cast<uint8_t>(c));
  const int width = std::atoi(argv[1]), height = std::atoi(argv[2]);
  const size_t stride = static_cast<size_t>(width + 1) / 2;
  std::vector<uint8_t> buffer(stride * static_cast<size_t>(height), 0);
  const mfd::Panel4 panel{buffer.data(),         stride, width, height, std::atoi(argv[3]) != 0,
                          std::atoi(argv[4]) != 0, static_cast<uint8_t>(std::atoi(argv[5]) != 0 ? 0xFF : 0x00)};
  if (!mfd::decode_qoi(panel, data.data(), data.size()))
    return 1;
  std::fwrite(buffer.data(), 1, buffer.size(), stdout);
  return 0;
}
