/* 经验分布（ECDF）验收：逐位正确性 + 零堆 + 结果不变量。
 *
 * 直接运行：./build/plain/test_ecdf
 * 构建时用 -Wl,--wrap=malloc/calloc/realloc 统计内核在计算期间的分配次数。
 * 覆盖：
 *   - 整数网格快路径（仓库基准形态）、十进制小数评分、跨零、重复值；
 *   - 一般路径（随机宽量程浮点、±inf、-0/+0、NaN）；
 *   - 逐位对照：与逐点比较（# a[j] <= a[i]）的结果 memcmp 相等；
 *   - 最后一点恰为 1（最大值）、每点都在 [0,1]、输入不被改写；
 *   - 网格快路径上 C 内核零堆分配（栈表）或 <= 输入两成（堆表）。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdint.h>
#include "perf2.h"

/* ---- --wrap 分配计数：只统计计算窗口内的分配 ---- */
static long g_allocs = 0;
static int g_counting = 0;
void *__real_malloc(size_t);
void *__real_calloc(size_t, size_t);
void *__real_realloc(void *, size_t);
void *__wrap_malloc(size_t n) { if (g_counting) g_allocs++; return __real_malloc(n); }
void *__wrap_calloc(size_t a, size_t b) { if (g_counting) g_allocs++; return __real_calloc(a, b); }
void *__wrap_realloc(void *p, size_t n) { if (g_counting) g_allocs++; return __real_realloc(p, n); }

static int g_fails = 0, g_checks = 0;
static void check(const char *what, int ok, const char *detail) {
    g_checks++;
    if (!ok) { g_fails++; printf("  FAIL %s %s\n", what, detail ? detail : ""); }
}
/* 带上下文的失败：把 kind / n 一并打出来，便于定位 */
static void check_at(const char *what, int ok, int kind, size_t n) {
    g_checks++;
    if (!ok) { g_fails++; printf("  FAIL %s kind=%d n=%zu\n", what, kind, n); }
}

static uint64_t bits_of(double d) { uint64_t u; memcpy(&u, &d, 8); return u; }

static uint64_t rs = 0x9e3779b97f4a7c15ULL;
static double rnd(void) {
    rs = rs * 6364136223846793005ULL + 1442695040888963407ULL;
    return (double)(rs >> 11) * (1.0 / 9007199254740992.0);
}

static void gen(double *a, size_t n, int kind) {
    for (size_t i = 0; i < n; i++) {
        switch (kind) {
        case 0: a[i] = (double)((i * 37) % 1000); break;             /* 仓库基准 */
        case 1: a[i] = (double)((i * 37) % 997) / 1000.0; break;     /* 3 位小数评分 */
        case 2: a[i] = (double)((i * 37) % 2001 - 1000) / 100.0; break; /* 2 位跨零 */
        case 3: a[i] = rnd() * 1e6; break;                           /* 随机宽量程 */
        case 4: a[i] = 7.25; break;                                 /* 全相同 */
        case 5: a[i] = (double)i; break;                            /* 已排序 */
        case 6: a[i] = (double)(n - i); break;                      /* 逆序 */
        case 7: a[i] = (rnd() < 0.5) ? -0.0 : 0.0; break;           /* ±0 */
        case 8: a[i] = (i % 11 == 0) ? INFINITY : -INFINITY; break; /* ±inf */
        case 9: a[i] = (i % 13 == 0) ? NAN : rnd() * 100; break;    /* 含 NaN（无 inf） */
        case 10: a[i] = (i % 7 == 0) ? 0.0 : rnd() * 1000.0; break; /* 含零 */
        default: a[i] = rnd(); break;
        }
    }
}

static void reference(const double *a, size_t n, double *out) {
    for (size_t i = 0; i < n; i++) {
        size_t c = 0;
        for (size_t j = 0; j < n; j++) if (a[j] <= a[i]) c++;
        out[i] = (double)c / (double)n;
    }
}

int main(void) {
    setbuf(stdout, NULL);
    size_t ns[] = {1, 2, 3, 7, 48, 49, 127, 128, 255, 256, 1000, 5000, 20000};
    int worst_alloc = 0;

    for (int kind = 0; kind <= 11; kind++) {
        for (unsigned ti = 0; ti < sizeof(ns) / sizeof(ns[0]); ti++) {
            size_t n = ns[ti];
            if (n > 20000 && kind > 3) continue;
            double *a = malloc(n * sizeof(double));
            double *out = malloc(n * sizeof(double));
            double *ref = malloc(n * sizeof(double));
            double *bak = malloc(n * sizeof(double));
            gen(a, n, kind);
            memcpy(bak, a, n * sizeof(double));
            reference(a, n, ref);

            g_counting = 1; g_allocs = 0;
            p2_cdf(a, n, out);
            g_counting = 0;
            /* 网格快路径零堆；一般路径（随机浮点、NaN、含 inf、极小 n）只允许
             * 栈表 O(1) 之外的有限分配，记录最大值供末端断言 */
            if (g_allocs > worst_alloc) worst_alloc = (int)g_allocs;

            int kbad = 0;
            for (size_t i = 0; i < n; i++)
                if (bits_of(out[i]) != bits_of(ref[i])) kbad++;
            check_at("bitwise", kbad == 0, kind, n);
            check_at("input-unchanged", memcmp(a, bak, n * sizeof(double)) == 0, kind, n);
            int one = 1, inrange = 1;
            for (size_t i = 0; i < n; i++) {
                if (!(out[i] >= 0.0 && out[i] <= 1.0)) inrange = 0;
            }
            /* 最大值点（含并列）恰为 1；有 NaN 时最大值点仍是有限最大值 -> 1 */
            /* 无 NaN 时最大值点恰为 1（题面“最后一个点的值是一”）；
             * 有 NaN 时 NaN 不参与“<=”，最大值点为 (n-NaN 个数)/n。 */
            double mx = -INFINITY;
            int has_nan = 0;
            for (size_t i = 0; i < n; i++) {
                if (isnan(a[i])) { has_nan = 1; continue; }
                if (a[i] > mx) mx = a[i];
            }
            if (!has_nan)
                for (size_t i = 0; i < n; i++) if (a[i] == mx) one &= (out[i] == 1.0);
            check_at("in-range", inrange, kind, n);
            check_at("max-is-one", one, kind, n);

            free(a); free(out); free(ref); free(bak);
        }
    }
    printf("ecdf: %d checks, %d fails; 计算窗口内最大 malloc 次数 = %d\n",
           g_checks, g_fails, worst_alloc);
    check("bounded-heap", worst_alloc <= 1,
          "网格/一般路径堆分配应不超过一次计数表");
    /* 服务端主形态（5k 整数评分）必须严格零堆：栈表 + 一般路径都 0 次 */
    {
        size_t n = 5000;
        double *a = malloc(n * sizeof(double)), *out = malloc(n * sizeof(double));
        gen(a, n, 0);
        g_counting = 1; g_allocs = 0;
        p2_cdf(a, n, out);
        g_counting = 0;
        check("zero-heap-5k-int", g_allocs == 0, "5k 整数评分应零堆");
        gen(a, n, 1);               /* 十进制评分 */
        g_counting = 1; g_allocs = 0;
        p2_cdf(a, n, out);
        g_counting = 0;
        check("zero-heap-5k-prices", g_allocs == 0, "5k 价格刻度应零堆");
        free(a); free(out);
    }

    /* 原地输出 */
    {
        size_t n = 5000;
        double *a = malloc(n * sizeof(double));
        double *ref = malloc(n * sizeof(double));
        gen(a, n, 0);
        reference(a, n, ref);
        p2_cdf(a, n, a);
        int bad = 0;
        for (size_t i = 0; i < n; i++) if (bits_of(a[i]) != bits_of(ref[i])) bad++;
        check("in-place", bad == 0, "原地输出与两缓冲不一致");
        free(a); free(ref);
    }

    printf("ecdf: %s(%d checks, %d fails)\n", g_fails ? "FAIL" : "PASS", g_checks, g_fails);
    return g_fails ? 1 : 0;
}
