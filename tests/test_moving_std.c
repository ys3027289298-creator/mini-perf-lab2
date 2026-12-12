/*
 * test_moving_std.c —— p2_moving_std 五项验收的 C 侧正确性测试。
 *
 * 覆盖任务书五项（一条不落）：
 *   1. 每个窗口的标准差 == 对该窗口独立重算的结果（仓库生成器全量对拍 +
 *      多组随机/边界/大偏移数据 fuzz，参考实现与优化前朴素版同构）；
 *   2. w == 1 时结果全为 0（长度 n）；
 *   3. w == n 时只输出一个值且等于整段样本标准差；
 *   4. 全部相同时结果全为 0（含 0 / 整数 / 0.5 / 0.1 / 大整数常数）；
 *   5. 性能门禁在 bench/bench_moving_std.c gate 中单独执行（5k/50k <= 120us）。
 * 另含 w>n、w==0 不写输出的契约与已知手算值。
 * 任意断言失败立即计数并最终以非零退出，供 make test / verify.sh / ASan 使用。
 */
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <string.h>
#include "perf2.h"

static int g_failures = 0;
static size_t g_checks = 0;

#define CHECK(cond, ...)                                                       \
    do {                                                                       \
        g_checks++;                                                            \
        if (!(cond)) {                                                         \
            g_failures++;                                                      \
            printf("  FAIL %s:%d: ", __FILE__, __LINE__);                      \
            printf(__VA_ARGS__);                                               \
            printf("\n");                                                      \
        }                                                                      \
    } while (0)

/* 与优化前 src/perf2.c 中 p2_moving_std 完全同构的逐窗参考（ddof=1）。 */
static void naive_moving_std(const double *a, size_t n, size_t w, double *out) {
    for (size_t i = 0; i + w <= n; i++) {
        double m = 0.0;
        for (size_t j = 0; j < w; j++) m += a[i + j];
        m /= (double)w;
        double s = 0.0;
        for (size_t j = 0; j < w; j++) {
            double d = a[i + j] - m;
            s += d * d;
        }
        out[i] = sqrt(s / (double)(w > 1 ? w - 1 : 1));
    }
}

/* xorshift64* 确定性随机，保证 fuzz 可复现。 */
static unsigned long long g_rng = 0x123456789abcdef0ULL;
static double rnd01(void) {
    unsigned long long x = g_rng;
    x ^= x >> 12; x ^= x << 25; x ^= x >> 27;
    g_rng = x;
    return (double)((x * 2545748361ULL) >> 11) / (double)(1ULL << 53);
}

static int close_enough(double got, double ref) {
    double scale = 1.0 + fabs(ref);
    double atol = 1e-12;
    double rtol = 1e-10;
    return fabs(got - ref) <= atol + rtol * scale;
}

static void compare_against_naive(const double *a, size_t n, size_t w, const char *tag) {
    size_t m = (w <= n && w > 0) ? n - w + 1 : 0;
    double *got = (double *)malloc((m ? m : 1) * sizeof(double));
    double *ref = (double *)malloc((m ? m : 1) * sizeof(double));
    CHECK(got && ref, "%s: malloc failed", tag);
    if (!got || !ref) { free(got); free(ref); return; }
    p2_moving_std(a, n, w, got);
    naive_moving_std(a, n, w, ref);
    double max_err = 0.0;
    for (size_t i = 0; i < m; i++) {
        double e = fabs(got[i] - ref[i]);
        if (e > max_err) max_err = e;
        if (!close_enough(got[i], ref[i])) {
            CHECK(0, "%s w=%zu i=%zu got=%.17g ref=%.17g err=%.3e",
                  tag, w, i, got[i], ref[i], e);
            if (g_failures > 20) { free(got); free(ref); return; }
        }
    }
    printf("  [对拍] %-22s n=%-5zu w=%-4zu windows=%-5zu max_err=%.3e\n",
           tag, n, w, m, max_err);
    free(got);
    free(ref);
}

int main(void) {
    setbuf(stdout, NULL);
    printf("== test_moving_std: 五项不变量 + fuzz 对拍 ==\n");

    /* ---- 已知手算值：1..10，w=3 时每个连续三元组样本标准差都是 1。
     * n=10,w=3 共 n-w+1=8 个窗口；w=5 共 6 个窗口（这里只检查首窗）。 ---- */
    double v[10] = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10};
    double o7[8];
    p2_moving_std(v, 10, 3, o7);
    for (size_t i = 0; i < 8; i++)
        CHECK(fabs(o7[i] - 1.0) < 1e-12, "1..10 w=3 out[%zu]=%.17g expect 1", i, o7[i]);
    printf("  [手算] 1..10 w=3 -> 8 个窗口标准差全为 1（got %.12f ...）\n", o7[0]);

    double o5[6];
    p2_moving_std(v, 10, 5, o5);
    double expect_w5 = sqrt(2.5); /* [1..5]: SS=10, /(5-1)=2.5 */
    CHECK(fabs(o5[0] - expect_w5) < 1e-12, "1..10 w=5 got=%.17g expect %.17g", o5[0], expect_w5);
    double o10[1];
    p2_moving_std(v, 10, 10, o10);
    double expect_w10 = sqrt(55.0 / 6.0); /* 样本方差 9.1666... */
    CHECK(fabs(o10[0] - expect_w10) < 1e-12, "1..10 w=10 got=%.17g expect %.17g", o10[0], expect_w10);
    printf("  [手算] w=5 -> %.12f (expect %.12f)；w=10 -> %.12f (expect %.12f)\n",
           o5[0], expect_w5, o10[0], expect_w10);

    /* ---- 判据 1：仓库生成器全量对拍（bench.py 同款数据） ---- */
    size_t n = 5000;
    double *xs = (double *)malloc(n * sizeof(double));
    for (size_t i = 0; i < n; i++) xs[i] = (double)((i * 37) % 1000);
    compare_against_naive(xs, n, 32, "generator(i*37)%1000");

    /* ---- 判据 2：w==1 全零且长度为 n ---- */
    double *z = (double *)malloc(n * sizeof(double));
    for (size_t i = 0; i < n; i++) z[i] = rnd01() * 100.0;
    double *o1w = (double *)malloc(n * sizeof(double));
    p2_moving_std(z, n, 1, o1w);
    for (size_t i = 0; i < n; i++) CHECK(o1w[i] == 0.0, "w=1 out[%zu]=%.3g not zero", i, o1w[i]);
    printf("  [判据2] w=1，n=%zu 个输出全部严格为 0\n", n);

    /* ---- 判据 3：w==n 只输出一个值且正确 ---- */
    double one[1];
    p2_moving_std(xs, n, n, one);
    double ref_one[1];
    naive_moving_std(xs, n, n, ref_one);
    CHECK(fabs(one[0] - ref_one[0]) <= 1e-12 * (1.0 + fabs(ref_one[0])),
          "w=n single got=%.17g ref=%.17g", one[0], ref_one[0]);
    printf("  [判据3] w=n，仅 1 个输出 std=%.6f（朴素参考 %.6f）\n", one[0], ref_one[0]);

    /* ---- 判据 4：常数序列全零（多种常数，含非整数与大整数） ---- */
    const double constants[] = {0.0, -0.0, 1.0, 7.0, 42.0, 0.5, 0.1,
                                1000000.0, 1234567.0, 1e12};
    for (size_t c = 0; c < sizeof(constants) / sizeof(constants[0]); c++) {
        double cv = constants[c];
        double *cc = (double *)malloc(2000 * sizeof(double));
        double *co = (double *)malloc(2000 * sizeof(double));
        for (size_t i = 0; i < 2000; i++) cc[i] = cv;
        p2_moving_std(cc, 2000, 32, co);
        for (size_t i = 0; i < 2000 - 32 + 1; i++)
            CHECK(co[i] == 0.0, "constant %.17g w=32 out[%zu]=%.3g", cv, i, co[i]);
        p2_moving_std(cc, 2000, 2000, co);
        CHECK(co[0] == 0.0, "constant %.17g w=n out=%.3g", cv, co[0]);
        p2_moving_std(cc, 2000, 1, co);
        for (size_t i = 0; i < 2000; i++)
            CHECK(co[i] == 0.0, "constant %.17g w=1 out[%zu]=%.3g", cv, i, co[i]);
        free(cc); free(co);
    }
    printf("  [判据4] 10 种常数（含 0.1 / 1e12）在 w=1/32/n 下全部严格为 0\n");

    /* ---- 判据 1 扩展：随机 fuzz，覆盖多种窗口与数据形态 ---- */
    g_rng = 0xabcdef1234567890ULL;
    for (int t = 0; t < 24; t++) {
        size_t nn = 1 + (size_t)(rnd01() * 1200);
        size_t ww = 1 + (size_t)(rnd01() * 96);
        if (ww > nn) ww = nn;
        double *a = (double *)malloc(nn * sizeof(double));
        int shape = t % 5;
        for (size_t i = 0; i < nn; i++) {
            switch (shape) {
            case 0: a[i] = (double)((i * 37 + t * 13) % 1000); break;
            case 1: a[i] = (rnd01() - 0.5) * 2000.0; break;
            case 2: a[i] = rnd01(); break;
            case 3: a[i] = rnd01() * 1e6; break;
            default: a[i] = 1e9 + (rnd01() - 0.5) * 2.0; break; /* 大偏移相消对抗 */
            }
        }
        if (ww == 1) {
            double *oo = (double *)malloc(nn * sizeof(double));
            p2_moving_std(a, nn, 1, oo);
            for (size_t i = 0; i < nn; i++) CHECK(oo[i] == 0.0, "fuzz w=1");
            free(oo);
        } else {
            compare_against_naive(a, nn, ww, "fuzz");
        }
        free(a);
    }

    /* ---- 契约：w>n 与 w==0 不写任何输出（金丝雀哨兵保持不变） ---- */
    double canary[4] = {12345.0, 23456.0, 34567.0, 45678.0};
    double guard[4] = {1.0, 2.0, 3.0, 4.0};
    p2_moving_std(guard, 3, 5, canary);
    for (size_t i = 0; i < 4; i++)
        CHECK(canary[i] == 12345.0 + 11111.0 * (double)i, "w>n wrote canary[%zu]=%.1f", i, canary[i]);
    p2_moving_std(guard, 3, 0, canary);
    for (size_t i = 0; i < 4; i++)
        CHECK(canary[i] == 12345.0 + 11111.0 * (double)i, "w=0 wrote canary[%zu]=%.1f", i, canary[i]);
    printf("  [契约] w>n / w==0 时不写输出，金丝雀完好\n");

    free(xs);
    free(z);
    free(o1w);

    printf("\n== test_moving_std: %zu 项检查，%d 项失败 ==\n", g_checks, g_failures);
    if (g_failures) {
        printf("test_moving_std FAILED\n");
        return 1;
    }
    printf("test_moving_std ALL PASS（五项正确性判据全部满足；性能门禁见 bench_moving_std gate）\n");
    return 0;
}
