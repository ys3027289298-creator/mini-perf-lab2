/* p2_sliding_mean 的正确性与数值核查。
 *
 * 参照系是同一文件里的基线 p2_moving_avg：每个窗口从左到右直接相加
 * （即题目所说的"逐窗口相加"）。
 *
 * 核查内容：
 *   1. 手算小例与边界（w=1 / w=n / w=0 / w>n / n=0）；
 *   2. 整数输入（窗和严格落在 2^53 内，求和无舍入）时，快路径与基线
 *      逐位一致（ULP 距离 0，即"差不超过最后一位"的最严格解释），
 *      覆盖 w=8..1024 各档与多种生成器/种子/正负范围；
 *   3. 一般 double 随机数据下，相对误差保持在 1e-12 以内（滑动增量和的
 *      舍入噪声量级远小于此），并打印最大 ULP 距离供留档；
 *   4. 同一输入跑两次结果逐位相同（确定性）。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <math.h>
#include "perf2.h"

static int g_fail = 0;

#define CHECK(cond, ...) do { \
    if (!(cond)) { printf("FAIL: " __VA_ARGS__); printf("\n"); g_fail++; } \
} while (0)

static uint64_t rng_state = 0x123456789abcdef0ULL;
static double rnd_double(void) {
    uint64_t x = rng_state;
    x ^= x << 13; x ^= x >> 7; x ^= x << 17;
    rng_state = x;
    return (double)(x >> 11) * (1.0 / 9007199254740992.0);
}
static long rnd_int(long lo, long hi) {
    uint64_t x = rng_state;
    x ^= x << 13; x ^= x >> 7; x ^= x << 17;
    rng_state = x;
    return lo + (long)((x >> 11) % (uint64_t)(hi - lo + 1));
}

static long ulp_dist(double x, double y) {
    uint64_t ux, uy;
    memcpy(&ux, &x, 8); memcpy(&uy, &y, 8);
    if ((ux >> 63) != (uy >> 63)) {
        uint64_t ax = ux & 0x7fffffffffffffffULL, ay = uy & 0x7fffffffffffffffULL;
        return (long)(ax + ay + 1);
    }
    return (long)(ux > uy ? ux - uy : uy - ux);
}

/* 对照快路径与基线；integer_exact=1 时要求逐位一致。 */
static void compare_case(const double *a, size_t n, size_t w, int integer_exact,
                         const char *tag) {
    if (w == 0 || w > n) return;
    size_t m = n - w + 1;
    double *ref = (double *)malloc(m * sizeof(double));
    double *got = (double *)malloc(m * sizeof(double));
    double *got2 = (double *)malloc(m * sizeof(double));
    if (!ref || !got || !got2) { printf("OOM in test\n"); exit(2); }

    p2_moving_avg(a, n, w, ref);
    p2_sliding_mean(a, n, w, got);
    p2_sliding_mean(a, n, w, got2);

    long max_ulp = 0;
    double max_rel = 0.0, max_abs = 0.0;
    for (size_t i = 0; i < m; i++) {
        long d = ulp_dist(got[i], ref[i]);
        if (d > max_ulp) max_ulp = d;
        double ae = fabs(got[i] - ref[i]);
        if (ae > max_abs) max_abs = ae;
        double den = fabs(ref[i]) > 1.0 ? fabs(ref[i]) : 1.0;
        double re = ae / den;
        if (re > max_rel) max_rel = re;
        CHECK(got[i] == got2[i], "%s w=%zu i=%zu 非确定性", tag, w, i);
        if (integer_exact) {
            CHECK(got[i] == ref[i],
                  "%s w=%zu i=%zu 快路径 %.17g != 基线 %.17g (ULP=%ld)",
                  tag, w, i, got[i], ref[i], d);
        } else {
            CHECK(re <= 1e-12,
                  "%s w=%zu i=%zu 相对误差 %.3e 超界 (got=%.17g ref=%.17g)",
                  tag, w, i, re, got[i], ref[i]);
        }
    }
    if (integer_exact)
        printf("  [整数精确] %-22s n=%-7zu w=%-4zu m=%-7zu 逐位一致 maxULP=0\n",
               tag, n, w, m);
    else
        printf("  [浮点噪声] %-22s n=%-7zu w=%-4zu m=%-7zu maxULP=%-8ld "
               "maxAbs=%.3e maxRel=%.3e\n", tag, n, w, m, max_ulp, max_abs, max_rel);

    free(ref); free(got); free(got2);
}

static void hand_cases(void) {
    double v[10] = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10};
    double out[128];
    memset(out, 0x7f, sizeof(out));

    p2_sliding_mean(v, 10, 3, out);
    CHECK(out[0] == 2.0 && out[1] == 3.0 && out[2] == 4.0 && out[7] == 9.0,
          "手算 w=3: got %.1f %.1f %.1f ... %.1f", out[0], out[1], out[2], out[7]);

    p2_sliding_mean(v, 10, 1, out);
    for (int i = 0; i < 10; i++) CHECK(out[i] == v[i], "w=1 out[%d]", i);

    p2_sliding_mean(v, 10, 10, out);
    CHECK(out[0] == 5.5, "w=n 全局均值 got %.17g", out[0]);

    /* w>n / w=0 / n=0：不得写 out、不得崩溃 */
    double guard[4] = {111, 222, 333, 444};
    double dst[4] = {guard[0], guard[1], guard[2], guard[3]};
    p2_sliding_mean(v, 10, 11, dst);
    CHECK(dst[0] == 111 && dst[3] == 444, "w>n 不应写 out");
    p2_sliding_mean(v, 10, 0, dst);
    CHECK(dst[0] == 111, "w=0 不应写 out");
    p2_sliding_mean(v, 0, 3, dst);
    CHECK(dst[0] == 111, "n=0 不应写 out");

    /* 全常数整数 */
    double c[100];
    for (int i = 0; i < 100; i++) c[i] = 7.0;
    p2_sliding_mean(c, 100, 32, out);
    for (int i = 0; i < 69; i++) CHECK(out[i] == 7.0, "常数 7 w=32 out[%d]=%.17g", i, out[i]);
    printf("  [手算/边界] 全部通过\n");
}

int main(void) {
    setbuf(stdout, NULL);
    hand_cases();

    const size_t ws[] = {1, 2, 3, 7, 8, 16, 32, 33, 64, 128, 256, 512, 1000, 1024};

    /* 1) 题目同款生成器：(i*37)%%1000 的整数浮点，n=5000，窗口全档 */
    size_t n = 5000;
    double *a = (double *)malloc(n * sizeof(double));
    for (size_t i = 0; i < n; i++) a[i] = (double)((i * 37) % 1000);
    for (size_t k = 0; k < sizeof(ws) / sizeof(ws[0]); k++)
        compare_case(a, n, ws[k], 1, "mod37%1000");

    /* 2) 更大规模 + 多组整数分布/种子，保证窗和 < 2^53 */
    struct { const char *tag; long lo, hi; uint64_t seed; size_t nn; } gens[] = {
        {"rand[-1e6,1e6]", -1000000, 1000000, 101, 20000},
        {"rand[0,1e9]",     0, 1000000000L, 202, 20000},
        {"rand[-10,10]",   -10, 10, 303, 50000},
        {"mod100000",       0, 99999, 404, 100000},
    };
    for (unsigned g = 0; g < sizeof(gens) / sizeof(gens[0]); g++) {
        rng_state = gens[g].seed;
        size_t nn = gens[g].nn;
        double *b = (double *)malloc(nn * sizeof(double));
        for (size_t i = 0; i < nn; i++)
            b[i] = (gens[g].tag[0] == 'm') ? (double)((i * 100003u) % 100000u)
                                           : (double)rnd_int(gens[g].lo, gens[g].hi);
        size_t pick[] = {8, 32, 1024};
        for (unsigned k = 0; k < 3; k++)
            compare_case(b, nn, pick[k], 1, gens[g].tag);
        free(b);
    }
    free(a);

    /* 3) 一般 double 随机数据：误差门（非逐位，但保持在舍入噪声量级） */
    n = 5000;
    a = (double *)malloc(n * sizeof(double));
    rng_state = 999;
    for (size_t i = 0; i < n; i++) a[i] = rnd_double() * 1000.0;   /* [0,1000) */
    for (size_t k = 0; k < 8; k++) {
        static const size_t w8[] = {8, 16, 32, 64, 128, 256, 512, 1024};
        compare_case(a, n, w8[k], 0, "unif[0,1000)");
    }
    rng_state = 777;
    for (size_t i = 0; i < n; i++) a[i] = rnd_double() * 2.0 - 1.0; /* [-1,1) */
    for (size_t k = 0; k < 3; k++) {
        static const size_t ww[] = {32, 256, 1024};
        compare_case(a, n, ww[k], 0, "unif[-1,1)");
    }
    free(a);

    if (g_fail) { printf("\ntest_sliding: %d 项失败\n", g_fail); return 1; }
    printf("\ntest_sliding: 全部通过\n");
    return 0;
}
