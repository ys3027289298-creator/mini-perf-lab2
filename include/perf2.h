#ifndef PERF2_H
#define PERF2_H
#include <stddef.h>
#include <stdint.h>

double p2_mean(const double *a, size_t n);
double p2_variance(const double *a, size_t n);
double p2_median(const double *a, size_t n);
double p2_percentile(const double *a, size_t n, double q);
double p2_mode(const int *a, size_t n);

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

/* ---- 第三批：按边界落桶（快速路径） ----
 * 语义与 p2_bucketize 完全一致：桶号 = edges 中 <= x 的边界条数，
 * 取值范围 [0, ne]，NaN 落 0 号桶。要求 edges 非递减（未排序时自动退回线性扫描）。
 */
typedef enum {
    P2_BUCKET_LINEAR = 0,   /* 线性全扫，参考实现/兜底 */
    P2_BUCKET_UNIFORM = 1,  /* 等距边界：纯算术 O(1)/点，工作集 0 */
    P2_BUCKET_LUT = 2       /* 一般有序边界：等距索引表 + 槽内精确比较，工作集 O(K) */
} p2_bucket_strategy;

typedef struct {
    p2_bucket_strategy strategy;
    size_t edges;           /* 边界条数 ne */
    size_t lut_slots;       /* 实际分配的 LUT 槽数（uniform/linear 时为 0） */
    size_t fallback;        /* 退回线性扫描的点数（未排序/退化时为 n） */
} p2_bucket_plan;

/* 整批一次调用：out 由调用方提供，长度 n；scratch 为可选工作区（可为 NULL）。
 * 返回实际采用的策略描述。不做任何 n*ne 的逐点调用。 */
p2_bucket_plan p2_bucketize_fast(const double *a, size_t n,
                                 const double *edges, size_t ne,
                                 int *out, int32_t *scratch);

/* 同一趟里顺带统计每个桶多少条：counts 长度 ne+1，由本函数清零。
 * 返回与 p2_bucketize_fast 相同的策略描述。 */
p2_bucket_plan p2_bucket_counts(const double *a, size_t n,
                                const double *edges, size_t ne,
                                int *out, size_t *counts, int32_t *scratch);

/* 分层计数：coarse_width 个细桶合成一个粗层。返回粗桶个数，coarse 由本函数清零。
 * 细层计数在 counts[0..ne]，粗层计数写入 coarse[0..ceil((ne+1)/coarse_width)-1]。 */
size_t p2_bucket_layer_counts(const size_t *counts, size_t nbins,
                              size_t coarse_width, size_t *coarse);

/* LUT 工作区槽位数：按输入规模自适应，受"工作集 <= 输入 10%"预算约束。 */
size_t p2_bucket_lut_slots(size_t n, size_t ne);

/*
 * 会话式 API：边界绑定一次（构建 LUT、选好路径），之后每批只传输入/输出两个
 * 指针——对应"整批两次封送"。会话句柄由 p2_bucket_session_create 分配，
 * 工作区（LUT）在 create 时一次性分配，apply 阶段零堆分配。
 */
typedef struct p2_bucket_session p2_bucket_session;

/* edges 生命周期由调用方保证，需长于会话；返回 NULL 表示分配失败。 */
p2_bucket_session *p2_bucket_session_create(const double *edges, size_t ne,
                                            size_t typical_n);
void p2_bucket_session_destroy(p2_bucket_session *s);

/* 每批一次调用、两个数组指针。out 长度 n。返回实际策略。 */
p2_bucket_plan p2_bucket_session_apply(p2_bucket_session *s,
                                       const double *a, size_t n, int *out);

/* 同一趟顺带统计每个桶多少条，counts 长度 ne+1（本函数清零）。 */
p2_bucket_plan p2_bucket_session_apply_counts(p2_bucket_session *s,
                                              const double *a, size_t n,
                                              int *out, size_t *counts);

/* 会话工作区字节数（供堆占用审计）。 */
size_t p2_bucket_session_bytes(const p2_bucket_session *s);

#endif
