// GX texture decoders -> RGBA8
#include <stdint.h>
#include <string.h>
static void c565(uint16_t v, uint8_t *o) { o[0] = (v >> 11 & 31) * 255 / 31; o[1] = (v >> 5 & 63) * 255 / 63; o[2] = (v & 31) * 255 / 31; o[3] = 255; }
static void c5a3(uint16_t v, uint8_t *o) {
    if (v & 0x8000) { o[0] = (v >> 10 & 31) * 255 / 31; o[1] = (v >> 5 & 31) * 255 / 31; o[2] = (v & 31) * 255 / 31; o[3] = 255; }
    else { o[0] = (v >> 8 & 15) * 17; o[1] = (v >> 4 & 15) * 17; o[2] = (v & 15) * 17; o[3] = (v >> 12 & 7) * 255 / 7; }
}
static uint16_t be16(const uint8_t *p) { return p[0] << 8 | p[1]; }
#define PUT(x, y) if ((x) < w && (y) < h) memcpy(out + ((y) * w + (x)) * 4, c, 4)
void dec_cmpr(const uint8_t *d, int w, int h, uint8_t *out) {
    for (int by = 0; by < h; by += 8) for (int bx = 0; bx < w; bx += 8)
        for (int s = 0; s < 4; s++, d += 8) {
            int ox = bx + (s & 1) * 4, oy = by + (s >> 1) * 4;
            uint16_t c0 = be16(d), c1 = be16(d + 2);
            uint8_t p[4][4]; c565(c0, p[0]); c565(c1, p[1]);
            if (c0 > c1) { for (int i = 0; i < 3; i++) { p[2][i] = (2 * p[0][i] + p[1][i]) / 3; p[3][i] = (p[0][i] + 2 * p[1][i]) / 3; } p[2][3] = p[3][3] = 255; }
            else { for (int i = 0; i < 3; i++) { p[2][i] = (p[0][i] + p[1][i]) / 2; p[3][i] = p[2][i]; } p[2][3] = 255; p[3][3] = 0; }
            for (int y = 0; y < 4; y++) for (int x = 0; x < 4; x++) {
                const uint8_t *c = p[(d[4 + y] >> (6 - 2 * x)) & 3];
                PUT(ox + x, oy + y);
            }
        }
}
void dec_rgba8(const uint8_t *d, int w, int h, uint8_t *out) {
    for (int by = 0; by < h; by += 4) for (int bx = 0; bx < w; bx += 4, d += 64)
        for (int y = 0; y < 4; y++) for (int x = 0; x < 4; x++) {
            int i = y * 4 + x; uint8_t c[4] = { d[i * 2 + 1], d[32 + i * 2], d[32 + i * 2 + 1], d[i * 2] };
            PUT(bx + x, by + y);
        }
}
// palfmt: 0 IA8, 1 RGB565, 2 RGB5A3 (16-bit entries); 3: 32-bit RGBA entries
static void palc(const uint8_t *pal, int palfmt, int i, uint8_t *c) {
    if (palfmt == 3) { memcpy(c, pal + i * 4, 4); return; }
    uint16_t v = be16(pal + i * 2);
    if (palfmt == 0) { c[0] = c[1] = c[2] = v & 255; c[3] = v >> 8; }
    else if (palfmt == 1) c565(v, c);
    else c5a3(v, c);
}
void dec_c4(const uint8_t *d, int w, int h, const uint8_t *pal, int palfmt, uint8_t *out) {
    for (int by = 0; by < h; by += 8) for (int bx = 0; bx < w; bx += 8, d += 32)
        for (int y = 0; y < 8; y++) for (int x = 0; x < 8; x++) {
            int v = d[y * 4 + x / 2]; v = (x & 1) ? (v & 15) : (v >> 4);
            uint8_t c[4]; palc(pal, palfmt, v, c); PUT(bx + x, by + y);
        }
}
void dec_c8(const uint8_t *d, int w, int h, const uint8_t *pal, int palfmt, uint8_t *out) {
    for (int by = 0; by < h; by += 4) for (int bx = 0; bx < w; bx += 8, d += 32)
        for (int y = 0; y < 4; y++) for (int x = 0; x < 8; x++) {
            uint8_t c[4]; palc(pal, palfmt, d[y * 8 + x], c); PUT(bx + x, by + y);
        }
}
// kind: 0 IA8, 1 RGB565, 2 RGB5A3
void dec_16(const uint8_t *d, int w, int h, int kind, uint8_t *out) {
    for (int by = 0; by < h; by += 4) for (int bx = 0; bx < w; bx += 4, d += 32)
        for (int y = 0; y < 4; y++) for (int x = 0; x < 4; x++) {
            uint16_t v = be16(d + (y * 4 + x) * 2); uint8_t c[4];
            if (kind == 0) { c[0] = c[1] = c[2] = v & 255; c[3] = v >> 8; } else if (kind == 1) c565(v, c); else c5a3(v, c);
            PUT(bx + x, by + y);
        }
}
