#include <stdio.h>
#include <string.h>
#include <math.h>
#include "perf2.h"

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
    /* 最大值：与逐个比较一致 / 全相同返回该值 / 空数组返回 0 / 含负数 */
    int eq[4] = {9, 9, 9, 9};
    int ng[4] = {-7, -2, -9, -3};
    printf("max checks: %s\n",
           (p2_max_int(iv, 10) == 9 &&
            p2_max_int(eq, 4) == 9 &&
            p2_max_int(ng, 4) == -2 &&
            p2_max_int(NULL, 0) == 0) ? "PASS" : "FAIL");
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
    return 0;
}
