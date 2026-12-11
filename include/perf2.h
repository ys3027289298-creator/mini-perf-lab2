#ifndef PERF2_H
#define PERF2_H
#include <stddef.h>

double p2_mean(const double *a, size_t n);
double p2_variance(const double *a, size_t n);
double p2_median(const double *a, size_t n);
double p2_percentile(const double *a, size_t n, double q);
double p2_percentile_ref(const double *a, size_t n, double q);
double p2_mode(const int *a, size_t n);

/* ---- 分位批（共享一次选择树） ----
 * 一次算齐 m 个分位：内部只拷贝一份数据、只跑一次多目标 3-way 选择，
 * 所有分位共用中间分区结果；输出与旧的全排+线性插值逐位相同。
 * qs/out 由调用方提供；返回 0 成功，-1 表示参数/分配错误。 */
int    p2_percentiles(const double *a, size_t n, const double *qs, size_t m, double *out);

/* 分位内核的堆记账（只统计本内核的暂存，不含调用方缓冲）。 */
void   p2_pct_mem_reset(void);
size_t p2_pct_mem_peak(void);
size_t p2_pct_mem_live(void);

long   p2_sum_int(const int *a, size_t n);
long   p2_min_int(const int *a, size_t n);
long   p2_max_int(const int *a, size_t n);
size_t p2_count_eq(const int *a, size_t n, int v);
size_t p2_count_range(const int *a, size_t n, int lo, int hi);

void   p2_histogram(const int *a, size_t n, int *bins, size_t nbins, int lo, int hi);
void   p2_prefix_sum(const double *a, size_t n, double *out);
void   p2_moving_avg(const double *a, size_t n, size_t w, double *out);
double p2_corr(const double *x, const double *y, size_t n);

size_t p2_group_count(const int *keys, size_t n, int *uniq, size_t *counts);
double p2_group_mean(const int *keys, const double *vals, size_t n, int *uniq, double *means);
size_t p2_top_freq(const int *a, size_t n, int *vals, size_t *freqs, size_t k);
double p2_entropy(const int *a, size_t n);
double p2_skewness(const double *a, size_t n);
double p2_zscore_max(const double *a, size_t n);


/* ---- 第二批：均值与中心 ---- */
double p2_weighted_mean(const double *a, const double *w, size_t n);
double p2_harmonic_mean(const double *a, size_t n);
double p2_geometric_mean(const double *a, size_t n);
double p2_trimmed_mean(const double *a, size_t n, double lo, double hi);
double p2_winsorize(const double *a, size_t n, double q, double *out);
double p2_median_abs_dev(const double *a, size_t n);

/* ---- 第二批：分位与离散 ---- */
double p2_p10(const double *a, size_t n);
double p2_p25(const double *a, size_t n);
double p2_p75(const double *a, size_t n);
double p2_p90(const double *a, size_t n);
double p2_p99(const double *a, size_t n);
double p2_iqr(const double *a, size_t n);
double p2_range_span(const double *a, size_t n);
double p2_coef_var(const double *a, size_t n);
double p2_gini(const double *a, size_t n);

/* ---- 第二批：滑动窗口 ---- */
void   p2_moving_max(const double *a, size_t n, size_t w, double *out);
void   p2_moving_min(const double *a, size_t n, size_t w, double *out);
void   p2_moving_std(const double *a, size_t n, size_t w, double *out);
void   p2_ewma(const double *a, size_t n, double alpha, double *out);
void   p2_cummax(const double *a, size_t n, double *out);

/* ---- 第二批：组聚合 ---- */
double p2_group_min(const int *keys, const double *vals, size_t n, int *uniq, double *mins);
double p2_group_max(const int *keys, const double *vals, size_t n, int *uniq, double *maxs);
double p2_group_median(const int *keys, const double *vals, size_t n, int *uniq, double *meds);
double p2_group_var(const int *keys, const double *vals, size_t n, int *uniq, double *vars);
double p2_group_rank(const int *keys, const double *vals, size_t n, int *uniq, size_t *ranks);

/* ---- 第二批：相关与拟合 ---- */
double p2_covariance(const double *x, const double *y, size_t n);
double p2_spearman(const double *x, const double *y, size_t n);
double p2_kendall(const double *x, const double *y, size_t n);
double p2_r2(const double *x, const double *y, size_t n);
void   p2_linear_fit(const double *x, const double *y, size_t n, double *slope, double *intercept);

/* ---- 第二批：分布与检验 ---- */
void   p2_cdf(const double *a, size_t n, double *out);
void   p2_bucketize(const double *a, size_t n, const double *edges, size_t ne, int *out);
double p2_ks_stat(const double *a, const double *b, size_t n);
double p2_chi_square(const int *obs, const int *exp, size_t k);

/* ---- 第二批：序列 ---- */
void   p2_diff(const double *a, size_t n, double *out);
double p2_autocorr(const double *a, size_t n, size_t lag);
void   p2_standardize(const double *a, size_t n, double *out);
void   p2_rank_percentile(const double *a, size_t n, double *out);

/* ---- 第二批：采样 ---- */
size_t p2_reservoir_sample(const int *a, size_t n, int *out, size_t k, unsigned seed);
size_t p2_stratified_sample(const int *keys, size_t n, int *out, size_t k, unsigned seed);
double p2_bootstrap_mean(const double *a, size_t n, size_t rounds, unsigned seed);

#endif
