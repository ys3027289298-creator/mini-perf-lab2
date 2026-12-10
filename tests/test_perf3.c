#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdint.h>
#include <time.h>
#include "perf3.h"
#include "perf2.h"

extern unsigned long p3_malloc_calls;
extern unsigned long p3_calloc_calls;
extern unsigned long p3_realloc_calls;

static int fails = 0;

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec * 1e-9;
}

/* 双精度整数表示，用于 ULP 距离 */
static uint64_t bits_of(double x) {
    uint64_t b;
    memcpy(&b, &x, sizeof b);
    return b;
}
static double ulp_distance(double x, double y) {
    if (isnan(x) || isnan(y)) return (x == y) ? 0.0 : 1e300;
    if (x == y) return 0.0;
    uint64_t bx = bits_of(x), by = bits_of(y);
    /* 处理符号位，转为同号可比的有序整数 */
    if (bx >> 63) bx = ~bx + 1; else bx |= (uint64_t)1 << 63;
    if (by >> 63) by = ~by + 1; else by |= (uint64_t)1 << 63;
    return bx > by ? (double)(bx - by) : (double)(by - bx);
}

/* 逐项参考：均值一次、逐个 z 取最大（与 p2_zscore_max 同公式，仅把方差提到循环外） */
static double ref_zscore_max(const double *a, size_t n) {
    if (n < 2) return 0.0;
    double s = 0.0;
    for (size_t i = 0; i < n; i++) s += a[i];
    double m = s / (double)n;
    double ss = 0.0;
    for (size_t i = 0; i < n; i++) {
        double d = a[i] - m;
        ss += d * d;
    }
    double sd = sqrt(ss / (double)(n - 1));
    if (sd <= 0.0) return 0.0;
    double mx = 0.0;
    for (size_t i = 0; i < n; i++) {
        double z = (a[i] - m) / sd;
        if (z < 0.0) z = -z;
        if (z > mx) mx = z;
    }
    return mx;
}

static void check(const char *name, int ok) {
    printf("  [%s] %s\n", ok ? "PASS" : "FAIL", name);
    if (!ok) fails++;
}

int main(void) {
    setbuf(stdout, NULL);

    /* 1. 基本正确性：小样本手算 */
    double v[10] = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10};
    double got = p3_zscore_max(v, 10);
    double expect = ref_zscore_max(v, 10);
    printf("zmax 1..10: got %.15g ref %.15g (p2 slow %.15g)\n",
           got, expect, p2_zscore_max(v, 10));
    check("hand sample matches reference", ulp_distance(got, expect) <= 1.0);

    /* 2. 边界：0 个、1 个、2 个元素 */
    check("n=0 -> 0", p3_zscore_max(v, 0) == 0.0);
    check("n=1 -> 0", p3_zscore_max(v, 1) == 0.0);
    double two[2] = {3.0, 7.0};
    check("n=2 matches reference", ulp_distance(p3_zscore_max(two, 2),
                                                ref_zscore_max(two, 2)) <= 1.0);

    /* 3. 全部相同的数 -> 0（含正负零、负数、大数） */
    double c1[8], c2[8], c3[8];
    for (int i = 0; i < 8; i++) { c1[i] = 42.0; c2[i] = -1.25e9; c3[i] = 0.0; }
    check("constant positive -> 0", p3_zscore_max(c1, 8) == 0.0);
    check("constant negative large -> 0", p3_zscore_max(c2, 8) == 0.0);
    check("all zeros -> 0", p3_zscore_max(c3, 8) == 0.0);

    /* 4. 多组随机/规律数据，与逐项参考及 p2 慢实现比 ULP */
    srand(12345);
    int ulp_ok = 1, p2_ok = 1;
    for (int trial = 0; trial < 200; trial++) {
        size_t n = 2 + (size_t)(rand() % 5000);
        double *a = malloc(n * sizeof(double));
        int mode = trial % 4;
        for (size_t i = 0; i < n; i++) {
            switch (mode) {
            case 0: a[i] = (double)((i * 37 + trial) % 1000); break;
            case 1: a[i] = (double)(rand() % 2001) - 1000.0; break;
            case 2: a[i] = (double)((int)(i % 7) - 3) * 1e6 + (double)(i % 13) * 0.5; break;
            default: a[i] = sin((double)i * 0.01 + trial) * 1e4; break;
            }
        }
        double g = p3_zscore_max(a, n);
        double r = ref_zscore_max(a, n);
        double slow = p2_zscore_max(a, n);
        if (ulp_distance(g, r) > 1.0) { ulp_ok = 0; printf("    ULP fail n=%zu trial=%d g=%.17g r=%.17g d=%.0f\n", n, trial, g, r, ulp_distance(g, r)); }
        if (ulp_distance(g, slow) > 1.0) { p2_ok = 0; printf("    p2  fail n=%zu trial=%d\n", n, trial); }
        free(a);
    }
    check("200 trials within 1 ULP of reference", ulp_ok);
    check("200 trials within 1 ULP of p2 slow path", p2_ok);

    /* 5. 批量接口：k 条等长曲线 */
    size_t k = 16, n = 1000;
    double *data = malloc(k * n * sizeof(double));
    double *out = malloc(k * sizeof(double));
    for (size_t i = 0; i < k; i++)
        for (size_t j = 0; j < n; j++)
            data[i * n + j] = (double)(((i + 1) * (j + 7)) % 997) + (double)i;
    int rc = p3_zscore_max_batch(data, k, n, out);
    int batch_ok = (rc == 0);
    for (size_t i = 0; i < k && batch_ok; i++) {
        double r = ref_zscore_max(data + i * n, n);
        if (ulp_distance(out[i], r) > 1.0) batch_ok = 0;
    }
    check("batch k=16 matches per-series reference", batch_ok);

    /* 批量里混入常量曲线 -> 该条为 0，其余正常 */
    for (size_t j = 0; j < n; j++) data[3 * n + j] = 7.5;
    p3_zscore_max_batch(data, k, n, out);
    check("constant row inside batch -> 0", out[3] == 0.0);
    check("other rows still valid",
          ulp_distance(out[0], ref_zscore_max(data, n)) <= 1.0);

    /* n < 2 的批量返回 -1 且全置 0 */
    double tiny[4] = {1, 2, 3, 4};
    double o2[2] = {9, 9};
    check("batch n<2 returns -1", p3_zscore_max_batch(tiny, 2, 1, o2) == -1);
    check("batch n<2 zeroes output", o2[0] == 0.0 && o2[1] == 0.0);
    free(data);
    free(out);

    /* 6. 零堆分配：malloc 系列计数在调用前后不变 */
    size_t big = 200000;
    double *a = malloc(big * sizeof(double));
    for (size_t i = 0; i < big; i++) a[i] = (double)((i * 37) % 1000);
    unsigned long m0 = p3_malloc_calls, c0 = p3_calloc_calls, r0 = p3_realloc_calls;
    volatile double sink = p3_zscore_max(a, big);
    (void)sink;
    int single_noalloc = (p3_malloc_calls == m0 && p3_calloc_calls == c0 && p3_realloc_calls == r0);
    check("single: zero heap allocation", single_noalloc);

    size_t bk = 32;
    double *bd = malloc(bk * big * sizeof(double));
    double *bo = malloc(bk * sizeof(double));
    for (size_t i = 0; i < bk * big; i++) bd[i] = (double)((i * 37) % 1000);
    m0 = p3_malloc_calls; c0 = p3_calloc_calls; r0 = p3_realloc_calls;
    p3_zscore_max_batch(bd, bk, big, bo);
    int batch_noalloc = (p3_malloc_calls == m0 && p3_calloc_calls == c0 && p3_realloc_calls == r0);
    check("batch: zero heap allocation", batch_noalloc);
    free(a); free(bd); free(bo);

    /* 7. C 级耗时：5000 点预算 60 us */
    n = 5000;
    a = malloc(n * sizeof(double));
    for (size_t i = 0; i < n; i++) a[i] = (double)((i * 37) % 1000);
    p3_zscore_max(a, n);
    int reps = 200;
    double t0 = now_s();
    double acc = 0.0;
    for (int r = 0; r < reps; r++) acc += p3_zscore_max(a, n);
    double fast_us = (now_s() - t0) / reps * 1e6;

    t0 = now_s();
    for (int r = 0; r < 20; r++) acc += p2_zscore_max(a, n);
    double slow_us = (now_s() - t0) / 20 * 1e6;
    printf("C timing n=5000: fast %.2f us (budget 60), slow %.2f us, speedup %.1fx (acc=%g)\n",
           fast_us, slow_us, slow_us / fast_us, acc);
    check("C compute under 60 us at n=5000", fast_us <= 60.0);
    check("speedup >= 100x at n=5000", slow_us / fast_us >= 100.0);
    free(a);

    if (fails) { printf("\n%d FAILURE(S)\n", fails); return 1; }
    printf("\nall C tests passed\n");
    return 0;
}
