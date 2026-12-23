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

#include <climits>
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

// The panel area whose pixels an image changed: [x0, x1) by [y0, y1), to the
// byte (2 pixels) across; empty until something changes.
struct Changed {
  int x0{INT_MAX}, y0{INT_MAX}, x1{0}, y1{0};
  bool empty() const { return this->x1 <= this->x0; }
};

namespace detail {

// Writes runs of one gray level, in image order, into a Panel4.
class RunWriter {
 public:
  RunWriter(const Panel4 &panel, Changed &changed) : p_(panel), changed_(changed) { this->start_row_(); }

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
      this->fill_(a, b, nibble);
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
      this->panel_y_ = row;
      this->row_ = this->p_.buffer + static_cast<size_t>(row) * this->p_.stride;
    }
  }

  // Panel columns a..b (inclusive) of the row to `nibble`: odd ends by halves,
  // the whole bytes between at once. Only what differs is written, and noted.
  void fill_(int a, int b, uint8_t nibble) {
    if (a & 1) {
      this->set_(a >> 1, static_cast<uint8_t>((this->row_[a >> 1] & 0xF0) | nibble));
      a++;
    }
    if (a <= b && !(b & 1)) {
      this->set_(b >> 1, static_cast<uint8_t>((this->row_[b >> 1] & 0x0F) | (nibble << 4)));
      b--;
    }
    if (a > b)
      return;
    const uint8_t value = static_cast<uint8_t>(nibble * 0x11);
    int first = a >> 1, last = b >> 1;
    while (first <= last && this->row_[first] == value)
      first++;
    if (first > last)
      return;
    while (this->row_[last] == value)
      last--;
    memset(this->row_ + first, value, static_cast<size_t>(last - first) + 1);
    this->note_(first, last);
  }

  void set_(int at, uint8_t value) {
    if (this->row_[at] == value)
      return;
    this->row_[at] = value;
    this->note_(at, at);
  }

  // Bytes first..last of the row changed.
  void note_(int first, int last) {
    Changed &c = this->changed_;
    if (first * 2 < c.x0)
      c.x0 = first * 2;
    if (last * 2 + 2 > c.x1)
      c.x1 = last * 2 + 2 < this->p_.width ? last * 2 + 2 : this->p_.width;
    if (this->panel_y_ < c.y0)
      c.y0 = this->panel_y_;
    if (this->panel_y_ + 1 > c.y1)
      c.y1 = this->panel_y_ + 1;
  }

  const Panel4 &p_;
  Changed &changed_;
  int panel_y_{0};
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
// `changed` gets the area that differs from what the buffer held. Returns false
// on a malformed, truncated or mismatched image (the buffer may then be partly
// written).
inline bool decode_qoi(const Panel4 &panel, const uint8_t *data, size_t size, Changed &changed) {
  changed = Changed{};
  static const size_t HEADER = 14, END = 8;
  if (size < HEADER + END || memcmp(data, "qoif", 4) != 0)
    return false;
  if (detail::be32(data + 4) != static_cast<uint32_t>(panel.width) ||
      detail::be32(data + 8) != static_cast<uint32_t>(panel.height))
    return false;
  const uint64_t total = static_cast<uint64_t>(panel.width) * panel.height;
  uint8_t seen[64][4] = {};
  uint8_t px[4] = {0, 0, 0, 255};
  detail::RunWriter out(panel, changed);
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
  // Decode the QOI image `data` into the display's framebuffer and mark what it
  // changed for the next update, so a toggled lock redraws just its key. The
  // whole panel is marked for the first image and after one that didn't decode.
  // (The driver still cleans the whole panel every `full_update_every` updates.)
  // False (with nothing marked) when the display isn't a grayscale one this can
  // write, or the image doesn't decode.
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
        (transform & esphome::it8951::TRANSFORM_SWAP_XY))
      return false;
    static bool whole = true;  // the panel may not show what the buffer holds
    Changed changed;
    if (!decode_qoi(panel, data, size, changed)) {
      whole = true;
      return false;
    }
    if (whole)
      changed = Changed{0, 0, panel.width, panel.height};
    whole = false;
    if (changed.empty())
      return true;
    // Widen what's marked already: an update may still be due.
    uint16_t &x_low = d.*(&Framebuffer::x_low_), &y_low = d.*(&Framebuffer::y_low_);
    uint16_t &x_high = d.*(&Framebuffer::x_high_), &y_high = d.*(&Framebuffer::y_high_);
    if (changed.x0 < x_low)
      x_low = static_cast<uint16_t>(changed.x0);
    if (changed.y0 < y_low)
      y_low = static_cast<uint16_t>(changed.y0);
    if (changed.x1 > x_high)
      x_high = static_cast<uint16_t>(changed.x1);
    if (changed.y1 > y_high)
      y_high = static_cast<uint16_t>(changed.y1);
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
