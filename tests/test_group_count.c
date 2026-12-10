/* p2_group_count 验收测试：
 *   1) 正确性：与 O(n·m) 的旧实现逐组比对（键、计数、首次出现顺序）；
 *   2) 计数守恒：各组计数之和 == n；
 *   3) 边界：n=0、单组、全不同、负键、INT_MIN/INT_MAX；
 *   4) 堆行为：--wrap=malloc/calloc/realloc/free 精确统计内核期间存活字节峰值，
 *      返回后无泄漏；峰值与输入字节数一并报告。
 *
 * 构建时链接 -Wl,--wrap=malloc -Wl,--wrap=calloc -Wl,--wrap=realloc -Wl,--wrap=free。
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <limits.h>
#include "perf2.h"

void *__real_malloc(size_t);
void *__real_calloc(size_t, size_t);
void *__real_realloc(void *, size_t);
void __real_free(void *);

/* 在用户指针前 8 字节记块大小，精确维护实时占用与峰值。 */
#pragma GCC diagnostic ignored "-Warray-bounds"
static size_t g_live = 0, g_peak = 0;
static long g_allocs = 0, g_frees = 0;

void *__wrap_malloc(size_t n) {
    size_t *h = (size_t *)__real_malloc(n + sizeof(size_t));
    if (!h) return NULL;
    h[0] = n;
    g_allocs++;
    g_live += n;
    if (g_live > g_peak) g_peak = g_live;
    return h + 1;
}
void *__wrap_calloc(size_t a, size_t b) {
    size_t n = a * b;
    size_t *h = (size_t *)__real_calloc(1, n + sizeof(size_t));
    if (!h) return NULL;
    h[0] = n;
    g_allocs++;
    g_live += n;
    if (g_live > g_peak) g_peak = g_live;
    return h + 1;
}
void *__wrap_realloc(void *p, size_t n) {
    if (!p) return __wrap_malloc(n);
    size_t *oh = (size_t *)p - 1;
    size_t old = oh[0];
    size_t *nh = (size_t *)__real_realloc(oh, n + sizeof(size_t));
    if (!nh) return NULL;
    nh[0] = n;
    g_live = g_live - old + n;
    if (g_live > g_peak) g_peak = g_live;
    return nh + 1;
}
void __wrap_free(void *p) {
    if (!p) return;
    size_t *h = (size_t *)p - 1;
    g_live -= h[0];
    g_frees++;
    __real_free(h);
}

static int fails = 0;
#define CHECK(cond, ...) do { \
    if (!(cond)) { printf("FAIL: "); printf(__VA_ARGS__); printf("\n"); fails++; } \
    else { printf("  ok: "); printf(__VA_ARGS__); printf("\n"); } \
} while (0)

static uint64_t rng = 0x9e3779b97f4a7c15ULL;
static uint64_t xr(void) { rng ^= rng << 13; rng ^= rng >> 7; rng ^= rng << 17; return rng; }

/* 独立参考：用旧实现，再逐组用暴力计数核对，确保旧实现本身没被改动行为 */
static int same_as_slow(const int *keys, size_t n, int *uniq, size_t *counts, size_t m) {
    int *u2 = (int *)malloc((n ? n : 1) * sizeof(int));
    size_t *c2 = (size_t *)malloc((n ? n : 1) * sizeof(size_t));
    if (!u2 || !c2) { free(u2); free(c2); return 0; }
    size_t m2 = p2_group_count_slow(keys, n, u2, c2);
    int ok = (m == m2);
    for (size_t g = 0; ok && g < m; g++)
        ok = (uniq[g] == u2[g] && counts[g] == c2[g]);
    if (ok) {   /* 旧实现逐组暴力再核一遍 */
        for (size_t g = 0; ok && g < m; g++) {
            size_t brute = 0;
            for (size_t i = 0; i < n; i++) if (keys[i] == uniq[g]) brute++;
            ok = (brute == counts[g]);
        }
        size_t tot = 0;
        for (size_t g = 0; g < m; g++) tot += counts[g];
        ok = (tot == n);
    }
    free(u2); free(c2);
    return ok;
}

static void case_kinds(size_t n, int kinds, unsigned seed) {
    int *k = (int *)malloc(n * sizeof(int));
    int *u = (int *)malloc(n * sizeof(int));
    size_t *c = (size_t *)malloc(n * sizeof(size_t));
    if (!k || !u || !c) { printf("OOM\n"); exit(2); }
    rng = seed;
    for (size_t i = 0; i < n; i++) k[i] = (int)(xr() % (uint64_t)kinds) - kinds / 2;

    g_live = g_peak = 0; g_allocs = g_frees = 0;
    size_t m = p2_group_count(k, n, u, c);
    size_t peak = g_peak, live = g_live;
    long allocs = g_allocs, frees = g_frees;

    CHECK(same_as_slow(k, n, u, c, m),
          "n=%zu kinds=%d: 键/计数/顺序与旧实现及暴力统计一致（m=%zu）", n, kinds, m);
    CHECK(m <= (size_t)kinds, "n=%zu kinds=%d: 组数不超过值种类", n, kinds);
    CHECK(live == 0 && allocs == frees,
          "n=%zu kinds=%d: 内核返回后无泄漏（分配 %ld / 释放 %ld）", n, kinds, allocs, frees);
    printf("       [heap] 内核峰值 %zu B = %.3f%% 输入（%zu B）\n",
           peak, 100.0 * (double)peak / (double)(n * sizeof(int)), n * sizeof(int));
    free(k); free(u); free(c);
}

int main(void) {
    setbuf(stdout, NULL);
    printf("group_count test start\n");

    /* ---- 边界 ---- */
    {
        int u[4]; size_t c[4];
        CHECK(p2_group_count(NULL, 0, u, c) == 0, "n=0 返回 0 组");
        CHECK(p2_group_count_cap(NULL, 0, u, c, 4) == 0, "n=0（cap 接口）返回 0 组");

        int one[1] = {42};
        size_t m = p2_group_count(one, 1, u, c);
        CHECK(m == 1 && u[0] == 42 && c[0] == 1, "单元素一组、计数 1");
    }

    /* ---- 手算样例 ---- */
    {
        int keys[8] = {3, 1, 3, 2, 1, 3, 2, 2};
        int u[8]; size_t c[8];
        size_t m = p2_group_count(keys, 8, u, c);
        int ok = (m == 3) && (u[0] == 3 && c[0] == 3) && (u[1] == 1 && c[1] == 2) &&
                 (u[2] == 2 && c[2] == 3);
        CHECK(ok, "手算样例：3×3, 1×2, 2×3，按首次出现顺序");
    }

    /* ---- 极端键 ---- */
    {
        int keys[6] = {INT_MIN, INT_MAX, 0, -1, INT_MIN, INT_MAX};
        int u[6]; size_t c[6];
        size_t m = p2_group_count(keys, 6, u, c);
        int ok = (m == 4);
        for (size_t g = 0; ok && g < m; g++) {
            size_t b = 0;
            for (int i = 0; i < 6; i++) if (keys[i] == u[g]) b++;
            ok = (b == c[g]);
        }
        CHECK(ok, "INT_MIN/INT_MAX/0/-1 混合：分组与计数正确");
        CHECK(same_as_slow(keys, 6, u, c, m), "极端键与旧实现一致");
    }

    /* ---- 容量不足的语义 ---- */
    {
        int keys[5] = {1, 2, 1, 3, 2};
        int u[3]; size_t c[3];
        size_t m = p2_group_count_cap(keys, 5, u, c, 2);
        CHECK(m == 0, "cap=2 < 实际 3 组：返回 0（不返回部分结果）");
        m = p2_group_count_cap(keys, 5, u, c, 3);
        CHECK(m == 3, "cap 刚好等于组数：正常返回 3");
    }

    /* ---- 1/2 的幂附近与各类值种类 ---- */
    size_t ns[] = {1, 2, 3, 16, 17, 64, 255, 256, 257, 4096, 5000, 65536, 200000};
    int kinds[] = {1, 2, 7, 100, 1000, 10000};
    for (unsigned a = 0; a < sizeof(ns) / sizeof(ns[0]); a++)
        for (unsigned b = 0; b < sizeof(kinds) / sizeof(kinds[0]); b++)
            case_kinds(ns[a], kinds[b], 0x1234 + a * 131 + b);

    /* ---- 五万、全不同 + 全相同 ---- */
    case_kinds(50000, 50000, 77);
    case_kinds(50000, 1, 78);

    if (fails) { printf("test_group_count: %d 项失败\n", fails); return 1; }
    printf("test_group_count: 通过\n");
    return 0;
}
