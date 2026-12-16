// Real-ESRGAN SRVGGNetCompact. Also compiled as C++ SIMD for the reference test.
// NHWC features. A thread reuses each float4 weight across four neighboring pixels.
#ifdef __METAL_VERSION__
#include <metal_stdlib>
using namespace metal;
#define MEMORY device
#define LOWER min
#define UPPER max
#else
#include <simd/simd.h>
using float4 = simd_float4;
#define MEMORY
#define LOWER simd_min
#define UPPER simd_max
#endif

struct Shape { int width, height, inputs, outputs; };

inline float4 activate(float4 x, float4 slope) {
    float4 zero = {0, 0, 0, 0};
    return UPPER(x, zero) + slope * LOWER(x, zero);
}

inline void convolve(MEMORY const float *src, MEMORY float4 *dst, MEMORY const float4 *params,
                     Shape s, int x, int y, int block) {
    const int w = s.width, h = s.height, n = s.inputs, groups = s.outputs / 4;
    if (x >= w || y >= h) return;
    int bias = groups * n * 9 + block;
    float4 a = params[bias], b = a, c = a, d = a;
    float4 slope = params[bias + groups];
    int k = block * n * 9;
    for (int j = y-1; j <= y+1; ++j) {
        for (int i = x-1; i <= x+1; ++i) {
            int p = (j * w + i) * n;
            bool left = i >= 0 && i < w, right = i + 1 < w;
            bool top = j >= 0 && j < h, bottom = j + 1 < h;
            for (int f = 0; f < n; ++f) {
                float4 v = params[k++];
                if (left && top) a += v * src[p + f];
                if (right && top) b += v * src[p + n + f];
                if (left && bottom) c += v * src[p + w*n + f];
                if (right && bottom) d += v * src[p + (w+1)*n + f];
            }
        }
    }
    int outIndex = (y * w + x) * groups + block;
    dst[outIndex] = activate(a, slope);
    if (x+1 < w) dst[outIndex + groups] = activate(b, slope);
    if (y+1 < h) {
        dst[outIndex + w*groups] = activate(c, slope);
        if (x+1 < w) dst[outIndex + (w+1)*groups] = activate(d, slope);
    }
}

#ifdef __METAL_VERSION__
kernel void xyncConv(device const float *src [[buffer(0)]], device float4 *dst [[buffer(1)]],
                     device const float4 *params [[buffer(2)]], constant Shape &s [[buffer(3)]],
                     uint3 pos [[thread_position_in_grid]]) {
    convolve(src, dst, params, s, int(pos.x)*2, int(pos.y)*2, int(pos.z));
}
#endif
