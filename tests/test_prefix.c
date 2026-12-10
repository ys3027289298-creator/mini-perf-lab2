/* 前缀和验收测试：正确性（含负数/混合符号/边界）+ C 内核零分配证明。
 *
 * 构建时带 -Wl,--wrap=malloc,--wrap=calloc,--wrap=realloc：
 * 每次 p2_prefix_sum 调用前后比较分配计数，内核内部必须 0 次堆分配，
 * 即辅助内存峰值为 0（数据工作集只有输入 + 输出两份）。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stddef.h>
#include "perf2.h"

static int fails = 0;
#define CHECK(cond, msg) do { \
    if (!(cond)) { printf("FAIL: %s\n", msg); fails++; } \
    else { printf("  ok: %s\n", msg); } \
} while (0)

/* ---- malloc/calloc/realloc 计数（--wrap 拦截）---- */
static long g_alloc_calls = 0;
void *__real_malloc(size_t);
void *__real_calloc(size_t, size_t);
void *__real_realloc(void *, size_t);

void *__wrap_malloc(size_t n) { g_alloc_calls++; return __real_malloc(n); }
void *__wrap_calloc(size_t a, size_t b) { g_alloc_calls++; return __real_calloc(a, b); }
void *__wrap_realloc(void *p, size_t n) { g_alloc_calls++; return __real_realloc(p, n); }

/* 独立的逐项累加参考（测试侧另写一遍顺序递推，作为下标/顺序 oracle）。 */
static void ref_prefix(const double *a, size_t n, double *ref) {
    double s = 0.0;
    for (size_t i = 0; i < n; i++) { s += a[i]; ref[i] = s; }
}

static int same_bits(const double *x, const double *y, size_t n) {
    return memcmp(x, y, n * sizeof(double)) == 0;
}

int main(void) {
    setbuf(stdout, NULL);

    /* 预热 stdio / 分配器，避免首次 printf 的惰性分配污染计数 */
    printf("prefix test start\n");

    /* 1) 已知整数序列：1..10 的前缀和 1,3,...,55 */
    {
        double v[10] = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10};
        double ps[10];
        p2_prefix_sum(v, 10, ps);
        double expect[10] = {1, 3, 6, 10, 15, 21, 28, 36, 45, 55};
        CHECK(same_bits(ps, expect, 10), "1..10 prefix sums exact (last=55)");
        CHECK(ps[9] == 55.0, "last prefix equals 55");
    }

    /* 2) 边界：n=0 / n=1 不崩溃且语义正确 */
    {
        double a = 42.0, out = 0.0;
        p2_prefix_sum(&a, 0, &out);
        CHECK(out == 0.0, "n=0 leaves output untouched");
        p2_prefix_sum(&a, 1, &out);
        CHECK(out == 42.0, "n=1 output equals the only element");
        double z[2] = {0.0, -0.0};
        double zo[2];
        p2_prefix_sum(z, 2, zo);
        CHECK(zo[0] == 0.0 && zo[1] == 0.0, "zero / -0 inputs well-defined");
    }

    /* 3) 五千点：常规 / 全负数 / 混合符号，与独立顺序参考逐位一致 */
    const size_t n = 5000;
    double *a = malloc(n * sizeof(double));
    double *out = malloc(n * sizeof(double));
    double *ref = malloc(n * sizeof(double));
    CHECK(a && out && ref, "alloc 3 x 5000 doubles for test harness");
    if (a && out && ref) {
        /* 3a) 带符号的确定性模式 */
        for (size_t i = 0; i < n; i++)
            a[i] = (double)(((i * 37) % 2001) - 1000) * 0.001;
        ref_prefix(a, n, ref);
        p2_prefix_sum(a, n, out);
        CHECK(same_bits(out, ref, n), "5000 mixed-sign bit-exact vs sequential ref");
        CHECK(out[n - 1] == ref[n - 1], "mixed-sign final sum matches");

        /* 3b) 全负数 */
        for (size_t i = 0; i < n; i++)
            a[i] = -((double)((i * 37) % 1000) + 1.0);
        ref_prefix(a, n, ref);
        p2_prefix_sum(a, n, out);
        CHECK(same_bits(out, ref, n), "5000 all-negative bit-exact vs sequential ref");
        CHECK(out[0] == a[0] && out[n - 1] < 0.0, "all-negative first/last sign");

        /* 3c) 极端舍入序列：1 与 1 ulp 交错、大数抵消 */
        double adv[8] = {1.0, 2.2204460492503131e-16, 2.2204460492503131e-16,
                          1e20, -1e20, 1.0, -1.0, 1e-300};
        double adv_out[8], adv_ref[8];
        ref_prefix(adv, 8, adv_ref);
        p2_prefix_sum(adv, 8, adv_out);
        CHECK(same_bits(adv_out, adv_ref, 8), "adversarial rounding sequence exact");

        /* 4) 零分配证明：计时/计数窗口内内核不得调用堆分配 */
        g_alloc_calls = 0;
        p2_prefix_sum(a, n, out);
        long calls_inside = g_alloc_calls;
        CHECK(calls_inside == 0, "p2_prefix_sum performs zero heap allocations");

        /* 再来一次确认计数稳定 */
        g_alloc_calls = 0;
        p2_prefix_sum(a, n, out);
        CHECK(g_alloc_calls == 0, "second call also zero allocations");

        free(a); free(out); free(ref);
    }

    if (fails) {
        printf("%d CHECK(s) FAILED\n", fails);
        return 1;
    }
    printf("all prefix checks passed\n");
    return 0;
}
