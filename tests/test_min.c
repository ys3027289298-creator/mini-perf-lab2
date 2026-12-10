/* 最小值验收测试：正确性（含并列/边界/极值）+ C 内核零堆分配证明。
 *
 * 构建时带 -Wl,--wrap=malloc,--wrap=calloc,--wrap=realloc：
 * 每次 p2_min_int 调用前后比较分配计数，内核内部必须 0 次堆分配，
 * 即辅助内存峰值为 0（数据工作集只有输入本身）。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stddef.h>
#include <limits.h>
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

/* 独立逐元素参考：从头到尾一个个比。 */
static long ref_min(const int *a, size_t n) {
    if (!n) return 0;
    long m = a[0];
    for (size_t i = 1; i < n; i++) if (a[i] < m) m = a[i];
    return m;
}

static void check_same(const int *a, size_t n, const char *msg) {
    long got = p2_min_int(a, n);
    long want = ref_min(a, n);
    if (got != want) {
        printf("FAIL: %s (n=%zu got=%ld want=%ld)\n", msg, n, got, want);
        fails++;
    } else {
        printf("  ok: %s (n=%zu -> %ld)\n", msg, n, got);
    }
}

int main(void) {
    setbuf(stdout, NULL);
    printf("min test start\n");

    /* 1) 边界：n=0 / n=1，含 INT_MIN / INT_MAX */
    {
        int z[1] = {0};
        CHECK(p2_min_int(z, 0) == 0, "n=0 returns 0 (旧约定)");
        int one[1] = {42};
        CHECK(p2_min_int(one, 1) == 42, "n=1 single element");
        int mn[1] = {INT_MIN};
        CHECK(p2_min_int(mn, 1) == INT_MIN, "n=1 INT_MIN");
        int mx[1] = {INT_MAX};
        CHECK(p2_min_int(mx, 1) == INT_MAX, "n=1 INT_MAX");
        int two[2] = {INT_MAX, INT_MIN};
        CHECK(p2_min_int(two, 2) == INT_MIN, "INT_MAX/INT_MIN pair");
    }

    /* 2) 小规模已知序列：普通、全部相同、递增、递减、负数 */
    {
        int a[10] = {3, 1, 4, 1, 5, 9, 2, 6, 5, 3};
        CHECK(p2_min_int(a, 10) == 1, "mixed small sequence -> 1");
        int same[8] = {7, 7, 7, 7, 7, 7, 7, 7};
        CHECK(p2_min_int(same, 8) == 7, "all-equal returns that value");
        int asc[8] = {1, 2, 3, 4, 5, 6, 7, 8};
        CHECK(p2_min_int(asc, 8) == 1, "strictly increasing returns first");
        int desc[8] = {8, 7, 6, 5, 4, 3, 2, 1};
        CHECK(p2_min_int(desc, 8) == 1, "strictly decreasing returns last");
        int neg[6] = {-1, -7, -3, 0, 5, -2};
        CHECK(p2_min_int(neg, 6) == -7, "negatives");
        int dup[6] = {5, 5, 1, 5, 1, 5};
        CHECK(p2_min_int(dup, 6) == 1, "ties at the minimum");
    }

    /* 3) 各长度 0..65（覆盖 AVX2 32 路主循环、尾部、标量三种路径）×
     *    6 种形态，与独立逐元素参考完全一致 */
    size_t n = 5000;
    int *a = (int *)malloc(n * sizeof(int));
    int *ref = (int *)malloc(n * sizeof(int));
    CHECK(a && ref, "alloc scratch");
    if (a && ref) {
        const char *names[6] = {"pseudo-random", "all-equal", "increasing",
                                "decreasing", "sawtooth", "single-spike"};
        for (size_t len = 0; len <= 65; len++) {
            for (int kind = 0; kind < 6; kind++) {
                for (size_t i = 0; i < len; i++) {
                    int v;
                    switch (kind) {
                    case 0: v = (int)((i * 37 + 11) % 1000) - 500; break;
                    case 1: v = 12345; break;
                    case 2: v = (int)i; break;
                    case 3: v = (int)(len - i); break;
                    case 4: v = (int)(i % 7) * 3 - 10; break;
                    default: v = (i == len / 2) ? -99999 : 1000; break;
                    }
                    a[i] = v;
                }
                long got = p2_min_int(a, len);
                long want = ref_min(a, len);
                if (got != want) {
                    printf("FAIL: len=%zu kind=%s got=%ld want=%ld\n",
                           len, names[kind], got, want);
                    fails++;
                }
            }
        }
        CHECK(fails == 0, "lengths 0..65 x 6 shapes match element-wise ref");
    }

    /* 4) 五千点大规模：随机 / 全同 / 递增 / 递减 / 尖峰，逐元素参考 */
    if (a && ref) {
        for (size_t i = 0; i < n; i++) a[i] = (int)((i * 37 + 11) % 1000) - 499;
        check_same(a, n, "5000 pseudo-random");

        for (size_t i = 0; i < n; i++) a[i] = -42;
        check_same(a, n, "5000 all-equal");

        for (size_t i = 0; i < n; i++) a[i] = (int)i - 2000;
        check_same(a, n, "5000 strictly increasing");

        for (size_t i = 0; i < n; i++) a[i] = 3000 - (int)i;
        check_same(a, n, "5000 strictly decreasing");

        for (size_t i = 0; i < n; i++) a[i] = 100;
        a[n / 2] = -77777;
        check_same(a, n, "5000 single spike in the middle");

        /* 极值分布：INT_MIN / INT_MAX 混在随机值里 */
        for (size_t i = 0; i < n; i++) a[i] = (int)((i * 53) % 2001) - 1000;
        a[17] = INT_MAX;
        a[n - 3] = INT_MIN;
        check_same(a, n, "5000 with INT_MAX and INT_MIN");
    }

    /* 5) 与旧实现（qsort）逐值一致，且旧实现确实返回相同结果 */
    if (a && ref) {
        for (size_t i = 0; i < n; i++) a[i] = (int)((i * 37 + 11) % 1000) - 499;
        CHECK(p2_min_int(a, n) == p2_min_int_ref(a, n), "matches legacy qsort impl");
    }

    /* 6) 零分配证明：计时/计数窗口内内核不得调用堆分配 */
    if (a && ref) {
        for (size_t i = 0; i < n; i++) a[i] = (int)((i * 37 + 11) % 1000) - 499;
        g_alloc_calls = 0;
        long v = p2_min_int(a, n);
        CHECK(v == ref_min(a, n), "value correct in zero-alloc window");
        CHECK(g_alloc_calls == 0, "p2_min_int performs zero heap allocations");

        g_alloc_calls = 0;
        p2_min_int(a, n);
        CHECK(g_alloc_calls == 0, "second call also zero allocations");
    }

    if (a) free(a);
    if (ref) free(ref);

    if (fails) {
        printf("%d CHECK(s) FAILED\n", fails);
        return 1;
    }
    printf("all min checks passed\n");
    return 0;
}
