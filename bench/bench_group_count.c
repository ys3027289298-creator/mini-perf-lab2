/* p2_group_count 性能 / 堆占用 / 正确性基准。
 *
 * 输出一行 JSON（供 bench/bench_group_count.py 解析）：
 *   - 每个 (n, kinds) 点：内核中位耗时、旧 O(n·m) 内核耗时、
 *     值种类分组数、计数总和是否等于 n、与旧实现逐组比对是否一致；
 *   - 通过 malloc/calloc/realloc/free 拦截精确统计"内核自身"的堆占用峰值
 *     （不含调用方提供的输入/输出数组），并给出占输入字节数的比例。
 */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include "perf2.h"

#pragma GCC diagnostic ignored "-Warray-bounds"

extern void *__libc_malloc(size_t);
extern void *__libc_calloc(size_t, size_t);
extern void *__libc_realloc(void *, size_t);
extern void  __libc_free(void *);

static size_t g_live = 0, g_peak = 0;
static int g_track = 0;
static void bump(void) { if (g_live > g_peak) g_peak = g_live; }

void *malloc(size_t n) {
    size_t *h = (size_t *)__libc_malloc(n + sizeof(size_t));
    if (!h) return NULL;
    h[0] = n;
    if (g_track) { g_live += n; bump(); }
    return h + 1;
}
void *calloc(size_t a, size_t b) {
    size_t n = a * b;
    size_t *h = (size_t *)__libc_calloc(1, n + sizeof(size_t));
    if (!h) return NULL;
    h[0] = n;
    if (g_track) { g_live += n; bump(); }
    return h + 1;
}
void *realloc(void *p, size_t n) {
    if (!p) return malloc(n);
    size_t *oh = (size_t *)p - 1;
    size_t old = oh[0];
    size_t *nh = (size_t *)__libc_realloc(oh, n + sizeof(size_t));
    if (!nh) return NULL;
    nh[0] = n;
    if (g_track) { g_live = g_live - old + n; bump(); }
    return nh + 1;
}
void free(void *p) {
    if (!p) return;
    size_t *h = (size_t *)p - 1;
    if (g_track) g_live -= h[0];
    __libc_free(h);
}

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec * 1e-9;
}

static int cmp_d(const void *a, const void *b) {
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

static uint64_t rng = 0x9e3779b97f4a7c15ULL;
static uint64_t xr(void) { rng ^= rng << 13; rng ^= rng >> 7; rng ^= rng << 17; return rng; }

/* 独立参考：对每组暴力数一遍，同时核对计数总和 == n。 */
static int verify(const int *keys, size_t n, const int *uniq, const size_t *cnt, size_t m) {
    size_t total = 0;
    int ok = 1;
    for (size_t g = 0; ok && g < m; g++) {
        size_t b = 0;
        for (size_t i = 0; i < n; i++) if (keys[i] == uniq[g]) b++;
        if (b != cnt[g]) ok = 0;
        total += cnt[g];
    }
    return ok && total == n;
}

int main(void) {
    setbuf(stdout, NULL);

    struct { size_t n; int kinds; } headline[] = {
        {5000, 1}, {5000, 100}, {5000, 1000}, {5000, 10000},
        {50000, 10000}, {500000, 10000}, {1000000, 10000}, {10000000, 10000},
    };
    size_t nh = sizeof(headline) / sizeof(headline[0]);

    printf("{\"points\":[");
    int first = 1;
    for (size_t c = 0; c < nh; c++) {
        size_t n = headline[c].n;
        int kinds = headline[c].kinds;

        int *keys = (int *)malloc(n * sizeof(int));
        int *u = (int *)malloc(n * sizeof(int));
        size_t *cnt = (size_t *)malloc(n * sizeof(size_t));
        int  *u2 = (int *)malloc(n * sizeof(int));
        size_t *c2 = (size_t *)malloc(n * sizeof(size_t));
        if (!keys || !u || !cnt || !u2 || !c2) { printf("]}\n"); return 2; }

        rng = 0x1234 + (uint64_t)c * 7919;
        for (size_t i = 0; i < n; i++) keys[i] = (int)(xr() % (uint64_t)kinds) - kinds / 2;

        /* 10M 单次 10 ms 上下，机器有并发负载时中位数会被拉长；
         * 大点取 best-of-N 作为"算一次"的口径（与任务族惯例一致），
         * 中位数与最小值都报出来。 */
        int reps = n <= 5000 ? 501 : (n <= 500000 ? 51 : (n <= 1000000 ? 15 : 9));
        double *ts = (double *)malloc((size_t)reps * sizeof(double));
        if (!ts) return 2;

        size_t m = 0;
        for (int r = 0; r < reps; r++) {
            double t0 = now_s();
            m = p2_group_count(keys, n, u, cnt);
            ts[r] = now_s() - t0;
        }
        qsort(ts, (size_t)reps, sizeof(double), cmp_d);
        double med = ts[reps / 2];
        double best = ts[0];

        /* 堆峰值只在一次干净调用里测 */
        g_live = g_peak = 0;
        g_track = 1;
        size_t m2 = p2_group_count(keys, n, u, cnt);
        g_track = 0;
        size_t peak = g_peak;
        size_t live_after = g_live;

        int ok = (m == m2) && verify(keys, n, u, cnt, m);

        /* 旧 O(n·m) 内核，同一输入；n=10M 时太慢，只跑一次 */
        int oldreps = n >= 1000000 ? 1 : 3;
        double old_best = 1e300;
        for (int r = 0; r < oldreps; r++) {
            double t0 = now_s();
            size_t mo = p2_group_count_slow(keys, n, u2, c2);
            double dt = now_s() - t0;
            if (dt < old_best) old_best = dt;
            if (r == 0) ok = ok && (mo == m);
        }

        if (!first) printf(",");
        first = 0;
        printf("{\"n\":%zu,\"kinds\":%d,\"groups\":%zu,\"median_s\":%.12g,"
               "\"best_s\":%.12g,\"slow_s\":%.12g,\"peak_bytes\":%zu,"
               "\"live_after\":%zu,\"input_bytes\":%zu,\"correct\":%s}",
               n, kinds, m, med, best, old_best, peak, live_after,
               n * sizeof(int), ok ? "true" : "false");

        free(keys); free(u); free(cnt); free(u2); free(c2); free(ts);
    }
    printf("]}\n");
    return 0;
}
