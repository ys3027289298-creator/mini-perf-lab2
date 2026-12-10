/* p2_sliding_max 五条验收的 C 层核查。
 *
 * 题面五条：
 *   1) out[i] == max(a[i..i+w-1])（半开区间，恰好 w 个元素）；
 *   2) 输出个数 == n - w + 1；
 *   3) w == 1 时输出与原序列逐值相同；
 *   4) w 从 32 到 1024 每一档，前三条依旧成立；
 *   5) n=5000 监控序列上算一遍（C 内核，常驻缓冲，含 ctypes 无关的直接
 *      函数调用）中位数 <= 80 us。
 *
 * 题面症状的回归构造：w=32/1024 时，让第 w+1 个元素（真首窗之外的
 * 第一个位置，下标 w）成为严格最大值。正确首值是前 w 个的最大；
 * 把右端点写成闭区间 [i, i+w] 的 off-by-one 会把这个串入的最大值当首值。
 *
 * 参照系有两个独立实现：本文件内的 brute_max（逐窗口直接扫）与
 * perf2.c 里的基线 p2_moving_max（O(n*w)）。快路径与两者全量比对。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <time.h>
#include <math.h>
#include "perf2.h"

static int g_fail = 0;

#define CHECK(cond, ...) do { \
    if (!(cond)) { printf("FAIL: " __VA_ARGS__); printf("\n"); g_fail++; } \
} while (0)

static uint64_t rng_state = 0x123456789abcdef0ULL;
static uint64_t rng_u64(void) {
    uint64_t x = rng_state;
    x ^= x << 13; x ^= x >> 7; x ^= x << 17;
    rng_state = x;
    return x;
}
static double rnd_double(void) {
    return (double)(rng_u64() >> 11) * (1.0 / 9007199254740992.0);
}
static long rnd_int(long lo, long hi) {
    return lo + (long)((rng_u64() >> 11) % (uint64_t)(hi - lo + 1));
}

static double now_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

/* 独立暴力 oracle：窗口 [i, i+w)，与被测代码不共享实现。 */
static double brute_max(const double *a, size_t i, size_t w) {
    double m = a[i];
    for (size_t j = 1; j < w; j++)
        if (a[i + j] > m) m = a[i + j];
    return m;
}

/* 对一组序列跑快路径，并与两个参照逐点比对长度与值。 */
static void check_case(const double *a, size_t n, size_t w, const char *tag) {
    if (w == 0 || w > n) return;
    size_t m = n - w + 1;
    double *got = (double *)malloc(m * sizeof(double));
    double *ref_base = (double *)malloc(m * sizeof(double));
    double *got2 = (double *)malloc(m * sizeof(double) + 8 * sizeof(double));
    if (!got || !ref_base || !got2) { printf("OOM in test\n"); exit(2); }

    /* 越界哨兵：输出缓冲尾部放 4 个哨兵，调用后必须原样。 */
    double *canary = got2 + m;
    for (int k = 0; k < 4; k++) canary[k] = -1234567.0 + (double)k;

    p2_sliding_max(a, n, w, got);
    p2_moving_max(a, n, w, ref_base);
    p2_sliding_max(a, n, w, got2); /* 确定性：再跑一次 */

    for (size_t i = 0; i < m; i++) {
        double rb = brute_max(a, i, w);
        CHECK(got[i] == rb,
              "%s n=%zu w=%zu i=%zu 快路径 %.17g != 暴力 %.17g",
              tag, n, w, i, got[i], rb);
        CHECK(got[i] == ref_base[i],
              "%s n=%zu w=%zu i=%zu 快路径 %.17g != 基线 %.17g",
              tag, n, w, i, got[i], ref_base[i]);
        CHECK(got[i] == got2[i],
              "%s n=%zu w=%zu i=%zu 两次结果不一致（非确定性）", tag, n, w, i);
    }
    for (int k = 0; k < 4; k++)
        CHECK(canary[k] == -1234567.0 + (double)k,
              "%s n=%zu w=%zu 输出越界写了哨兵位置 %d", tag, n, w, k);

    free(got); free(ref_base); free(got2);
}

/* 题面症状回归：第 w 个下标（真首窗之外的第一个元素）是严格最大。 */
static void story_regression(size_t w) {
    size_t n = w + 12;
    double *a = (double *)malloc(n * sizeof(double));
    for (size_t i = 0; i < w; i++) a[i] = (double)(i + 1); /* 首窗 1..w，最大 w */
    a[w] = 1e9;                 /* 被 off-by-one 首窗 [0,w] 错误纳入的串入最大值 */
    for (size_t i = w + 1; i < n; i++) a[i] = 1.0;
    double out[16];
    p2_sliding_max(a, n, w, out);
    double buggy_first = brute_max(a, 0, w + 1); /* 即症状里“前 w+1 个的最大” */
    CHECK(out[0] == (double)w,
          "题面回归 w=%zu: 首值 %.17g，应为前 %zu 个的最大 %g（而非前 %zu 个的最大 %g）",
          w, out[0], w, (double)w, w + 1, buggy_first);
    CHECK(buggy_first == 1e9, "回归构造本身失效 w=%zu", w);

    /* 反过来：串入元素很小，首值仍必须等于首窗最大（普通情形不被多写污染）。 */
    a[w] = -1e9;
    p2_sliding_max(a, n, w, out);
    CHECK(out[0] == (double)w, "题面回归(小串入) w=%zu 首值 %.17g != %g",
          w, out[0], (double)w);
    free(a);
}

static void hand_and_edges(void) {
    int f0 = g_fail;
    double v[10] = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10};
    double out[128];
    memset(out, 0x7f, sizeof(out));

    p2_sliding_max(v, 10, 3, out);
    CHECK(out[0] == 3.0 && out[1] == 4.0 && out[6] == 9.0 && out[7] == 10.0,
          "手算 w=3: %.1f %.1f ... %.1f", out[0], out[1], out[7]);

    /* 第 3 条：w=1 与原序列逐值相同 */
    p2_sliding_max(v, 10, 1, out);
    for (int i = 0; i < 10; i++) CHECK(out[i] == v[i], "w=1 out[%d]=%.17g != %.17g", i, out[i], v[i]);

    /* w=n：唯一窗口是整段最大 */
    p2_sliding_max(v, 10, 10, out);
    CHECK(out[0] == 10.0, "w=n 应得全局最大 10，got %.17g", out[0]);

    /* w=0 / w>n / n=0：契约要求不写 out，守卫值保持 */
    double guard[4] = {111, 222, 333, 444};
    double dst[4] = {111, 222, 333, 444};
    p2_sliding_max(v, 10, 11, dst);
    CHECK(dst[0] == 111 && dst[3] == 444, "w>n 不应写 out");
    p2_sliding_max(v, 10, 0, dst);
    CHECK(dst[0] == 111 && dst[3] == 444, "w=0 不应写 out");
    p2_sliding_max(v, 0, 3, dst);
    CHECK(dst[0] == 111 && dst[3] == 444, "n=0 不应写 out");
    (void)guard;

    /* 全常数 / 含负数 / 全部相同最大值 */
    double c[100];
    for (int i = 0; i < 100; i++) c[i] = 7.0;
    p2_sliding_max(c, 100, 32, out);
    for (int i = 0; i < 69; i++) CHECK(out[i] == 7.0, "常数 w=32 out[%d]", i);
    double neg[8] = {-5, -2, -5, -2, -5, -1, -9, -3};
    p2_sliding_max(neg, 8, 3, out);
    /* 窗口: [-5,-2,-5]->-2; [-2,-5,-2]->-2; [-5,-2,-5]->-2;
     * [-2,-5,-1]->-1; [-5,-1,-9]->-1; [-1,-9,-3]->-1 */
    double expect[6] = {-2, -2, -2, -1, -1, -1};
    for (int i = 0; i < 6; i++) CHECK(out[i] == expect[i], "负数例 out[%d]=%.1g expect %.1g", i, out[i], expect[i]);
    printf("  [手算/边界/w=1] %s（累计失败 %d）\n", g_fail == f0 ? "全部通过" : "存在失败", g_fail - f0);
}

static void exhaustive_small(void) {
    int f0 = g_fail;
    /* 小序列：所有 w=1..n、多种形态全量比对（第 3 条在每个形态上都覆盖 w=1）。 */
    for (size_t n = 1; n <= 48; n++) {
        double *a = (double *)malloc(n * sizeof(double));
        for (size_t i = 0; i < n; i++) a[i] = (double)(i + 1);          /* 递增 */
        for (size_t w = 1; w <= n; w++) check_case(a, n, w, "increasing");
        for (size_t i = 0; i < n; i++) a[i] = (double)(n - i);          /* 递减 */
        for (size_t w = 1; w <= n; w++) check_case(a, n, w, "decreasing");
        for (size_t i = 0; i < n; i++) a[i] = (i % 2) ? -3.0 : 5.0;    /* 交替 */
        for (size_t w = 1; w <= n; w++) check_case(a, n, w, "alternating");
        for (size_t i = 0; i < n; i++) a[i] = 42.0;                     /* 常数 */
        for (size_t w = 1; w <= n; w++) check_case(a, n, w, "constant");
        rng_state = 0xABCDEF + n;
        for (size_t i = 0; i < n; i++) a[i] = (double)rnd_int(-1000, 1000); /* 随机整数 */
        for (size_t w = 1; w <= n; w++) check_case(a, n, w, "rand-int");
        for (size_t i = 0; i < n; i++) a[i] = rnd_double() * 100.0 - 50.0; /* 随机浮点 */
        for (size_t w = 1; w <= n; w++) check_case(a, n, w, "rand-double");
        free(a);
    }
    printf("  [小规模全 w=1..n × 6 形态] %s（本段失败 %d）\n",
           g_fail == f0 ? "全部通过" : "存在失败", g_fail - f0);
}

static void range_32_1024(void) {
    int f0 = g_fail;
    /* 第 4 条的 C 侧硬核查：n=1025（保证 w=1024 仍有 2 个输出），
     * w=32..1024 每一档都与两个参照逐点比对（993 档全量，无抽样）。 */
    size_t n = 1025;
    double *a = (double *)malloc(n * sizeof(double));
    for (size_t i = 0; i < n; i++) a[i] = (double)((i * 37) % 1000); /* 题面同款生成器 */
    for (size_t w = 32; w <= 1024; w++) check_case(a, n, w, "mod37-n1025-exhaustive");
    free(a);

    /* n=5000（bench 锚点规模）：全档边界 + 关键档，多生成器。 */
    n = 5000;
    a = (double *)malloc(n * sizeof(double));
    for (size_t i = 0; i < n; i++) a[i] = (double)((i * 37) % 1000);
    static const size_t ws[] = {1, 2, 31, 32, 33, 64, 127, 128, 256, 512, 999, 1000, 1023, 1024};
    for (unsigned k = 0; k < sizeof(ws) / sizeof(ws[0]); k++)
        check_case(a, n, ws[k], "mod37-n5000");

    struct { const char *tag; long lo, hi; uint64_t seed; } gens[] = {
        {"rand[-1e6,1e6]", -1000000, 1000000, 101},
        {"rand[0,1e9]",     0, 1000000000L, 202},
        {"rand[-10,10]",   -10, 10, 303},
    };
    size_t picks[] = {32, 33, 256, 1024};
    for (unsigned g = 0; g < sizeof(gens) / sizeof(gens[0]); g++) {
        rng_state = gens[g].seed;
        for (size_t i = 0; i < n; i++) a[i] = (double)rnd_int(gens[g].lo, gens[g].hi);
        for (unsigned k = 0; k < sizeof(picks) / sizeof(picks[0]); k++)
            check_case(a, n, picks[k], gens[g].tag);
    }
    rng_state = 999;
    for (size_t i = 0; i < n; i++) a[i] = rnd_double() * 1000.0;
    for (unsigned k = 0; k < sizeof(picks) / sizeof(picks[0]); k++)
        check_case(a, n, picks[k], "unif-double");
    free(a);
    printf("  [w=32..1024 全档(n=1025) + n=5000 多生成器] %s（本段失败 %d）\n",
           g_fail == f0 ? "全部通过" : "存在失败", g_fail - f0);
}

static void timing_gate(void) {
    int f0 = g_fail;
    /* 第 5 条：n=5000 题面同款序列，C 内核直接调用（缓冲常驻），
     * 每档 2001 次取中位数；门限 80 us，要求全档（含 32 与 1024）达标。 */
    size_t n = 5000;
    double *a = (double *)malloc(n * sizeof(double));
    double *out = (double *)malloc(n * sizeof(double));
    for (size_t i = 0; i < n; i++) a[i] = (double)((i * 37) % 1000);
    static const size_t ws[] = {32, 64, 128, 256, 512, 1024};
    int ok_all = 1;
    for (unsigned k = 0; k < sizeof(ws) / sizeof(ws[0]); k++) {
        size_t w = ws[k], m = n - w + 1;
        double *samp = (double *)malloc(2001 * sizeof(double));
        p2_sliding_max(a, n, w, out); /* 预热 */
        for (int r = 0; r < 2001; r++) {
            double t0 = now_sec();
            p2_sliding_max(a, n, w, out);
            samp[r] = (now_sec() - t0) * 1e6;
        }
        /* 插入排序取中位数（样本小，无需 qsort 比较器） */
        for (int i = 1; i < 2001; i++) {
            double key = samp[i]; int j = i - 1;
            while (j >= 0 && samp[j] > key) { samp[j + 1] = samp[j]; j--; }
            samp[j + 1] = key;
        }
        double med = samp[1000], mn = samp[0];
        int ok = med <= 80.0;
        if (!ok) ok_all = 0;
        printf("  [计时] n=%zu w=%4zu m=%5zu  median=%7.2f us  min=%6.2f us  门限80  %s\n",
               n, w, m, med, mn, ok ? "达标" : "不达标");
        CHECK(ok, "计时第 5 条 w=%zu 中位 %.2f us > 80", w, med);
        free(samp);
    }
    free(a); free(out);
    printf("  [第 5 条 80us] C 内核全档%s（本段失败 %d）\n",
           g_fail == f0 ? "达标" : "未达标", g_fail - f0);
    (void)ok_all;
}

int main(void) {
    setbuf(stdout, NULL);
    printf("== test_sliding_max：五条验收（C 层） ==\n");
    hand_and_edges();
    int f_story = g_fail;
    story_regression(32);
    story_regression(1024);
    printf("  [题面 off-by-one 回归 w=32/1024] %s（本段失败 %d）\n",
           g_fail == f_story ? "全部通过" : "存在失败", g_fail - f_story);
    exhaustive_small();
    range_32_1024();
    timing_gate();
    if (g_fail) {
        printf("\ntest_sliding_max: %d 项失败\n", g_fail);
        return 1;
    }
    printf("\ntest_sliding_max: 全部通过（五条齐）\n");
    return 0;
}
