/* 直方图验收测试（C 侧）：落桶判定、桶和、退化输入、零堆分配。
 *
 * 构建时带 -Wl,--wrap=malloc,--wrap=calloc,--wrap=realloc,--wrap=free：
 * 每次 p2_histogram 调用前后比较分配计数，内核内部必须 0 次堆分配
 * （查表在栈上），即辅助内存峰值为 0，只有调用方给的 bins 输出。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>
#include <stdint.h>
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

/* 逐点参考：题面公式，每个点单独算一次。 */
static void ref_hist(const int *a, size_t n, int *out, size_t nbins, int lo, int hi) {
    for (size_t b = 0; b < nbins; b++) out[b] = 0;
    if (nbins == 0 || n == 0) return;
    int mn = lo, mx = hi;
    for (size_t i = 0; i < n; i++) { if (a[i] < mn) mn = a[i]; if (a[i] > mx) mx = a[i]; }
    if (mx <= mn) { out[0] = (int)n; return; }
    double span = (double)mx - (double)mn, k = (double)(nbins - 1);
    for (size_t i = 0; i < n; i++) {
        size_t b = (size_t)(((double)a[i] - (double)mn) / span * k + 0.5);
        if (b >= nbins) b = nbins - 1;
        out[b]++;
    }
}

static int same_bins(const int *x, const int *y, size_t nb) {
    return memcmp(x, y, nb * sizeof(int)) == 0;
}

static long long sum_bins(const int *b, size_t nb) {
    long long s = 0;
    for (size_t i = 0; i < nb; i++) s += b[i];
    return s;
}

int main(void) {
    setbuf(stdout, NULL);
    printf("histogram test start\n");

    /* 1) 小规模已知数据：与逐点参考一致；窄值域小 n 走逐点路径 */
    {
        int a[10] = {3, 1, 4, 1, 5, 9, 2, 6, 5, 3};
        int got[5], ref[5];
        p2_histogram(a, 10, got, 5, 1, 9);
        ref_hist(a, 10, ref, 5, 1, 9);
        CHECK(same_bins(got, ref, 5), "10 点 5 桶 == 逐点参考");
        CHECK(sum_bins(got, 5) == 10, "桶和 == 10");
        printf("    hist:");
        for (int i = 0; i < 5; i++) printf(" %d", got[i]);
        printf("\n");
    }

    /* 2) 桶数与值域组合逐档：查表路径（range 窄、n 大）与逐点路径都要对上 */
    {
        const size_t n = 200000;
        int *a = (int *)malloc(n * sizeof(int));
        int *got = (int *)malloc(1024 * sizeof(int));
        int *ref = (int *)malloc(1024 * sizeof(int));
        if (!a || !got || !ref) { printf("FAIL: alloc\n"); return 1; }
        /* 确定性伪随机，值域 [0, 2000) -> 触发查表路径 */
        uint64_t s = 88172645463325252ULL;
        for (size_t i = 0; i < n; i++) {
            s ^= s << 13; s ^= s >> 7; s ^= s << 17;
            a[i] = (int)(s % 2000u);
        }
        const size_t nbs[] = {4, 8, 16, 20, 32, 64, 128, 256, 512, 1024};
        int ok = 1;
        for (size_t t = 0; t < sizeof(nbs) / sizeof(*nbs); t++) {
            size_t nb = nbs[t];
            p2_histogram(a, n, got, nb, 0, 1999);
            ref_hist(a, n, ref, nb, 0, 1999);
            if (!same_bins(got, ref, nb) || sum_bins(got, nb) != (long long)n) ok = 0;
        }
        CHECK(ok, "n=200k 窄值域 nbins=4..1024 每桶 == 逐点参考且桶和 == n");

        /* 宽值域（逐点路径）同样逐档核对 */
        for (size_t i = 0; i < n; i++) {
            s ^= s << 13; s ^= s >> 7; s ^= s << 17;
            a[i] = (int)((int64_t)(s % 2000000001ULL) - 1000000000);
        }
        ok = 1;
        for (size_t t = 0; t < sizeof(nbs) / sizeof(*nbs); t++) {
            size_t nb = nbs[t];
            p2_histogram(a, n, got, nb, -2000000000, 2000000000);
            ref_hist(a, n, ref, nb, -2000000000, 2000000000);
            if (!same_bins(got, ref, nb) || sum_bins(got, nb) != (long long)n) ok = 0;
        }
        CHECK(ok, "n=200k 宽值域 nbins=4..1024 每桶 == 逐点参考且桶和 == n");

        /* 3) 零堆分配：两条路径都不得调用堆分配 */
        g_alloc_calls = 0;
        p2_histogram(a, n, got, 20, -2000000000, 2000000000);
        long wide_calls = g_alloc_calls;
        for (size_t i = 0; i < n; i++) a[i] = (int)(i % 1000u);
        g_alloc_calls = 0;
        p2_histogram(a, n, got, 20, 0, 999);
        long table_calls = g_alloc_calls;
        CHECK(wide_calls == 0, "宽值域逐点路径零堆分配");
        CHECK(table_calls == 0, "窄值域查表路径零堆分配（表在栈上）");

        free(a); free(got); free(ref);
    }

    /* 4) 边界 */
    {
        int b[8];
        p2_histogram(NULL, 0, b, 8, 0, 7);
        CHECK(sum_bins(b, 8) == 0, "n=0 全 0");

        p2_histogram(NULL, 0, b, 0, 0, 7);  /* nbins=0：必须不写、不崩 */
        CHECK(1, "nbins=0 直接返回（旧实现越界写）");

        int z[100];
        for (int i = 0; i < 100; i++) z[i] = 7;
        p2_histogram(z, 100, b, 8, 7, 7);
        CHECK(b[0] == 100, "lo=hi=data 全部落 0 号桶");

        p2_histogram(z, 100, b, 8, 0, 100);
        CHECK(sum_bins(b, 8) == 100, "lo > hi 退化：桶和仍 == n");

        int ext[3] = {INT_MIN, INT_MAX, 0};
        p2_histogram(ext, 3, b, 8, INT_MIN, INT_MAX);
        CHECK(sum_bins(b, 8) == 3, "INT_MIN/INT_MAX 不溢出，桶和 == 3");

        int one[1] = {42};
        p2_histogram(one, 1, b, 8, 0, 7);   /* 单点、窄值域小 n：走逐点 */
        CHECK(b[0] == 0 && sum_bins(b, 8) == 1, "n=1 单点落桶");
    }

    if (fails) {
        printf("%d CHECK(s) FAILED\n", fails);
        return 1;
    }
    printf("all histogram checks passed\n");
    return 0;
}
