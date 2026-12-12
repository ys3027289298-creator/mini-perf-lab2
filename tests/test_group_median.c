/* 组中位数验收：正确性 + 五条性质 + 9M 计时 */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <time.h>
#include "perf2.h"

static double now_s(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec + (double)t.tv_nsec * 1e-9;
}

static int cmp_double(const void *a, const void *b) {
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

/* 独立 oracle：首次出现序建组，每组整份排序取中位 */
static void oracle(const int *keys, const double *vals, size_t n,
                   int *uniq, double *meds, size_t *m_out) {
    int *u = malloc((n ? n : 1) * sizeof(int));
    size_t m = 0;
    for (size_t i = 0; i < n; i++) {
        int dup = 0;
        for (size_t j = 0; j < m; j++) if (u[j] == keys[i]) { dup = 1; break; }
        if (!dup) u[m++] = keys[i];
    }
    for (size_t g = 0; g < m; g++) {
        double *b = malloc((n ? n : 1) * sizeof(double));
        size_t c = 0;
        for (size_t i = 0; i < n; i++) if (keys[i] == u[g]) b[c++] = vals[i];
        qsort(b, c, sizeof(double), cmp_double);
        meds[g] = c % 2 ? b[c / 2] : (c ? (b[c / 2 - 1] + b[c / 2]) / 2.0 : 0.0);
        uniq[g] = u[g];
        free(b);
    }
    *m_out = m;
    free(u);
}

/* sanitizer 构建带插桩，计时必然变慢，只核对正确性 */
#if defined(__SANITIZE_ADDRESS__)
#define GM_TIMING_GATE 0
#elif defined(__has_feature)
#if __has_feature(address_sanitizer)
#define GM_TIMING_GATE 0
#endif
#endif
#ifndef GM_TIMING_GATE
#define GM_TIMING_GATE 1
#endif

static int fails = 0;

static int check(const char *name, const int *keys, const double *vals, size_t n,
                 int verbose) {
    int *u1 = malloc((n ? n : 1) * sizeof(int));
    int *u2 = malloc((n ? n : 1) * sizeof(int));
    double *m1 = malloc((n ? n : 1) * sizeof(double));
    double *m2 = malloc((n ? n : 1) * sizeof(double));
    size_t bm = 0;
    double m = p2_group_median(keys, vals, n, u1, m1);
    oracle(keys, vals, n, u2, m2, &bm);
    int bad = 0;
    if ((size_t)m != bm) {
        printf("  [%s] 组数 %.0f != %zu\n", name, m, bm);
        bad = 1;
    } else {
        for (size_t g = 0; g < bm; g++) {
            if (u1[g] != u2[g] || !(m1[g] == m2[g] ||
                (m1[g] != m1[g] && m2[g] != m2[g]))) {
                printf("  [%s] 组 %zu 键 %d/%d 中位 %.17g/%.17g\n",
                       name, g, u1[g], u2[g], m1[g], m2[g]);
                bad = 1;
                break;
            }
        }
    }
    if (verbose && !bad) printf("  [%s] OK（%zu 组）\n", name, bm);
    fails += bad;
    free(u1); free(u2); free(m1); free(m2);
    return bad;
}

/* 区间批量校验：目标区间 [0,2^bits) 直接映射，否则开址哈希 */
static void fuzz_cases(void) {
    srand(20261212);
    for (int t = 0; t < 600; t++) {
        size_t n = (size_t)(rand() % 6000) + 1;
        int span = rand() % 40 + 1;
        int mode = rand() % 4;
        int *k = malloc(n * sizeof(int));
        double *v = malloc(n * sizeof(double));
        for (size_t i = 0; i < n; i++) {
            int key;
            if (mode == 0) key = rand() % span;                       /* 紧凑负键 */
            else if (mode == 1) key = (rand() % span) - span / 2;     /* 负数 */
            else if (mode == 2) key = (int)((unsigned)rand() * 2654435761u);  /* 稀疏大键 */
            else key = (rand() % 3) ? 0 : rand() % span;              /* 极不均匀 */
            k[i] = key;
            int dm = rand() % 6;
            double x = (double)(rand() % 2000 - 1000);
            if (dm == 0) x /= 7.0;
            else if (dm == 1) x = (double)(rand() % 5);               /* 大量重复 */
            else if (dm == 2) x = (double)(rand() % 2) ? x : x * 1e12;
            v[i] = x;
        }
        check("fuzz", k, v, n, 0);
        free(k); free(v);
    }
}

int main(void) {
    setbuf(stdout, NULL);
    printf("p2_group_median 验收\n");

    printf("1) 属性：每组的中位数与组内单独算出的中位数相等（含随机对照）\n");
    {
        size_t n = 10;
        int k[10] = {0,0,1,1,1,2,2,2,2,2};
        double v[10] = {1,2,10,20,30,100,200,300,400,500};
        check("组大小不一", k, v, n, 1);
        size_t nn = 9;
        int kk[9] = {0,1,2,3,4,5,6,7,8};
        double vv[9] = {1,2,3,4,5,6,7,8,9};
        check("九组各一个", kk, vv, nn, 1);
        size_t n2 = 18;
        int k2[18]; double v2[18];
        for (int g = 0; g < 9; g++) {
            k2[2 * g] = g; k2[2 * g + 1] = g;
            v2[2 * g] = g; v2[2 * g + 1] = g + 10.0;
        }
        check("九组各两个", k2, v2, n2, 1);
        size_t n3 = 5000;
        int *k3 = malloc(n3 * sizeof(int));
        double *v3 = malloc(n3 * sizeof(double));
        for (size_t i = 0; i < n3; i++) { k3[i] = (int)(i % 9); v3[i] = (double)(i / 9); }
        check("九组同序列", k3, v3, n3, 1);
        free(k3); free(v3);
        size_t n4 = 8;
        int k4[8] = {0,0,0,0,1,1,1,1};
        double v4[8] = {0.0, -0.0, 1.0, -1.0, INFINITY, 1.0, -INFINITY, 2.0};
        check("零/无穷", k4, v4, n4, 1);
        fuzz_cases();
    }

    printf("2) 组数为一时等于整份的中位数\n");
    {
        size_t n = 1001;
        int *k = malloc(n * sizeof(int));
        double *v = malloc(n * sizeof(double));
        for (size_t i = 0; i < n; i++) { k[i] = 42; v[i] = (double)((i * 37) % 97); }
        int u[1]; double md[1];
        double m = p2_group_median(k, v, n, u, md);
        double whole = p2_median(v, n);
        int bad = (m != 1.0) || md[0] != whole;
        printf("  [%s] 组数 %.0f，组中位 %.17g，整份中位 %.17g\n",
               bad ? "FAIL" : "OK", m, md[0], whole);
        fails += bad;
        free(k); free(v);
    }

    printf("3) 每组只有一个数时等于那个数\n");
    {
        size_t n = 9;
        int k[9] = {0,1,2,3,4,5,6,7,8};
        double v[9] = {-3.5, 7, 0, 1e300, -1e-300, 42, INFINITY, -INFINITY, 5};
        int u[9]; double md[9];
        double m = p2_group_median(k, v, n, u, md);
        int bad = m != 9.0;
        for (int g = 0; g < 9; g++) if (md[g] != v[g]) bad = 1;
        printf("  [%s] 组数 %.0f，各项逐一相等\n", bad ? "FAIL" : "OK", m);
        fails += bad;
    }

    printf("4) 组内全部相同时等于那个数\n");
    {
        size_t n = 9000;
        int *k = malloc(n * sizeof(int));
        double *v = malloc(n * sizeof(double));
        for (size_t i = 0; i < n; i++) {
            k[i] = (int)(i % 9);
            v[i] = -7.25 + (double)(i % 9);
        }
        int u[9]; double md[9];
        double m = p2_group_median(k, v, n, u, md);
        int bad = m != 9.0;
        for (int g = 0; g < 9; g++) if (md[g] != -7.25 + g) bad = 1;
        printf("  [%s] 组数 %.0f，每组取该常量\n", bad ? "FAIL" : "OK", m);
        fails += bad;
        free(k); free(v);
    }

    printf("5) 九百万个数分九组，中位数在 47 ms 内%s\n",
           GM_TIMING_GATE ? "" : "（sanitizer 下只核正确性）");
    {
        size_t per = 1000000, g = 9, n = per * g;
        int *k = malloc(n * sizeof(int));
        double *v = malloc(n * sizeof(double));
        if (!k || !v) { printf("  [FAIL] 分配失败\n"); return 1; }
        for (size_t i = 0; i < n; i++) {
            size_t grp = i % g;
            k[i] = (int)grp;
            v[i] = (double)((i * 2654435761u) % 1000000) + (double)grp * 1e6;
        }
        int *u = malloc(g * sizeof(int));
        double *md = malloc(g * sizeof(double));
        /* 独立 oracle */
        int *uo = malloc(g * sizeof(int));
        double *mo = malloc(g * sizeof(double));
        size_t om = 0;
        oracle(k, v, n, uo, mo, &om);
        /* 计时取多轮最快值：机器上常有其他进程在跑，单独一次会被调度噪声放大 */
        double best = 1e9;
        int R = 9;
        for (int r = 0; r < R; r++) {
            double t0 = now_s();
            double m = p2_group_median(k, v, n, u, md);
            double dt = now_s() - t0;
            if (dt < best) best = dt;
            if ((size_t)m != om) { printf("  [FAIL] 组数 %.0f != %zu\n", m, om); fails++; }
        }
        int slow = best * 1e3 > 47.0;
        int bad = (GM_TIMING_GATE && slow) || om != 9;
        for (size_t gg = 0; gg < om; gg++)
            if (u[gg] != uo[gg] || md[gg] != mo[gg]) bad = 1;
        if (GM_TIMING_GATE)
            printf("  [%s] 组数 %zu，最快 %.2f ms（%d 轮中最快），逐组与 oracle 相等\n",
                   bad ? "FAIL" : "OK", om, best * 1e3, R);
        else
            printf("  [%s] 组数 %zu，%d 轮中位与 oracle 相等（sanitizer 构建不判计时，实测最快 %.2f ms）\n",
                   bad ? "FAIL" : "OK", om, R, best * 1e3);
        fails += bad;
        free(u); free(md); free(uo); free(mo); free(k); free(v);
    }

    printf(fails ? "FAIL：%d 项未通过\n" : "全部通过\n", fails);
    return fails != 0;
}
