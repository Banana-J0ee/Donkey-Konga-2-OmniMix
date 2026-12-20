// Tiny software rasteriser for previewing stage models. Built as a shared library, used through ctypes.
#include <math.h>
#include <string.h>
#include <stdlib.h>

typedef struct { float x, y, z, w, u, v, r, g, b, a; } V;   // clip-space position + attributes

static void lerp(const V *a, const V *b, float t, V *o) {
    const float *pa = (const float *)a, *pb = (const float *)b; float *po = (float *)o;
    for (int i = 0; i < 10; i++) po[i] = pa[i] + (pb[i] - pa[i]) * t;
}

typedef struct { float sx, sy, z, iw, u, v, r, g, b, a; } S;

static void tri(const S *p0, const S *p1, const S *p2, const unsigned char *tex, int tw, int th,
                int mode, float *zbuf, unsigned char *img, int W, int H, int cull,
                const float *fog) {
    float area = (p1->sx - p0->sx) * (p2->sy - p0->sy) - (p2->sx - p0->sx) * (p1->sy - p0->sy);
    if (area == 0) return;
    if (cull == 1 && area > 0) return;
    if (cull == 2 && area < 0) return;
    float minx = fminf(p0->sx, fminf(p1->sx, p2->sx)), maxx = fmaxf(p0->sx, fmaxf(p1->sx, p2->sx));
    float miny = fminf(p0->sy, fminf(p1->sy, p2->sy)), maxy = fmaxf(p0->sy, fmaxf(p1->sy, p2->sy));
    int x0 = (int)floorf(minx), x1 = (int)ceilf(maxx), y0 = (int)floorf(miny), y1 = (int)ceilf(maxy);
    if (x0 < 0) x0 = 0; if (y0 < 0) y0 = 0; if (x1 > W - 1) x1 = W - 1; if (y1 > H - 1) y1 = H - 1;
    float inv = 1.0f / area;
    for (int y = y0; y <= y1; y++) {
        for (int x = x0; x <= x1; x++) {
            float px = x + 0.5f, py = y + 0.5f;
            float w0 = ((p1->sx - px) * (p2->sy - py) - (p2->sx - px) * (p1->sy - py)) * inv;
            float w1 = ((p2->sx - px) * (p0->sy - py) - (p0->sx - px) * (p2->sy - py)) * inv;
            float w2 = 1.0f - w0 - w1;
            if (w0 < 0 || w1 < 0 || w2 < 0) continue;
            float z = w0 * p0->z + w1 * p1->z + w2 * p2->z;
            int idx = y * W + x;
            if (z >= zbuf[idx]) continue;
            float iw = w0 * p0->iw + w1 * p1->iw + w2 * p2->iw;
            float rw = 1.0f / iw;
            float u = (w0 * p0->u + w1 * p1->u + w2 * p2->u) * rw;
            float v = (w0 * p0->v + w1 * p1->v + w2 * p2->v) * rw;
            float r = (w0 * p0->r + w1 * p1->r + w2 * p2->r) * rw;
            float g = (w0 * p0->g + w1 * p1->g + w2 * p2->g) * rw;
            float b = (w0 * p0->b + w1 * p1->b + w2 * p2->b) * rw;
            float a = (w0 * p0->a + w1 * p1->a + w2 * p2->a) * rw;
            if (tex) {
                u -= floorf(u); v -= floorf(v);
                int tx = (int)(u * tw), ty = (int)(v * th);
                if (tx >= tw) tx = tw - 1; if (ty >= th) ty = th - 1;
                const unsigned char *t = tex + (ty * tw + tx) * 4;
                r *= t[0] / 255.0f; g *= t[1] / 255.0f; b *= t[2] / 255.0f; a *= t[3] / 255.0f;
            }
            if (fog) {      // fog[0..2] colour, fog[3] near, fog[4] far (eye distance = rw)
                float f = (rw - fog[3]) / (fog[4] - fog[3]);
                if (f < 0) f = 0; if (f > 1) f = 1;
                r += (fog[0] - r) * f; g += (fog[1] - g) * f; b += (fog[2] - b) * f;
            }
            unsigned char *o = img + idx * 4;
            if (mode == 0) {
                o[0] = (unsigned char)(fminf(r, 1) * 255); o[1] = (unsigned char)(fminf(g, 1) * 255); o[2] = (unsigned char)(fminf(b, 1) * 255); o[3] = 255;
                zbuf[idx] = z;
            } else {
                if (a < 0.02f) continue;
                if (a > 1) a = 1;
                o[0] = (unsigned char)(o[0] + (fminf(r, 1) * 255 - o[0]) * a);
                o[1] = (unsigned char)(o[1] + (fminf(g, 1) * 255 - o[1]) * a);
                o[2] = (unsigned char)(o[2] + (fminf(b, 1) * 255 - o[2]) * a);
                o[3] = 255;
                if (a > 0.5f) zbuf[idx] = z;
            }
        }
    }
}

// verts: ntri*3 clip-space vertices. mode 0 opaque, 1 alpha. cull 0 none.
void raster(int ntri, const V *verts, const unsigned char *tex, int tw, int th, int mode,
            float *zbuf, unsigned char *img, int W, int H, int cull, const float *fog) {
    const float NEAR = 0.05f;
    for (int t = 0; t < ntri; t++) {
        const V *in = verts + t * 3;
        V poly[8]; int n = 0;
        for (int i = 0; i < 3; i++) {
            const V *a = in + i, *b = in + (i + 1) % 3;
            int ina = a->w > NEAR, inb = b->w > NEAR;
            if (ina) poly[n++] = *a;
            if (ina != inb) { float tt = (NEAR - a->w) / (b->w - a->w); lerp(a, b, tt, &poly[n++]); }
        }
        if (n < 3) continue;
        S s[8];
        for (int i = 0; i < n; i++) {
            float iw = 1.0f / poly[i].w;
            s[i].sx = (poly[i].x * iw * 0.5f + 0.5f) * W;
            s[i].sy = (1.0f - (poly[i].y * iw * 0.5f + 0.5f)) * H;
            s[i].z = poly[i].z * iw; s[i].iw = iw;
            s[i].u = poly[i].u * iw; s[i].v = poly[i].v * iw;
            s[i].r = poly[i].r * iw; s[i].g = poly[i].g * iw; s[i].b = poly[i].b * iw; s[i].a = poly[i].a * iw;
        }
        for (int i = 1; i < n - 1; i++) tri(&s[0], &s[i], &s[i + 1], tex, tw, th, mode, zbuf, img, W, H, cull, fog);
    }
}
