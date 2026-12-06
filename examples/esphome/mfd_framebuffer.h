#pragma once
// Decodes an mfdhome page (QOI) straight into the it8951 framebuffer, without
// online_image: no decoded copy in memory, and no per-pixel drawing (about
// 4.5 s for a 1872x1404 page through online_image and it.image on ESPHome
// 2026.11, against about 0.1 s here). Use it with mfd-panel.yaml.
//
// The decoder (mfd::decode_qoi) is plain C++, tested off the device
// (tests/test_esphome_decoder.py builds it with the host's compiler). The
// it8951 glue reaches the driver's protected framebuffer through member
// pointers formed in a derived class, which is legal C++ and needs no copy of
// the driver; esphome/esphome#22252 proposes public accessors instead.
// mfd::read_body reads a page's download at Wi-Fi speed.

#include <cstddef>
#include <cstdint>
#include <cstring>

namespace mfd {

// A 4-bit grayscale framebuffer: two pixels per byte, the even x in the high
// nibble, `stride` bytes per row, in panel coordinates. The image is mirrored
// onto it as the display's transform says; `invert` (0x00 or 0xFF) flips levels.
struct Panel4 {
  uint8_t *buffer;
  size_t stride;
  int width;
  int height;
  bool mirror_x;
  bool mirror_y;
  uint8_t invert;
};

namespace detail {

// Writes runs of one gray level, in image order, into a Panel4.
class RunWriter {
 public:
  explicit RunWriter(const Panel4 &panel) : p_(panel) { this->start_row_(); }

  // `count` more pixels of `level` (0-15); false if they run past the image.
  bool put(uint8_t level, uint32_t count) {
    const uint8_t nibble = (level ^ this->p_.invert) & 0x0F;
    while (count > 0) {
      if (this->y_ >= this->p_.height)
        return false;
      const int n = static_cast<int>(count < static_cast<uint32_t>(this->p_.width - this->x_)
                                         ? count
                                         : static_cast<uint32_t>(this->p_.width - this->x_));
      int a = this->x_, b = this->x_ + n - 1;  // image columns
      if (this->p_.mirror_x) {
        const int mirrored_a = this->p_.width - 1 - b;
        b = this->p_.width - 1 - a;
        a = mirrored_a;
      }
      fill_(this->row_, a, b, nibble);
      this->x_ += n;
      count -= static_cast<uint32_t>(n);
      if (this->x_ == this->p_.width) {
        this->x_ = 0;
        this->y_++;
        this->start_row_();
      }
    }
    return true;
  }

 private:
  void start_row_() {
    if (this->y_ < this->p_.height) {
      const int row = this->p_.mirror_y ? this->p_.height - 1 - this->y_ : this->y_;
      this->row_ = this->p_.buffer + static_cast<size_t>(row) * this->p_.stride;
    }
  }

  // Panel columns a..b (inclusive) of `row` to `nibble`: odd ends by halves,
  // the whole bytes between at once.
  static void fill_(uint8_t *row, int a, int b, uint8_t nibble) {
    if (a & 1) {
      row[a >> 1] = (row[a >> 1] & 0xF0) | nibble;
      a++;
    }
    if (a <= b && !(b & 1)) {
      row[b >> 1] = (row[b >> 1] & 0x0F) | static_cast<uint8_t>(nibble << 4);
      b--;
    }
    if (a <= b)
      memset(row + (a >> 1), nibble * 0x11, static_cast<size_t>((b - a) >> 1) + 1);
  }

  const Panel4 &p_;
  int x_{0};
  int y_{0};
  uint8_t *row_{nullptr};
};

// A color's gray level, 0-15: Rec. 601 luma, rounded to the nearest of 16
// steps (as the it8951 driver converts colors). The panel's grays come out exact.
inline uint8_t level(const uint8_t *px) {
  const uint32_t luma = (px[0] * 77u + px[1] * 151u + px[2] * 29u) >> 8;
  return static_cast<uint8_t>((luma * 241u + 2048u) >> 12);
}

inline uint32_t be32(const uint8_t *p) {
  return static_cast<uint32_t>(p[0]) << 24 | static_cast<uint32_t>(p[1]) << 16 | static_cast<uint32_t>(p[2]) << 8 | p[3];
}

}  // namespace detail

// Decode the QOI image `data` (`size` bytes) onto `panel`, which it must
// match in size. Pixels of one gray level are written a run at a time.
// Returns false on a malformed, truncated or mismatched image (the buffer may
// then be partly written).
inline bool decode_qoi(const Panel4 &panel, const uint8_t *data, size_t size) {
  static const size_t HEADER = 14, END = 8;
  if (size < HEADER + END || memcmp(data, "qoif", 4) != 0)
    return false;
  if (detail::be32(data + 4) != static_cast<uint32_t>(panel.width) ||
      detail::be32(data + 8) != static_cast<uint32_t>(panel.height))
    return false;
  const uint64_t total = static_cast<uint64_t>(panel.width) * panel.height;
  uint8_t seen[64][4] = {};
  uint8_t px[4] = {0, 0, 0, 255};
  detail::RunWriter out(panel);
  uint8_t run_level = 0;
  uint32_t run = 0;
  uint64_t done = 0;
  // Every op is at most 5 bytes, so reads stay inside the 8-byte end marker.
  for (size_t i = HEADER; done < total && i < size - END;) {
    const uint8_t op = data[i++];
    uint32_t count = 1;
    if (op == 0xFE) {  // QOI_OP_RGB
      memcpy(px, data + i, 3);
      i += 3;
    } else if (op == 0xFF) {  // QOI_OP_RGBA
      memcpy(px, data + i, 4);
      i += 4;
    } else if ((op & 0xC0) == 0x00) {  // QOI_OP_INDEX
      memcpy(px, seen[op], 4);
    } else if ((op & 0xC0) == 0x40) {  // QOI_OP_DIFF
      px[0] += ((op >> 4) & 3) - 2;
      px[1] += ((op >> 2) & 3) - 2;
      px[2] += (op & 3) - 2;
    } else if ((op & 0xC0) == 0x80) {  // QOI_OP_LUMA
      const uint8_t next = data[i++];
      const int dg = (op & 0x3F) - 32;
      px[0] += dg - 8 + ((next >> 4) & 0x0F);
      px[1] += dg;
      px[2] += dg - 8 + (next & 0x0F);
    } else {  // QOI_OP_RUN
      count = (op & 0x3F) + 1;
    }
    memcpy(seen[(px[0] * 3 + px[1] * 5 + px[2] * 7 + px[3] * 11) & 63], px, 4);
    const uint8_t gray = detail::level(px);
    if (gray != run_level && run > 0) {
      if (!out.put(run_level, run))
        return false;
      run = 0;
    }
    run_level = gray;
    run += count;
    done += count;
  }
  if (run > 0 && !out.put(run_level, run))
    return false;
  return done == total;
}

}  // namespace mfd

#if __has_include("esphome/components/it8951/it8951.h")
#include "esphome/components/it8951/it8951.h"

namespace mfd {

using esphome::it8951::IT8951Display;

struct Framebuffer : IT8951Display {
  // Decode the QOI image `data` into the display's framebuffer and mark the
  // whole panel for the next update. False (with nothing marked) when the
  // display isn't a grayscale one this can write, or the image doesn't decode.
  static bool draw_qoi(IT8951Display &d, const uint8_t *data, size_t size) {
    const uint8_t transform = d.*(&Framebuffer::effective_transform_);
    Panel4 panel{
        d.*(&Framebuffer::buffer_),
        d.*(&Framebuffer::row_width_),
        d.*(&Framebuffer::width_),
        d.*(&Framebuffer::height_),
        (transform & esphome::it8951::TRANSFORM_MIRROR_X) != 0,
        (transform & esphome::it8951::TRANSFORM_MIRROR_Y) != 0,
        static_cast<uint8_t>(d.*(&Framebuffer::invert_colors_) ? 0xFF : 0x00),
    };
    if (panel.buffer == nullptr || !(d.*(&Framebuffer::grayscale_)) ||
        (transform & esphome::it8951::TRANSFORM_SWAP_XY) || !decode_qoi(panel, data, size))
      return false;
    d.*(&Framebuffer::x_low_) = 0;
    d.*(&Framebuffer::y_low_) = 0;
    d.*(&Framebuffer::x_high_) = static_cast<uint16_t>(panel.width);
    d.*(&Framebuffer::y_high_) = static_cast<uint16_t>(panel.height);
    return true;
  }
};

}  // namespace mfd
#endif

#if __has_include("esphome/components/http_request/http_request.h")
#include "esphome/components/http_request/http_request.h"
#include "esphome/core/helpers.h"

namespace mfd {

// Read a response's whole body (it needs a Content-Length) into a buffer kept
// for the next one, in PSRAM where there is some; null if it can't be read in
// full. The read blocks until the body is in, at Wi-Fi speed: http_request's
// capture_response reads only what has arrived at each pass of the main loop
// (every 16 ms), about 200 KB/s.
inline const uint8_t *read_body(esphome::http_request::HttpContainer &response, size_t &size) {
  static const size_t MIN_CAPACITY = 256 * 1024;  // more than a page, so it's allocated once
  static uint8_t *buffer = nullptr;
  static size_t capacity = 0;
  size = response.content_length;
  if (size == 0)
    return nullptr;
  if (size > capacity) {
    esphome::RAMAllocator<uint8_t> allocator;
    if (buffer != nullptr)
      allocator.deallocate(buffer, capacity);
    capacity = size > MIN_CAPACITY ? size : MIN_CAPACITY;
    buffer = allocator.allocate(capacity);
    if (buffer == nullptr) {
      capacity = 0;
      return nullptr;
    }
  }
  const auto result = esphome::http_request::http_read_fully(&response, buffer, size, 16384, 5000);
  if (result.status != esphome::http_request::HttpReadStatus::OK || response.get_bytes_read() != size)
    return nullptr;
  return buffer;
}

}  // namespace mfd
#endif
