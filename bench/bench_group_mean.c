/* p2_group_mean 性能与堆占用基准。
 *
 * 通过拦截 malloc/calloc/realloc/free 统计 p2_group_mean 运行期的
 * 实时堆占用与峰值（只统计 C 函数内部的工作内存）。
 * 同时保留旧版 O(n·m) 实现做同口径对比，算加速比。
 */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <time.h>
#include "perf2.h"

/* 拦截器故意在用户指针前 8 字节读块大小，触发 GCC 的越界静态告警，压掉。 */
#pragma GCC diagnostic ignored "-Warray-bounds"

/* ---------- 堆占用拦截 ---------- */
/* 每次申请加 8 字节头记录块大小，精确维护实时占用 g_live 与峰值 g_peak，
   统计的是同一时刻真正持有的堆字节（工作内存），而非累计申请量。 */
extern void *__libc_malloc(size_t);
extern void *__libc_calloc(size_t, size_t);
extern void *__libc_realloc(void *, size_t);
extern void  __libc_free(void *);

static size_t g_live = 0, g_peak = 0;
static int g_track = 0;

static void bump(void) { if (g_live > g_peak) g_peak = g_live; }

void *malloc(size_t n) {
    size_t *h = __libc_malloc(n + sizeof(size_t));
    if (!h) return NULL;
    h[0] = n;
    if (g_track) { g_live += n; bump(); }
    return h + 1;
}
void *calloc(size_t a, size_t b) {
    size_t n = a * b;
    size_t *h = __libc_calloc(1, n + sizeof(size_t));
    if (!h) return NULL;
    h[0] = n;
    if (g_track) { g_live += n; bump(); }
    return h + 1;
}
void *realloc(void *p, size_t n) {
    if (!p) return malloc(n);
    size_t *oh = (size_t *)p - 1;
    size_t oldn = oh[0];
    size_t *nh = __libc_realloc(oh, n + sizeof(size_t));
    if (!nh) return NULL;
    nh[0] = n;
    if (g_track) { g_live = g_live - oldn + n; bump(); }
    return nh + 1;
}
void free(void *p) {
    if (!p) return;
    unsigned char *base = (unsigned char *)p - sizeof(size_t);
    size_t oldn = *(size_t *)base;
    if (g_track) g_live -= oldn;
    __libc_free(base);
}

/* ---------- 旧版实现（工单描述的慢路径，逐组线性扫描 + O(n) calloc） ---------- */
static double old_group_mean(const int *keys, const double *vals, size_t n,
                             int *uniq, double *means) {
    size_t m = 0;
    size_t *cnt = (size_t *)calloc(n ? n : 1, sizeof(size_t));
    if (!cnt) return 0.0;
    for (size_t i = 0; i < n; i++) {
        size_t f = m;
        for (size_t j = 0; j < m; j++) if (uniq[j] == keys[i]) { f = j; break; }
        if (f == m) { uniq[m] = keys[i]; means[m] = 0; cnt[m] = 0; m++; }
        means[f] += vals[i];
        cnt[f]++;
    }
    for (size_t j = 0; j < m; j++) if (cnt[j]) means[j] /= (double)cnt[j];
    free(cnt);
    return (double)m;
}

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec * 1e-9;
}

static uint64_t rng_state = 0x123456789abcdefULL;
static uint64_t xrnd(void) {
    uint64_t x = rng_state;
    x ^= x << 13; x ^= x >> 7; x ^= x << 17;
    rng_state = x;
    return x;
}

int main(void) {
    setbuf(stdout, NULL);

    struct { size_t n; int m; } cases[] = {
        { 200000, 1 }, { 200000, 100 }, { 200000, 1000 }, { 200000, 10000 },
    };
    size_t ncase = sizeof(cases) / sizeof(cases[0]);

    printf("%-12s %-8s %-14s %-14s %-10s %-12s %-10s\n",
           "n", "m档", "新实现(us)", "旧实现(us)", "加速比", "堆峰值(B)", "堆/输入");
    printf("--------------------------------------------------------------------------------\n");

    for (size_t c = 0; c < ncase; c++) {
        size_t n = cases[c].n;
        int m = cases[c].m;
        int *keys = malloc(n * sizeof(int));
        double *vals = malloc(n * sizeof(double));
        int *u1 = malloc(n * sizeof(int)), *u2 = malloc(n * sizeof(int));
        double *mu1 = malloc(n * sizeof(double)), *mu2 = malloc(n * sizeof(double));
        for (size_t i = 0; i < n; i++) {
            keys[i] = (int)(xrnd() % (uint64_t)m) - m / 2;
            vals[i] = (double)(xrnd() % 100000) / 37.0 - 1000.0;
        }

        /* 新实现计时（多轮取最好）+ 堆峰值 */
        double best_new = 1e9;
        g_peak = 0; g_live = 0;
        for (int r = 0; r < 7; r++) {
            g_track = 1;
            double t0 = now_s();
            p2_group_mean(keys, vals, n, u1, mu1);
            double t1 = now_s();
            g_track = 0;
            if (t1 - t0 < best_new) best_new = t1 - t0;
        }

        /* 旧实现计时（m=10000 时 O(n·m) 太慢，少跑几轮） */
        double best_old = 1e9;
        int rounds = (m >= 10000) ? 1 : (m >= 1000 ? 3 : 7);
        for (int r = 0; r < rounds; r++) {
            double t0 = now_s();
            old_group_mean(keys, vals, n, u2, mu2);
            double t1 = now_s();
            if (t1 - t0 < best_old) best_old = t1 - t0;
        }

        /* 结果一致性 */
        size_t g1 = (size_t)p2_group_mean(keys, vals, n, u1, mu1);
        size_t g2 = (size_t)old_group_mean(keys, vals, n, u2, mu2);
        int ok = (g1 == g2);
        for (size_t i = 0; i < g1 && ok; i++)
            ok = (u1[i] == u2[i]) && (mu1[i] == mu2[i]);

        size_t input_bytes = n * (sizeof(int) + sizeof(double));
        printf("%-12zu %-8d %-14.2f %-14.2f %-10.1f %-12zu %-9.3f%% %s\n",
               n, m, best_new * 1e6, best_old * 1e6,
               best_old / best_new, g_peak,
               100.0 * (double)g_peak / (double)input_bytes,
               ok ? "OK" : "MISMATCH");

        free(keys); free(vals); free(u1); free(u2); free(mu1); free(mu2);
    }

    /* ---------- 一千万条 ---------- */
    printf("\n--- 一千万条 (n=10,000,000, m=10000) ---\n");
    size_t n = 10000000;
    int *keys = malloc(n * sizeof(int));
    double *vals = malloc(n * sizeof(double));
    int *u = malloc(n * sizeof(int));
    double *mu = malloc(n * sizeof(double));
    for (size_t i = 0; i < n; i++) {
        keys[i] = (int)(xrnd() % 10000ULL) - 5000;
        vals[i] = (double)(xrnd() % 100000) / 37.0 - 1000.0;
    }
    g_peak = 0; g_live = 0;
    double best = 1e9;
    for (int r = 0; r < 5; r++) {
        g_track = 1;
        double t0 = now_s();
        size_t g = (size_t)p2_group_mean(keys, vals, n, u, mu);
        double t1 = now_s();
        g_track = 0;
        if (t1 - t0 < best) best = t1 - t0;
        if (r == 0) printf("组数=%zu  首轮 %.2f ms\n", g, (t1 - t0) * 1e3);
    }
    size_t input_bytes = n * (sizeof(int) + sizeof(double));
    printf("最好耗时 %.2f ms （预算 80 ms）\n", best * 1e3);
    printf("堆峰值 %zu B = %.4f%% 输入（%zu B，预算 20%%）\n",
           g_peak, 100.0 * (double)g_peak / (double)input_bytes, input_bytes);

    free(keys); free(vals); free(u); free(mu);
    return 0;
}
