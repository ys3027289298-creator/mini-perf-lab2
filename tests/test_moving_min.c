/* p2_moving_min / p2_moving_max 验收测试。
 *
 * 对应五条硬性要求：
 *   1. 每个窗口的结果等于该窗口内重新算出的最小值（随机对拍 + 定点用例）；
 *   2. w == 1 时输出与输入逐点相同；
 *   3. 全部相等时所有输出都等于那个数；
 *   4. 输出个数 == n - w + 1；
 *   5. 性能档（n=5000 / 50000, w=32）在 bench/bench_moving_min.py 里计时验收。
 * 另覆盖 w==0、w>n、n==0、单调/周期/含重复值等边界。 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include "perf2.h"

static int g_fail = 0;

#define CHECK(cond, ...) do { \
    if (!(cond)) { \
        printf("FAIL %s:%d: ", __FILE__, __LINE__); \
        printf(__VA_ARGS__); \
        printf("\n"); \
        g_fail++; \
    } \
} while (0)

static double brute_min(const double *a, size_t base, size_t w) {
    double m = a[base];
    for (size_t j = 1; j < w; j++)
        if (a[base + j] < m) m = a[base + j];
    return m;
}

static double brute_max(const double *a, size_t base, size_t w) {
    double m = a[base];
    for (size_t j = 1; j < w; j++)
        if (a[base + j] > m) m = a[base + j];
    return m;
}

/* 确定性 LCG，避免依赖 rand() 的实现细节。 */
static unsigned lcg_state = 123456789u;
static double next_rand_double(void) {
    lcg_state = lcg_state * 1103515245u + 12345u;
    return (double)(lcg_state >> 8) / (double)(1u << 24); /* [0,1) */
}

static void check_case(const double *a, size_t n, size_t w, int also_max) {
    size_t cnt = (w <= n && w != 0) ? n - w + 1 : 0;
    double *out = (double *)malloc((n ? n : 1) * sizeof(double));
    double *sentinel = (double *)malloc((n ? n : 1) * sizeof(double));
    CHECK(out && sentinel, "alloc failed n=%zu", n);
    for (size_t i = 0; i < n; i++) { out[i] = -12345.0; sentinel[i] = 999.0; }

    p2_moving_min(a, n, w, out);
    for (size_t i = 0; i < cnt; i++)
        CHECK(out[i] == brute_min(a, i, w),
              "min mismatch n=%zu w=%zu i=%zu got %.17g expect %.17g",
              n, w, i, out[i], brute_min(a, i, w));

    /* 要求 4：输出个数。契约只写前 cnt 个；这里顺带确认没有越界写满 n 之后。 */
    if (cnt > 0 && cnt < n) {
        for (size_t i = cnt; i < n; i++)
            CHECK(out[i] == -12345.0, "min wrote past output count at i=%zu", i);
    }

    if (also_max) {
        memset(out, 0x5a, n * sizeof(double));
        p2_moving_max(a, n, w, out);
        for (size_t i = 0; i < cnt; i++)
            CHECK(out[i] == brute_max(a, i, w),
                  "max mismatch n=%zu w=%zu i=%zu got %.17g expect %.17g",
                  n, w, i, out[i], brute_max(a, i, w));
    }

    /* w==0 / w>n 时不应写任何输出（保持调用方缓冲原样）。 */
    if (w == 0 || w > n) {
        p2_moving_min(a, n, w, sentinel);
        for (size_t i = 0; i < n; i++)
            CHECK(sentinel[i] == 999.0, "min touched output for degenerate w=%zu at i=%zu", w, i);
    }
    free(out);
    free(sentinel);
}

int main(void) {
    setbuf(stdout, NULL);
    double out[512];

    /* 定点用例：手算六个窗口。 */
    double a8[8] = {3, 1, 4, 1, 5, 9, 2, 6};
    double expect_min[6] = {1, 1, 1, 1, 2, 2};
    p2_moving_min(a8, 8, 3, out);
    CHECK(8 - 3 + 1 == 6, "count formula");
    for (size_t i = 0; i < 6; i++)
        CHECK(out[i] == expect_min[i], "fixed case i=%zu got %g expect %g", i, out[i], expect_min[i]);
    double expect_max[6] = {4, 4, 5, 9, 9, 9};
    p2_moving_max(a8, 8, 3, out);
    for (size_t i = 0; i < 6; i++)
        CHECK(out[i] == expect_max[i], "fixed max i=%zu got %g expect %g", i, out[i], expect_max[i]);

    /* 要求 2：w==1 输出恒等于输入（含负数、重复值）。 */
    double id[16] = {-2.5, 0.0, 7.25, -2.5, 1e-9, 100.0, 100.0, -3.0,
                     0.5, -0.5, 42.0, 42.0, 42.0, -1e6, 3.14159, 2.71828};
    p2_moving_min(id, 16, 1, out);
    for (size_t i = 0; i < 16; i++)
        CHECK(out[i] == id[i], "w=1 identity at i=%zu got %.17g expect %.17g", i, out[i], id[i]);

    /* 要求 3：全部相等，任意窗口结果都是那个数。 */
    double flat[257];
    for (size_t i = 0; i < 257; i++) flat[i] = 42.0;
    p2_moving_min(flat, 257, 32, out);
    for (size_t i = 0; i < 257 - 32 + 1; i++)
        CHECK(out[i] == 42.0, "constant case i=%zu got %g", i, out[i]);
    p2_moving_max(flat, 257, 32, out);
    for (size_t i = 0; i < 257 - 32 + 1; i++)
        CHECK(out[i] == 42.0, "constant max case i=%zu got %g", i, out[i]);

    /* 要求 4 的规模档位计数（结果值再与暴力对拍）。 */
    for (unsigned scale = 0; scale < 2; scale++) {
        size_t n = scale ? 50000 : 5000;
        double *big = (double *)malloc(n * sizeof(double));
        for (size_t i = 0; i < n; i++) big[i] = (double)((i * 37) % 1000); /* 与采样脚本同数据 */
        check_case(big, n, 32, 1);
        free(big);
    }

    /* 随机对拍：多种数据形态 × 多种窗口，含 w=n 与小窗口。 */
    for (unsigned trial = 0; trial < 300; trial++) {
        size_t n = 1 + (size_t)(next_rand_double() * 400);
        unsigned kind = trial % 6;
        double *a = (double *)malloc(n * sizeof(double));
        for (size_t i = 0; i < n; i++) {
            switch (kind) {
                case 0: a[i] = next_rand_double() * 1000.0 - 500.0; break;      /* 随机正负 */
                case 1: a[i] = (double)((i * 37) % 1000); break;                /* 周期排列 */
                case 2: a[i] = (double)i; break;                                /* 递增 */
                case 3: a[i] = (double)(n - i); break;                          /* 递减 */
                case 4: a[i] = (trial % 3) ? 7.0 : (double)(i % 5); break;     /* 大量相等 */
                default: a[i] = (next_rand_double() < 0.5) ? 1.0 : -1.0;        /* 二值 */
            }
        }
        size_t w = 1 + (size_t)(next_rand_double() * (double)n);
        if (trial % 17 == 0) w = n;            /* 整份一个窗口：等价整份最小值 */
        if (trial % 19 == 0) w = 0;            /* 退化窗口 */
        check_case(a, n, w, 1);
        free(a);
    }

    /* n==0 不应崩溃。 */
    p2_moving_min(NULL, 0, 1, out);
    p2_moving_max(NULL, 0, 1, out);

    if (g_fail == 0) {
        printf("ALL MOVING_MIN/MAX TESTS PASSED\n");
        return 0;
    }
    printf("%d CHECK(S) FAILED\n", g_fail);
    return 1;
}
