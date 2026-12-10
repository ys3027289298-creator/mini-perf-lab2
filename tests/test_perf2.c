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

    /* ---- 离散系数 p2_coef_var 的断言（失败时 main 返回非零） ---- */
    int cv_fail = 0;
#define CV_CHECK(cond, msg) do { \
        if (cond) { printf("cv-check PASS: %s\n", msg); } \
        else { printf("cv-check FAIL: %s\n", msg); cv_fail++; } \
    } while (0)

    double cv10 = p2_coef_var(v, 10);
    /* 1..10：均值 5.5，样本方差 55/6，CV = sqrt(55/6)/5.5 */
    double cv10_ref = sqrt(55.0 / 6.0) / 5.5;
    printf("coef_var 1..10 %.12f (expect %.12f)\n", cv10, cv10_ref);
    CV_CHECK(fabs(cv10 - cv10_ref) < 1e-9, "1..10 CV 与样本口径参考一致");

    double cmv = 0.0, csd = 0.0;
    double cvx = p2_coef_var_ex(v, 10, &cmv, &csd);
    CV_CHECK(fabs(cmv - 5.5) < 1e-12 && fabs(csd - sqrt(55.0 / 6.0)) < 1e-12
             && fabs(cvx - cv10_ref) < 1e-12, "coef_var_ex 回写均值/标准差");

    double cst[128];
    for (int i = 0; i < 128; i++) cst[i] = 0.1;   /* 不能精确表示的同一常量 */
    CV_CHECK(p2_coef_var(cst, 128) == 0.0, "全相同(0.1*128) CV 严格为 0");

    double mix[7] = {-5.0, -3.0, -1.0, 1.0, 2.0, 4.0, 8.0};
    double cmix = p2_coef_var(mix, 7);
    printf("coef_var mixed-sign %.6f\n", cmix);
    CV_CHECK(cmix >= 0.0 && isfinite(cmix), "正负混合 CV 非负且有限");

    double base[64], cur[64];
    for (int i = 0; i < 64; i++)
        base[i] = 100.0 + 20.0 * sin((double)i / 7.0) + (double)(i % 5) * 0.7;
    memcpy(cur, base, sizeof(base));
    double cv0 = p2_coef_var(base, 64);
    double cv1 = p2_coef_var(cur, 64);  /* cur 此刻与 base 相同，占位 */
    for (int r = 0; r < 5; r++) {
        for (int i = 0; i < 64; i++) cur[i] *= 5.0;
        cv1 = p2_coef_var(cur, 64);
    }
    printf("coef_var scaling cv0=%.12f cv(x*5^5)=%.12f delta_pp=%.3e\n",
           cv0, cv1, fabs(cv1 - cv0) * 100.0);
    CV_CHECK(fabs(cv1 - cv0) <= 1e-4, "连缩五次 CV 变化 <= 0.01 个百分点(比值1e-4)");
    CV_CHECK(p2_coef_var(v, 0) == 0.0 && p2_coef_var(v, 1) == 0.0, "n=0/1 返回 0");
#undef CV_CHECK
    if (cv_fail) {
        printf("cv-check: %d 项失败\n", cv_fail);
        return 1;
    }
    printf("cv-check: 全部通过\n");
    return 0;
}
