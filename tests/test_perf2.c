#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdint.h>
#include <limits.h>
#include "perf2.h"

static int g_fail = 0;
static void check_close(const char *name, double got, double expect, double tol) {
    double d = fabs(got - expect);
    int ok = d <= tol;
    if (!ok) g_fail++;
    printf("[%s] %s: got=%.15g expect=%.15g diff=%.3e (tol %.0e)\n",
           ok ? "PASS" : "FAIL", name, got, expect, d, tol);
}
static void check_eq(const char *name, long long got, long long expect) {
    int ok = got == expect;
    if (!ok) g_fail++;
    printf("[%s] %s: got=%lld expect=%lld\n", ok ? "PASS" : "FAIL", name, got, expect);
}

/* 逐符号累加参考：与旧 p2_entropy 同公式、同首次出现顺序（O(n^2)，仅小数据用） */
static double ref_entropy(const int *a, size_t n) {
    if (n == 0) return 0.0;
    double h = 0.0;
    for (size_t i = 0; i < n; i++) {
        int dup = 0;
        for (size_t j = 0; j < i; j++) if (a[j] == a[i]) { dup = 1; break; }
        if (dup) continue;
        size_t c = 0;
        for (size_t j = 0; j < n; j++) if (a[j] == a[i]) c++;
        double p = (double)c / (double)n;
        h -= p * (log(p) / log(2.0));
    }
    return h;
}

int main(void) {
    setbuf(stdout, NULL);
    double v[10] = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10};
    printf("mean %.3f (expect 5.5)\n", p2_mean(v, 10));
    printf("var  %.3f (expect 9.167)\n", p2_variance(v, 10));
    printf("median %.3f (expect 5.5)\n", p2_median(v, 10));
    printf("p50 %.3f (expect 5.5)\n", p2_percentile(v, 10, 0.5));
    int iv[10] = {3, 1, 4, 1, 5, 9, 2, 6, 5, 3};
    printf("mode %.0f (expect 3 or 5)\n", p2_mode(iv, 10));
    printf("sum %ld (expect 39)\n", p2_sum_int(iv, 10));
    printf("min %ld max %ld\n", p2_min_int(iv, 10), p2_max_int(iv, 10));
    printf("count_eq 3 -> %zu (expect 2)\n", p2_count_eq(iv, 10, 3));
    printf("count_range 3..5 -> %zu\n", p2_count_range(iv, 10, 3, 5));
    int bins[5];
    p2_histogram(iv, 10, bins, 5, 1, 9);
    printf("hist %d %d %d %d %d\n", bins[0], bins[1], bins[2], bins[3], bins[4]);
    double ps[10];
    p2_prefix_sum(v, 10, ps);
    printf("prefix last %.3f (expect 55)\n", ps[9]);
    double ma[10];
    p2_moving_avg(v, 10, 3, ma);
    printf("moving[0] %.3f (expect 2)\n", ma[0]);
    printf("corr %.3f\n", p2_corr(v, v, 10));
    int keys[6] = {1, 2, 1, 2, 3, 1};
    int uniq[6]; size_t cnt[6];
    size_t m = p2_group_count(keys, 6, uniq, cnt);
    printf("groups %zu\n", m);
    for (size_t i = 0; i < m; i++) printf("  %d x %zu\n", uniq[i], cnt[i]);
    double vals[6] = {1, 2, 3, 4, 5, 6};
    int u2[6]; double means[6];
    printf("group_mean groups %.0f\n", p2_group_mean(keys, vals, 6, u2, means));
    int tv[3]; size_t tf[3];
    size_t tk = p2_top_freq(iv, 10, tv, tf, 3);
    printf("top_freq %zu:", tk);
    for (size_t i = 0; i < tk; i++) printf(" %d(%zu)", tv[i], tf[i]);
    printf("\n");
    printf("entropy %.3f\n", p2_entropy(iv, 10));
    printf("skew %.4f (expect 0)\n", p2_skewness(v, 10));
    printf("zmax %.4f\n", p2_zscore_max(v, 10));

    /* ---- 高性能熵的验收断言 ---- */
    check_close("entropy 测试向量 vs 逐符号参考", p2_entropy(iv, 10), ref_entropy(iv, 10), 1e-12);
    size_t em = 999;
    double he = p2_entropy_ex(iv, 10, &em);
    check_close("entropy_ex 与 p2_entropy 一致", he, p2_entropy(iv, 10), 0.0);
    check_eq("entropy_ex 符号数=7", (long long)em, 7);

    {
        enum { N = 5000 };
        int *same = (int *)malloc((size_t)N * sizeof(int));
        int *dist = (int *)malloc((size_t)N * sizeof(int));
        int *modk = (int *)malloc((size_t)N * sizeof(int));
        for (int i = 0; i < N; i++) { same[i] = 7; dist[i] = i; modk[i] = (i * 37) % 1000; }
        p2_entropy_mem_reset();
        double hs = p2_entropy(same, N);
        check_close("全部相同 -> 严格 0", hs, 0.0, 0.0);
        if (hs != 0.0) g_fail++;
        check_close("全不同 5000 vs 逐符号参考", p2_entropy(dist, N), ref_entropy(dist, N), 1e-12);
        check_close("模1000 5000 vs 逐符号参考", p2_entropy(modk, N), ref_entropy(modk, N), 1e-12);
        check_close("模1000 均匀分布 = log2(1000)", p2_entropy(modk, N), log(1000.0) / log(2.0), 1e-12);
        size_t mp = 0;
        p2_entropy_ex(dist, N, &mp);
        check_eq("全不同符号数=5000", (long long)mp, N);
        size_t peak = p2_entropy_mem_peak();
        int mem_ok = peak <= (size_t)3 * (size_t)N * sizeof(int);
        printf("[%s] 熵暂存峰值 %zu 字节 <= 3*输入=%zu\n", mem_ok ? "PASS" : "FAIL",
               peak, (size_t)3 * N * sizeof(int));
        if (!mem_ok) g_fail++;
        free(same); free(dist); free(modk);
    }
    {
        /* 负值与跨满 int32 值域的稀疏输入（走基数排序兜底） */
        int wide[] = {-2147483647 - 1, -1, 0, 1, 2147483647, 0x40000000, -0x40000000, 0, 1};
        check_close("宽值域(含负数) vs 逐符号参考", p2_entropy(wide, 9), ref_entropy(wide, 9), 1e-12);
        int neg[] = {-1, -1, -2, -3, -3, -3};
        check_close("负号数据 vs 逐符号参考", p2_entropy(neg, 6), ref_entropy(neg, 6), 1e-12);
    }
    check_close("空输入 -> 0", p2_entropy(NULL, 0), 0.0, 0.0);
    { int one = 42; check_close("单元素 -> 0", p2_entropy(&one, 1), 0.0, 0.0); }

    if (g_fail) { printf("\n==== test_perf2: %d 项断言失败 ====\n", g_fail); return 1; }
    printf("\n==== test_perf2: 全部断言通过 ====\n");
    return 0;
}
