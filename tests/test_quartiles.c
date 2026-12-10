/* 分位内核（p2_percentiles / p2_quartiles / p2_percentile）的逐位正确性测试。
 * 对照 oracle 是 p2_percentile_ref：独立的全量 qsort + 线性插值。
 * 直接运行：./build/plain/test_quartiles */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <math.h>
#include "perf2.h"

static uint64_t bits_of(double d) { uint64_t u; memcpy(&u, &d, 8); return u; }

static int g_checks = 0;
static int g_fails = 0;

static void check_bit(const char *what, double got, double want) {
    g_checks++;
    if (bits_of(got) != bits_of(want)) {
        g_fails++;
        printf("  FAIL %s: got %.17g (0x%016llx) want %.17g (0x%016llx)\n",
               what, got, (unsigned long long)bits_of(got),
               want, (unsigned long long)bits_of(want));
    }
}

static uint64_t rng_state = 0x9e3779b97f4a7c15ULL;
static double rnd(void) {
    rng_state = rng_state * 6364136223846793005ULL + 1442695040888963407ULL;
    return (double)(rng_state >> 11) * (1.0 / 9007199254740992.0);
}

/* 多种分布：仓库基准形态 / 账目整数 / 随机 / 常量 / 有序 / 逆序 /
 * 两值 / 大偏移 / 宽量级 / 含零 / 正负混合 / 全部零 */
static void gen(double *a, size_t n, int kind) {
    for (size_t i = 0; i < n; i++) {
        switch (kind % 12) {
        case 0: a[i] = (double)((i * 37) % 1000); break;
        case 1: a[i] = (double)(rng_state % 101); break;
        case 2: a[i] = rnd() * 100.0; break;
        case 3: a[i] = 42.5; break;
        case 4: a[i] = (double)i; break;
        case 5: a[i] = (double)(n - i); break;
        case 6: a[i] = (rnd() < 0.5) ? -1.0 : 1.0; break;
        case 7: a[i] = 1e12 + rnd(); break;
        case 8: a[i] = (rnd() - 0.5) * 1e9; break;
        case 9: a[i] = (i % 7 == 0) ? 0.0 : rnd() * 1000.0; break;
        case 10: a[i] = round(rnd() * 10000.0) / 100.0; break;
        default: a[i] = 0.0; break;
        }
        if (kind % 12 == 1) rng_state = rng_state * 6364136223846793005ULL + 1442695040888963407ULL;
    }
}

int main(void) {
    setbuf(stdout, NULL);

    /* 1) 报告里的场景：一万个 1..100 的整数，四分位必须分开 */
    {
        size_t n = 10000;
        double *a = (double *)malloc(n * sizeof(double));
        for (size_t i = 0; i < n; i++) a[i] = (double)((i * 37) % 100 + 1);
        double qs[4] = {0.25, 0.50, 0.75, 0.90}, out[4];
        if (p2_percentiles(a, n, qs, 4, out) != 0) { printf("  FAIL rc\n"); g_fails++; }
        check_bit("p25", out[0], p2_percentile_ref(a, n, 0.25));
        check_bit("p50", out[1], p2_percentile_ref(a, n, 0.50));
        check_bit("p75", out[2], p2_percentile_ref(a, n, 0.75));
        check_bit("p90", out[3], p2_percentile_ref(a, n, 0.90));
        g_checks++;
        if (!(out[0] < out[1] && out[1] < out[2] && out[2] < out[3])) {
            g_fails++;
            printf("  FAIL quartiles not separated: %.3f %.3f %.3f %.3f\n",
                   out[0], out[1], out[2], out[3]);
        }
        free(a);
    }

    /* 2) 固定小例子 */
    {
        double v[10] = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10};
        check_bit("n=10 q=.5", p2_percentile(v, 10, 0.5), 5.5);
        check_bit("n=10 q=0", p2_percentile(v, 10, 0.0), 1.0);
        check_bit("n=10 q=1", p2_percentile(v, 10, 1.0), 10.0);
        double qs[5] = {0.0, 0.25, 0.5, 0.75, 1.0}, out[5];
        if (p2_percentiles(v, 10, qs, 5, out) != 0) { printf("  FAIL rc\n"); g_fails++; }
        check_bit("batch q0", out[0], 1.0);
        check_bit("batch q25", out[1], p2_percentile_ref(v, 10, 0.25));
        check_bit("batch q50", out[2], 5.5);
        check_bit("batch q75", out[3], p2_percentile_ref(v, 10, 0.75));
        check_bit("batch q1", out[4], 10.0);
    }

    /* 3) n=1：所有 q 都是唯一值；q 域外夹到端点 */
    {
        double v[1] = {7.0};
        for (int j = 0; j <= 10; j++) {
            double q = j / 10.0;
            check_bit("n=1", p2_percentile(v, 1, q), 7.0);
        }
        check_bit("q<0 clamps", p2_percentile(v, 1, -0.5), 7.0);
        check_bit("q>1 clamps", p2_percentile(v, 1, 1.5), 7.0);
    }

    /* 4) 大规模 fuzz：多规模 × 多分布 × 固定网格 + 随机 q，逐位对照 */
    {
        size_t ns[] = {2, 3, 4, 5, 7, 16, 17, 31, 32, 33, 100, 255, 256, 257,
                       999, 1000, 5000, 10000, 20000};
        double qall[43];
        for (int j = 0; j < 23; j++) qall[j] = j / 22.0;       /* 含 0 与 1 */
        for (int j = 0; j < 20; j++) qall[23 + j] = rnd();      /* 随机 q */
        for (unsigned ni = 0; ni < sizeof(ns) / sizeof(ns[0]); ni++) {
            size_t n = ns[ni];
            double *a = (double *)malloc(n * sizeof(double));
            double *bak = (double *)malloc(n * sizeof(double));
            double *out = (double *)malloc(43 * sizeof(double));
            for (int kind = 0; kind < 12; kind++) {
                gen(a, n, kind);
                memcpy(bak, a, n * sizeof(double));
                if (p2_percentiles(a, n, qall, 43, out) != 0) {
                    printf("  FAIL n=%zu kind=%d rc\n", n, kind);
                    g_fails++;
                    continue;
                }
                for (int j = 0; j < 43; j++) {
                    double q = qall[j] < 0 ? 0 : (qall[j] > 1 ? 1 : qall[j]);
                    char what[128];
                    snprintf(what, sizeof(what), "n=%zu kind=%d q=%.6f batch", n, kind, qall[j]);
                    check_bit(what, out[j], p2_percentile_ref(a, n, q));
                    check_bit("singleton", p2_percentile(a, n, qall[j]),
                              p2_percentile_ref(a, n, q));
                }
                g_checks++;
                if (memcmp(a, bak, n * sizeof(double)) != 0) {
                    g_fails++;
                    printf("  FAIL n=%zu kind=%d: 输入数组被修改\n", n, kind);
                }
            }
            free(out); free(bak); free(a);
        }
    }

    /* 5) 四分位一键接口：与逐点参考逐位一致，IQR 精确等于 p75-p25 */
    {
        size_t ns[] = {2, 3, 17, 1000, 4999, 10000};
        for (unsigned ni = 0; ni < sizeof(ns) / sizeof(ns[0]); ni++) {
            size_t n = ns[ni];
            double *a = (double *)malloc(n * sizeof(double));
            for (int kind = 0; kind < 12; kind++) {
                gen(a, n, kind);
                double p25, p50, p75, p90, qr;
                if (p2_quartiles(a, n, &p25, &p50, &p75, &p90, &qr) != 0) {
                    printf("  FAIL quartiles rc n=%zu\n", n); g_fails++; continue;
                }
                check_bit("quartiles p25", p25, p2_percentile_ref(a, n, 0.25));
                check_bit("quartiles p50", p50, p2_percentile_ref(a, n, 0.50));
                check_bit("quartiles p75", p75, p2_percentile_ref(a, n, 0.75));
                check_bit("quartiles p90", p90, p2_percentile_ref(a, n, 0.90));
                check_bit("quartiles iqr", qr, p75 - p25);
            }
            free(a);
        }
    }

    /* 6) 非法参数 */
    {
        double a[4] = {1, 2, 3, 4}, q = 0.5, o;
        if (p2_percentiles(NULL, 4, &q, 1, &o) != -1) { printf("  FAIL null a\n"); g_fails++; }
        if (p2_percentiles(a, 0, &q, 1, &o) != -1) { printf("  FAIL n=0\n"); g_fails++; }
        if (p2_percentiles(a, 4, NULL, 1, &o) != -1) { printf("  FAIL null qs\n"); g_fails++; }
        if (p2_percentiles(a, 4, &q, 0, &o) != -1) { printf("  FAIL k=0\n"); g_fails++; }
        if (p2_percentiles(a, 4, &q, 1, NULL) != -1) { printf("  FAIL null out\n"); g_fails++; }
        if (p2_percentile(NULL, 0, 0.5) != 0.0) { printf("  FAIL null/0\n"); g_fails++; }
    }

    /* 7) NaN：不能崩，结果里出现 NaN */
    {
        double a[5] = {1.0, 2.0, NAN, 4.0, 5.0};
        double v = p2_percentile(a, 5, 0.5);
        g_checks++;
        if (!isnan(v)) { g_fails++; printf("  FAIL NaN 输入应返回 NaN，得到 %g\n", v); }
    }

    printf("test_quartiles: %d checks, %d failures\n", g_checks, g_fails);
    return g_fails ? 1 : 0;
}
