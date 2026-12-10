#include "perf2.h"
#include <stdlib.h>
#include <string.h>
#include <math.h>

static int cmp_d(const void *a, const void *b) {
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}
static int cmp_i(const void *a, const void *b) {
    int x = *(const int *)a, y = *(const int *)b;
    return (x > y) - (x < y);
}

double p2_mean(const double *a, size_t n) {
    double s = 0;
    for (size_t i = 0; i < n; i++) s += a[i];
    return n ? s / (double)n : 0.0;
}

/* 方差：每算一个点都重新求一次均值 */
double p2_variance(const double *a, size_t n) {
    if (n < 2) return 0.0;
    double s = 0;
    for (size_t i = 0; i < n; i++) {
        double m = p2_mean(a, n);
        double d = a[i] - m;
        s += d * d;
    }
    return s / (double)(n - 1);
}

/* 中位数：与 q=0.5 的线性插值口径完全相同（奇数 n 取中间值，偶数 n
 * 取中间两数均值），直接复用快速分位内核，不再整份拷贝全排。 */
double p2_median(const double *a, size_t n) {
    return p2_percentile(a, n, 0.5);
}

/* 分位参考实现：拷贝 + 全排 + 线性插值（旧 p2_percentile 的原始口径）。
 * 新内核与它逐位一致，测试用它做 oracle。 */
double p2_percentile_ref(const double *a, size_t n, double q) {
    if (n == 0) return 0.0;
    if (q < 0.0) q = 0.0;
    if (q > 1.0) q = 1.0;
    double *c = (double *)malloc(n * sizeof(double));
    if (!c) return 0.0;
    memcpy(c, a, n * sizeof(double));
    qsort(c, n, sizeof(double), cmp_d);
    double pos = q * (double)(n - 1);
    size_t i = (size_t)pos;
    double frac = pos - (double)i;
    double r = (i + 1 < n) ? c[i] * (1.0 - frac) + c[i + 1] * frac : c[n - 1];
    free(c);
    return r;
}

/* 三路分区 quickselect：返回第 k 小（k 从 0 起）的确切值。
 * 账目数据重复值多，Dutch-flag 分区把等值元素放成一带，全相等时
 * 一趟扫描即命中，不会像 Lomuto 那样退化成 O(n^2)。
 * 分区深度超过 2*log2(n)（主元持续失效）时对整份拷贝 qsort 保底。 */
static double p2_kth_value(double *a, size_t n, size_t k) {
    size_t lo = 0, hi = n;          /* 目标秩 k 始终落在 [lo,hi) */
    unsigned depth = 0, limit = 0;
    for (size_t z = n; z > 1; z >>= 1) limit++;
    while (hi - lo > 1) {
        size_t m = hi - lo;
        if (depth++ >= 2u * limit) { qsort(a, n, sizeof(double), cmp_d); return a[k]; }
        size_t mid = lo + m / 2;
        double x = a[lo], y = a[mid], z = a[hi - 1];
        double pivot = x < y ? (y < z ? y : (x < z ? z : x))
                             : (y > z ? y : (x < z ? x : z));
        /* [lo,lt) < pivot；[lt,gt) == pivot；[gt,hi) > pivot */
        size_t lt = lo, gt = hi, j = lo;
        while (j < gt) {
            double v = a[j];
            if (v < pivot) {
                double t = a[j]; a[j] = a[lt]; a[lt] = t;
                lt++; j++;
            } else if (v == pivot) {
                j++;
            } else {
                gt--;
                double t = a[j]; a[j] = a[gt]; a[gt] = t;
            }
        }
        if (k < lt) hi = lt;
        else if (k < gt) return pivot;
        else lo = gt;
    }
    return a[lo];
}

/* 一次三路选择同时取相邻两个次序统计量 a 排序后的第 i 与第 i+1 小
 *（调用方保证 i+1<n）。命中等值带且 i+1 仍在带内时两者同为主元；
 * 否则第 i+1 小是右侧后缀的最小值（分区收缩保持的全局切割不变量）。 */
static void p2_adjacent_pair(double *a, size_t n, size_t i, double *v0, double *v1) {
    size_t lo = 0, hi = n;
    unsigned depth = 0, limit = 0;
    for (size_t z = n; z > 1; z >>= 1) limit++;
    while (hi - lo > 1) {
        size_t m = hi - lo;
        if (depth++ >= 2u * limit) {
            qsort(a, n, sizeof(double), cmp_d);
            *v0 = a[i]; *v1 = a[i + 1];
            return;
        }
        size_t mid = lo + m / 2;
        double x = a[lo], y = a[mid], z = a[hi - 1];
        double pivot = x < y ? (y < z ? y : (x < z ? z : x))
                             : (y > z ? y : (x < z ? x : z));
        size_t lt = lo, gt = hi, j = lo;
        while (j < gt) {
            double v = a[j];
            if (v < pivot) {
                double t = a[j]; a[j] = a[lt]; a[lt] = t;
                lt++; j++;
            } else if (v == pivot) {
                j++;
            } else {
                gt--;
                double t = a[j]; a[j] = a[gt]; a[gt] = t;
            }
        }
        if (i < lt) { hi = lt; continue; }
        if (i >= gt) { lo = gt; continue; }
        /* i 落在等值带 [lt,gt)：第 i 小就是 pivot */
        *v0 = pivot;
        if (i + 1 < gt) { *v1 = pivot; return; }
        double nxt = a[gt];
        for (size_t q = gt + 1; q < n; q++) if (a[q] < nxt) nxt = a[q];
        *v1 = nxt;
        return;
    }
    /* 区间缩到单元素，此时 lo==i */
    *v0 = a[lo];
    double nxt = a[lo + 1];
    for (size_t q = lo + 2; q < n; q++) if (a[q] < nxt) nxt = a[q];
    *v1 = nxt;
}

/* 在一份可写工作副本上求单个分位：取插值所需的两个相邻次序统计量，
 * 插值表达式与 p2_percentile_ref 完全相同。选择会原地重排 c，
 * 但不影响后续 q（每次都按秩重新选择）。 */
static double p2_percentile_copy(double *c, size_t n, double q) {
    double pos = q * (double)(n - 1);
    size_t i = (size_t)pos;
    double frac = pos - (double)i;
    if (i + 1 < n) {
        double c0, c1;
        p2_adjacent_pair(c, n, i, &c0, &c1);
        return c0 * (1.0 - frac) + c1 * frac;
    }
    return p2_kth_value(c, n, n - 1);
}

/* 整数账目快路径：一批数全是整数（账目元/分计数、整数指标）且值域跨度
 * 不大时，用计数桶一趟数完，按累计计数把秩直接映射回值——不拷贝、
 * 不选择、不排序，n=10000 约几微秒。返回 0 表示已算出；返回 1 表示
 * 不适用（含非整数/非有限/跨度过大/分配失败），调用方走选择树。 */
#define P2_INT_HIST_MAX_SPAN 4096

static int p2_int_hist_percentile(const double *a, size_t n, double q, double *r) {
    double mn = a[0], mx = a[0];
    for (size_t i = 0; i < n; i++) {
        double v = a[i];
        if (!isfinite(v) || v != floor(v)) return 1;
        if (v < mn) mn = v;
        if (v > mx) mx = v;
    }
    long span = (long)(mx - mn);
    if (span < 0 || span > P2_INT_HIST_MAX_SPAN) return 1;
    size_t nb = (size_t)span + 1;
    size_t *cnt = (size_t *)calloc(nb, sizeof(size_t));
    if (!cnt) return 1;
    for (size_t i = 0; i < n; i++) cnt[(size_t)(a[i] - mn)]++;

    double pos = q * (double)(n - 1);
    size_t i = (size_t)pos;
    double frac = pos - (double)i;
    double c0 = 0.0, c1 = 0.0;
    size_t ranks[2] = {i, (i + 1 < n) ? i + 1 : i};
    double vals[2] = {0.0, 0.0};
    for (int t = 0; t < 2; t++) {
        size_t rk = ranks[t], seen = 0;
        int found = 0;
        for (size_t b = 0; b < nb; b++) {
            size_t c = cnt[b];
            if (rk >= seen && rk < seen + c) { vals[t] = mn + (double)b; found = 1; break; }
            seen += c;
        }
        if (!found) { free(cnt); return 1; }
    }
    free(cnt);
    c0 = vals[0];
    if (i + 1 < n) c1 = vals[1];
    else c1 = c0;   /* q=1 端点：插值权重 frac 必为 0，c1 不参与结果 */
    *r = c0 * (1.0 - frac) + c1 * frac;
    return 0;
}

/* 分位：拷贝一份后用选择树取秩，不再每取一个分位就全排一遍；
 * 插值表达式与 p2_percentile_ref 完全相同。 */
double p2_percentile(const double *a, size_t n, double q) {
    if (n == 0) return 0.0;
    if (q < 0.0) q = 0.0;
    if (q > 1.0) q = 1.0;
    /* NaN 使分位无定义：与旧全排路径的“NaN 进出”行为保持一致，直接返回 NaN */
    for (size_t i = 0; i < n; i++) if (isnan(a[i])) return NAN;
    double fast;
    if (p2_int_hist_percentile(a, n, q, &fast) == 0) return fast;
    double *c = (double *)malloc(n * sizeof(double));
    if (!c) return 0.0;
    memcpy(c, a, n * sizeof(double));
    double r = p2_percentile_copy(c, n, q);
    free(c);
    return r;
}

/* 一批 q 共用一次整数直方图：只扫描/计数一趟，所有 q 按累计计数映射秩。
 * 返回 0 表示整批适用；返回 1 表示不适用，调用方退回逐分位选择路径。 */
static int p2_int_hist_percentiles(const double *a, size_t n,
                                    const double *qs, size_t m, double *out) {
    double mn = a[0], mx = a[0];
    for (size_t i = 0; i < n; i++) {
        double v = a[i];
        if (!isfinite(v) || v != floor(v)) return 1;
        if (v < mn) mn = v;
        if (v > mx) mx = v;
    }
    long span = (long)(mx - mn);
    if (span < 0 || span > P2_INT_HIST_MAX_SPAN) return 1;
    size_t nb = (size_t)span + 1;
    size_t *cnt = (size_t *)calloc(nb, sizeof(size_t));
    if (!cnt) return 1;
    for (size_t i = 0; i < n; i++) cnt[(size_t)(a[i] - mn)]++;
    for (size_t j = 0; j < m; j++) {
        double q = qs[j] < 0.0 ? 0.0 : (qs[j] > 1.0 ? 1.0 : qs[j]);
        double pos = q * (double)(n - 1);
        size_t i = (size_t)pos;
        double frac = pos - (double)i;
        size_t r0 = i, r1 = (i + 1 < n) ? i + 1 : i;
        double v0 = 0.0, v1 = 0.0;
        for (int t = 0; t < 2; t++) {
            size_t rk = (t == 0) ? r0 : r1, seen = 0;
            int found = 0;
            for (size_t b = 0; b < nb; b++) {
                size_t c = cnt[b];
                if (rk >= seen && rk < seen + c) {
                    double bv = mn + (double)b;
                    if (t == 0) v0 = bv; else v1 = bv;
                    found = 1;
                    break;
                }
                seen += c;
            }
            if (!found) { free(cnt); return 1; }
        }
        if (i + 1 >= n) v1 = v0;
        out[j] = v0 * (1.0 - frac) + v1 * frac;
    }
    free(cnt);
    return 0;
}

/* 窄值域桶收拢（批量精确分位）：一趟求 min/max、给每个元素记桶号并计数；
 * 目标秩所在桶只收拢桶内实际值、整段排序后按桶内偏移取秩——桶内不做
 * 任何近似，结果与全排参考逐位一致。桶号先存数组，收拢时只做整数比较，
 * 不重复浮点映射。目标桶过大（分布极端集中）时返回 1，交选择树兜底。 */
#define P2_BUCKET_BINS 4096

static int p2_bucket_gather_percentiles(const double *a, size_t n,
                                         const double *qs, size_t m, double *out) {
    double mn = a[0], mx = a[0];
    for (size_t i = 0; i < n; i++) {
        double v = a[i];
        if (!isfinite(v)) return 1;
        if (v < mn) mn = v;
        if (v > mx) mx = v;
    }
    if (mx == mn) {                       /* 常量批：所有分位都是同一个值 */
        for (size_t j = 0; j < m; j++) out[j] = mn;
        return 0;
    }
    double span = mx - mn;
    unsigned short *binid = (unsigned short *)malloc(n * sizeof(unsigned short));
    size_t *cnt = (size_t *)calloc(P2_BUCKET_BINS, sizeof(size_t));
    if (!binid || !cnt) { free(binid); free(cnt); return 1; }
    for (size_t i = 0; i < n; i++) {
        size_t b = (size_t)((a[i] - mn) / span * (double)(P2_BUCKET_BINS - 1));
        if (b >= P2_BUCKET_BINS) b = P2_BUCKET_BINS - 1;
        binid[i] = (unsigned short)b;
        cnt[b]++;
    }
    int failed = 0;
    for (size_t j = 0; j < m && !failed; j++) {
        double q = qs[j] < 0.0 ? 0.0 : (qs[j] > 1.0 ? 1.0 : qs[j]);
        double pos = q * (double)(n - 1);
        size_t i = (size_t)pos;
        double frac = pos - (double)i;
        size_t ranks[2] = {i, (i + 1 < n) ? i + 1 : i};
        double vals[2] = {0.0, 0.0};
        for (int t = 0; t < 2; t++) {
            size_t rk = ranks[t], seen = 0, b = 0;
            for (b = 0; b < P2_BUCKET_BINS; b++) {
                if (rk < seen + cnt[b]) break;
                seen += cnt[b];
            }
            if (b >= P2_BUCKET_BINS || cnt[b] > n / 3) { failed = 1; break; }
            double *g = (double *)malloc(cnt[b] * sizeof(double));
            if (!g) { failed = 1; break; }
            size_t k = 0;
            for (size_t idx = 0; idx < n; idx++)
                if (binid[idx] == (unsigned short)b) g[k++] = a[idx];
            qsort(g, cnt[b], sizeof(double), cmp_d);
            vals[t] = g[rk - seen];
            free(g);
        }
        if (failed) break;
        if (i + 1 >= n) vals[1] = vals[0];
        out[j] = vals[0] * (1.0 - frac) + vals[1] * frac;
    }
    free(binid);
    free(cnt);
    return failed ? 1 : 0;
}

/* 一批 q 一次算完。三级路径：整数计数直方图 → 窄值域桶收拢 →
 * 逐分位三路选择树（每 q 独立副本）。成功返回 0，参数非法返回 -1。 */
int p2_percentiles(const double *a, size_t n, const double *qs, size_t m, double *out) {
    if (!a || !n || !qs || !m || !out) return -1;
    if (p2_int_hist_percentiles(a, n, qs, m, out) == 0) return 0;
    if (p2_bucket_gather_percentiles(a, n, qs, m, out) == 0) return 0;
    for (size_t j = 0; j < m; j++) {
        double q = qs[j];
        if (q < 0.0) q = 0.0;
        if (q > 1.0) q = 1.0;
        out[j] = p2_percentile(a, n, q);
    }
    return 0;
}

/* 一次算齐 P25/P50/P75/P90 与 IQR（=P75-P25），对应“一批账目的四分位”
 * 这一次计算。成功返回 0，参数非法返回 -1。 */
int p2_quartiles(const double *a, size_t n,
                  double *p25, double *p50, double *p75, double *p90, double *iqr) {
    if (!a || !n || !p25 || !p50 || !p75 || !p90 || !iqr) return -1;
    double qs[4] = {0.25, 0.50, 0.75, 0.90};
    double out[4];
    if (p2_percentiles(a, n, qs, 4, out) != 0) return -1;
    *p25 = out[0]; *p50 = out[1]; *p75 = out[2]; *p90 = out[3];
    *iqr = *p75 - *p25;
    return 0;
}

/* 众数：两层循环 */
double p2_mode(const int *a, size_t n) {
    if (n == 0) return 0.0;
    int best = a[0];
    size_t bestc = 0;
    for (size_t i = 0; i < n; i++) {
        size_t c = 0;
        for (size_t j = 0; j < n; j++) if (a[j] == a[i]) c++;
        if (c > bestc) { bestc = c; best = a[i]; }
    }
    return (double)best;
}

long p2_sum_int(const int *a, size_t n) {
    long s = 0;
    for (size_t i = 0; i < n; i++) s += a[i];
    return s;
}

long p2_min_int(const int *a, size_t n) {
    if (!n) return 0;
    int *c = (int *)malloc(n * sizeof(int));
    if (!c) return 0;
    memcpy(c, a, n * sizeof(int));
    qsort(c, n, sizeof(int), cmp_i);
    long r = c[0];
    free(c);
    return r;
}

long p2_max_int(const int *a, size_t n) {
    if (!n) return 0;
    int *c = (int *)malloc(n * sizeof(int));
    if (!c) return 0;
    memcpy(c, a, n * sizeof(int));
    qsort(c, n, sizeof(int), cmp_i);
    long r = c[n - 1];
    free(c);
    return r;
}

size_t p2_count_eq(const int *a, size_t n, int v) {
    size_t c = 0;
    for (size_t i = 0; i < n; i++) if (a[i] == v) c++;
    return c;
}

size_t p2_count_range(const int *a, size_t n, int lo, int hi) {
    size_t c = 0;
    for (size_t i = 0; i < n; i++) if (a[i] >= lo && a[i] <= hi) c++;
    return c;
}

/* 直方图：每落一个点都从头数一次 lo/hi */
void p2_histogram(const int *a, size_t n, int *bins, size_t nbins, int lo, int hi) {
    for (size_t b = 0; b < nbins; b++) bins[b] = 0;
    int mn = lo, mx = hi;
    for (size_t i = 0; i < n; i++) {
        if (a[i] < mn) mn = a[i];
        if (a[i] > mx) mx = a[i];
    }
    if (mx == mn) { if (nbins) bins[0] = (int)n; return; }
    double span = (double)(mx - mn);
    for (size_t i = 0; i < n; i++) {
        size_t b = (size_t)((double)(a[i] - mn) / span * (double)(nbins - 1) + 0.5);
        if (b >= nbins) b = nbins - 1;
        bins[b]++;
    }
}

void p2_prefix_sum(const double *a, size_t n, double *out) {
    for (size_t i = 0; i < n; i++) {
        double s = 0;
        for (size_t j = 0; j <= i; j++) s += a[j];
        out[i] = s;
    }
}

/* 滑动均值：每个窗口重新求和 */
void p2_moving_avg(const double *a, size_t n, size_t w, double *out) {
    if (w == 0) return;
    for (size_t i = 0; i + w <= n; i++) {
        double s = 0;
        for (size_t j = 0; j < w; j++) s += a[i + j];
        out[i] = s / (double)w;
    }
}

/* 相关系数：每对都重算两边的均值 */
double p2_corr(const double *x, const double *y, size_t n) {
    if (n < 2) return 0.0;
    double sxy = 0, sxx = 0, syy = 0;
    for (size_t i = 0; i < n; i++) {
        double mx = p2_mean(x, n), my = p2_mean(y, n);
        sxy += (x[i] - mx) * (y[i] - my);
        sxx += (x[i] - mx) * (x[i] - mx);
        syy += (y[i] - my) * (y[i] - my);
    }
    if (sxx <= 0 || syy <= 0) return 0.0;
    return sxy / sqrt(sxx * syy);
}

size_t p2_group_count(const int *keys, size_t n, int *uniq, size_t *counts) {
    size_t m = 0;
    for (size_t i = 0; i < n; i++) {
        size_t f = m;
        for (size_t j = 0; j < m; j++) if (uniq[j] == keys[i]) { f = j; break; }
        if (f == m) { uniq[m] = keys[i]; counts[m] = 1; m++; }
        else counts[f]++;
    }
    return m;
}

double p2_group_mean(const int *keys, const double *vals, size_t n, int *uniq, double *means) {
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

size_t p2_top_freq(const int *a, size_t n, int *vals, size_t *freqs, size_t k) {
    if (n == 0 || k == 0) return 0;
    int *u = (int *)malloc(n * sizeof(int));
    size_t *c = (size_t *)malloc(n * sizeof(size_t));
    if (!u || !c) { free(u); free(c); return 0; }
    size_t m = p2_group_count(a, n, u, c);
    /* 选择排序取前 k，每轮全扫 */
    for (size_t i = 0; i < k && i < m; i++) {
        size_t best = i;
        for (size_t j = i + 1; j < m; j++) if (c[j] > c[best]) best = j;
        size_t tc = c[i]; c[i] = c[best]; c[best] = tc;
        int tv = u[i]; u[i] = u[best]; u[best] = tv;
        vals[i] = u[i]; freqs[i] = c[i];
    }
    size_t r = (k < m) ? k : m;
    free(u); free(c);
    return r;
}

/* 熵：每个符号都重新数一遍 */
double p2_entropy(const int *a, size_t n) {
    if (n == 0) return 0.0;
    double h = 0;
    for (size_t i = 0; i < n; i++) {
        int dup = 0;
        for (size_t j = 0; j < i; j++) if (a[j] == a[i]) { dup = 1; break; }
        if (dup) continue;
        size_t c = p2_count_eq(a, n, a[i]);
        double p = (double)c / (double)n;
        h -= p * (log(p) / log(2.0));
    }
    return h;
}

double p2_skewness(const double *a, size_t n) {
    if (n < 3) return 0.0;
    double m = p2_mean(a, n);
    double sd = sqrt(p2_variance(a, n));
    if (sd <= 0) return 0.0;
    double s = 0;
    for (size_t i = 0; i < n; i++) {
        double d = (a[i] - m) / sd;
        s += d * d * d;
    }
    return s / (double)n;
}

double p2_zscore_max(const double *a, size_t n) {
    if (n < 2) return 0.0;
    double m = p2_mean(a, n);
    double sd = sqrt(p2_variance(a, n));
    if (sd <= 0) return 0.0;
    double mx = 0;
    for (size_t i = 0; i < n; i++) {
        double z = (a[i] - m) / sd;
        if (z < 0) z = -z;
        if (z > mx) mx = z;
    }
    return mx;
}


/* ================= 第二批 40 个 ================= */

double p2_weighted_mean(const double *a, const double *w, size_t n) {
    double s = 0, sw = 0;
    for (size_t i = 0; i < n; i++) { s += a[i] * w[i]; sw += w[i]; }
    return sw ? s / sw : 0.0;
}

double p2_harmonic_mean(const double *a, size_t n) {
    double s = 0;
    for (size_t i = 0; i < n; i++) {
        if (a[i] <= 0) return 0.0;
        s += 1.0 / a[i];
    }
    return s ? (double)n / s : 0.0;
}

double p2_geometric_mean(const double *a, size_t n) {
    if (!n) return 0.0;
    double s = 0;
    for (size_t i = 0; i < n; i++) {
        if (a[i] <= 0) return 0.0;
        s += log(a[i]);
    }
    return exp(s / (double)n);
}

double p2_trimmed_mean(const double *a, size_t n, double lo, double hi) {
    if (!n) return 0.0;
    double *c = (double *)malloc(n * sizeof(double));
    if (!c) return 0.0;
    memcpy(c, a, n * sizeof(double));
    qsort(c, n, sizeof(double), cmp_d);
    size_t s = (size_t)(lo * (double)n), e = n - (size_t)(hi * (double)n);
    if (e <= s) { free(c); return 0.0; }
    double sum = 0;
    for (size_t i = s; i < e; i++) sum += c[i];
    free(c);
    return sum / (double)(e - s);
}

double p2_winsorize(const double *a, size_t n, double q, double *out) {
    if (!n) return 0.0;
    double *c = (double *)malloc(n * sizeof(double));
    if (!c) return 0.0;
    memcpy(c, a, n * sizeof(double));
    qsort(c, n, sizeof(double), cmp_d);
    size_t s = (size_t)(q * (double)n);
    if (s >= n) s = n - 1;
    double lov = c[s], hiv = c[n - 1 - s];
    double sum = 0;
    for (size_t i = 0; i < n; i++) {
        double v = a[i];
        if (v < lov) v = lov;
        if (v > hiv) v = hiv;
        out[i] = v;
        sum += v;
    }
    free(c);
    return sum / (double)n;
}

double p2_median_abs_dev(const double *a, size_t n) {
    if (!n) return 0.0;
    double m = p2_median(a, n);
    double *d = (double *)malloc(n * sizeof(double));
    if (!d) return 0.0;
    for (size_t i = 0; i < n; i++) d[i] = fabs(a[i] - m);
    double r = p2_median(d, n);
    free(d);
    return r;
}

double p2_p10(const double *a, size_t n) { return p2_percentile(a, n, 0.10); }
double p2_p25(const double *a, size_t n) { return p2_percentile(a, n, 0.25); }
double p2_p75(const double *a, size_t n) { return p2_percentile(a, n, 0.75); }
double p2_p90(const double *a, size_t n) { return p2_percentile(a, n, 0.90); }
double p2_p99(const double *a, size_t n) { return p2_percentile(a, n, 0.99); }

double p2_iqr(const double *a, size_t n) { return p2_p75(a, n) - p2_p25(a, n); }

double p2_range_span(const double *a, size_t n) {
    if (!n) return 0.0;
    double lo = a[0], hi = a[0];
    for (size_t i = 1; i < n; i++) { if (a[i] < lo) lo = a[i]; if (a[i] > hi) hi = a[i]; }
    return hi - lo;
}

double p2_coef_var(const double *a, size_t n) {
    double m = p2_mean(a, n);
    if (m == 0) return 0.0;
    return sqrt(p2_variance(a, n)) / fabs(m);
}

double p2_gini(const double *a, size_t n) {
    if (n < 2) return 0.0;
    double *c = (double *)malloc(n * sizeof(double));
    if (!c) return 0.0;
    memcpy(c, a, n * sizeof(double));
    qsort(c, n, sizeof(double), cmp_d);
    double s = 0;
    for (size_t i = 0; i < n; i++) s += c[i];
    if (s <= 0) { free(c); return 0.0; }
    double g = 0;
    for (size_t i = 0; i < n; i++) g += (2.0 * (double)(i + 1) - (double)n - 1.0) * c[i];
    free(c);
    return g / ((double)n * s);
}

void p2_moving_max(const double *a, size_t n, size_t w, double *out) {
    for (size_t i = 0; i + w <= n; i++) {
        double m = a[i];
        for (size_t j = 1; j < w; j++) if (a[i + j] > m) m = a[i + j];
        out[i] = m;
    }
}

void p2_moving_min(const double *a, size_t n, size_t w, double *out) {
    for (size_t i = 0; i + w <= n; i++) {
        double m = a[i];
        for (size_t j = 1; j < w; j++) if (a[i + j] < m) m = a[i + j];
        out[i] = m;
    }
}

void p2_moving_std(const double *a, size_t n, size_t w, double *out) {
    for (size_t i = 0; i + w <= n; i++) {
        double m = 0;
        for (size_t j = 0; j < w; j++) m += a[i + j];
        m /= (double)w;
        double s = 0;
        for (size_t j = 0; j < w; j++) { double d = a[i + j] - m; s += d * d; }
        out[i] = sqrt(s / (double)(w > 1 ? w - 1 : 1));
    }
}

void p2_ewma(const double *a, size_t n, double alpha, double *out) {
    double prev = n ? a[0] : 0;
    for (size_t i = 0; i < n; i++) {
        prev = alpha * a[i] + (1.0 - alpha) * prev;
        out[i] = prev;
    }
}

void p2_cummax(const double *a, size_t n, double *out) {
    double m = 0;
    for (size_t i = 0; i < n; i++) { if (i == 0 || a[i] > m) m = a[i]; out[i] = m; }
}

double p2_group_min(const int *keys, const double *vals, size_t n, int *uniq, double *mins) {
    size_t m = 0;
    for (size_t i = 0; i < n; i++) {
        size_t f = m;
        for (size_t j = 0; j < m; j++) if (uniq[j] == keys[i]) { f = j; break; }
        if (f == m) { uniq[m] = keys[i]; mins[m] = vals[i]; m++; }
        else if (vals[i] < mins[f]) mins[f] = vals[i];
    }
    return (double)m;
}

double p2_group_max(const int *keys, const double *vals, size_t n, int *uniq, double *maxs) {
    size_t m = 0;
    for (size_t i = 0; i < n; i++) {
        size_t f = m;
        for (size_t j = 0; j < m; j++) if (uniq[j] == keys[i]) { f = j; break; }
        if (f == m) { uniq[m] = keys[i]; maxs[m] = vals[i]; m++; }
        else if (vals[i] > maxs[f]) maxs[f] = vals[i];
    }
    return (double)m;
}

double p2_group_median(const int *keys, const double *vals, size_t n, int *uniq, double *meds) {
    size_t m = 0;
    int *u = (int *)malloc(n * sizeof(int));
    size_t *cnt = (size_t *)calloc(n ? n : 1, sizeof(size_t));
    double **bucket = (double **)calloc(n ? n : 1, sizeof(double *));
    if (!u || !cnt || !bucket) { free(u); free(cnt); free(bucket); return 0.0; }
    for (size_t i = 0; i < n; i++) {
        size_t f = m;
        for (size_t j = 0; j < m; j++) if (u[j] == keys[i]) { f = j; break; }
        if (f == m) { u[m] = keys[i]; cnt[m] = 0; bucket[m] = 0; m++; }
        bucket[f] = (double *)realloc(bucket[f], (cnt[f] + 1) * sizeof(double));
        if (bucket[f]) bucket[f][cnt[f]++] = vals[i];
    }
    for (size_t j = 0; j < m; j++) {
        uniq[j] = u[j];
        meds[j] = bucket[j] ? p2_median(bucket[j], cnt[j]) : 0.0;
        free(bucket[j]);
    }
    free(u); free(cnt); free(bucket);
    return (double)m;
}

double p2_group_var(const int *keys, const double *vals, size_t n, int *uniq, double *vars) {
    size_t m = 0;
    int *u = (int *)malloc(n * sizeof(int));
    size_t *cnt = (size_t *)calloc(n ? n : 1, sizeof(size_t));
    double *sum = (double *)calloc(n ? n : 1, sizeof(double));
    double *sq = (double *)calloc(n ? n : 1, sizeof(double));
    if (!u || !cnt || !sum || !sq) { free(u); free(cnt); free(sum); free(sq); return 0.0; }
    for (size_t i = 0; i < n; i++) {
        size_t f = m;
        for (size_t j = 0; j < m; j++) if (u[j] == keys[i]) { f = j; break; }
        if (f == m) { u[m] = keys[i]; cnt[m] = 0; sum[m] = 0; sq[m] = 0; m++; }
        cnt[f]++; sum[f] += vals[i]; sq[f] += vals[i] * vals[i];
    }
    for (size_t j = 0; j < m; j++) {
        uniq[j] = u[j];
        if (cnt[j] > 1) {
            double mu = sum[j] / (double)cnt[j];
            vars[j] = (sq[j] - (double)cnt[j] * mu * mu) / (double)(cnt[j] - 1);
            if (vars[j] < 0) vars[j] = 0;
        } else vars[j] = 0.0;
    }
    free(u); free(cnt); free(sum); free(sq);
    return (double)m;
}

double p2_group_rank(const int *keys, const double *vals, size_t n, int *uniq, size_t *ranks) {
    size_t m = 0;
    for (size_t i = 0; i < n; i++) {
        size_t f = m;
        for (size_t j = 0; j < m; j++) if (uniq[j] == keys[i]) { f = j; break; }
        if (f == m) { uniq[m] = keys[i]; ranks[m] = 0; m++; }
    }
    for (size_t i = 0; i < n; i++) {
        size_t r = 0;
        for (size_t j = 0; j < n; j++) {
            if (keys[j] == keys[i] && vals[j] < vals[i]) r++;
        }
        for (size_t f = 0; f < m; f++) if (uniq[f] == keys[i]) { ranks[f] = r; break; }
    }
    return (double)m;
}

double p2_covariance(const double *x, const double *y, size_t n) {
    if (n < 2) return 0.0;
    double mx = p2_mean(x, n), my = p2_mean(y, n), s = 0;
    for (size_t i = 0; i < n; i++) s += (x[i] - mx) * (y[i] - my);
    return s / (double)(n - 1);
}

double p2_spearman(const double *x, const double *y, size_t n) {
    if (n < 2) return 0.0;
    double rx[4096], ry[4096];
    if (n > 4096) n = 4096;
    for (size_t i = 0; i < n; i++) {
        size_t a = 0, b = 0;
        for (size_t j = 0; j < n; j++) {
            if (x[j] < x[i]) a++;
            if (y[j] < y[i]) b++;
        }
        rx[i] = (double)a;
        ry[i] = (double)b;
    }
    return p2_corr(rx, ry, n);
}

double p2_kendall(const double *x, const double *y, size_t n) {
    long c = 0, d = 0;
    for (size_t i = 0; i < n; i++)
        for (size_t j = i + 1; j < n; j++) {
            double a = (x[i] - x[j]) * (y[i] - y[j]);
            if (a > 0) c++;
            else if (a < 0) d++;
        }
    long tot = c + d;
    return tot ? (double)(c - d) / (double)tot : 0.0;
}

double p2_r2(const double *x, const double *y, size_t n) {
    double r = p2_corr(x, y, n);
    return r * r;
}

void p2_linear_fit(const double *x, const double *y, size_t n, double *slope, double *intercept) {
    double mx = p2_mean(x, n), my = p2_mean(y, n);
    double sxy = 0, sxx = 0;
    for (size_t i = 0; i < n; i++) {
        double dx = x[i] - mx;
        sxy += dx * (y[i] - my);
        sxx += dx * dx;
    }
    double b = sxx ? sxy / sxx : 0.0;
    if (slope) *slope = b;
    if (intercept) *intercept = my - b * mx;
}

void p2_cdf(const double *a, size_t n, double *out) {
    for (size_t i = 0; i < n; i++) {
        size_t c = 0;
        for (size_t j = 0; j < n; j++) if (a[j] <= a[i]) c++;
        out[i] = (double)c / (double)n;
    }
}

void p2_bucketize(const double *a, size_t n, const double *edges, size_t ne, int *out) {
    for (size_t i = 0; i < n; i++) {
        size_t b = 0;
        for (size_t e = 0; e < ne; e++) if (a[i] >= edges[e]) b = e + 1;
        out[i] = (int)b;
    }
}

double p2_ks_stat(const double *a, const double *b, size_t n) {
    double mx = 0;
    for (size_t i = 0; i < n; i++) {
        double ca = 0, cb = 0;
        for (size_t j = 0; j < n; j++) { if (a[j] <= a[i]) ca++; if (b[j] <= a[i]) cb++; }
        double d = fabs(ca / (double)n - cb / (double)n);
        if (d > mx) mx = d;
    }
    return mx;
}

double p2_chi_square(const int *obs, const int *exp, size_t k) {
    double s = 0;
    for (size_t i = 0; i < k; i++) {
        if (exp[i] <= 0) continue;
        double d = (double)(obs[i] - exp[i]);
        s += d * d / (double)exp[i];
    }
    return s;
}

void p2_diff(const double *a, size_t n, double *out) {
    for (size_t i = 0; i + 1 < n; i++) out[i] = a[i + 1] - a[i];
}

double p2_autocorr(const double *a, size_t n, size_t lag) {
    if (lag >= n || n < 2) return 0.0;
    double m = p2_mean(a, n), s = 0, v = 0;
    for (size_t i = 0; i + lag < n; i++) s += (a[i] - m) * (a[i + lag] - m);
    for (size_t i = 0; i < n; i++) v += (a[i] - m) * (a[i] - m);
    return v > 0 ? s / v : 0.0;
}

void p2_standardize(const double *a, size_t n, double *out) {
    double m = p2_mean(a, n), sd = sqrt(p2_variance(a, n));
    for (size_t i = 0; i < n; i++) out[i] = sd > 0 ? (a[i] - m) / sd : 0.0;
}

void p2_rank_percentile(const double *a, size_t n, double *out) {
    for (size_t i = 0; i < n; i++) {
        size_t c = 0;
        for (size_t j = 0; j < n; j++) if (a[j] < a[i]) c++;
        out[i] = n > 1 ? (double)c / (double)(n - 1) : 0.0;
    }
}

size_t p2_reservoir_sample(const int *a, size_t n, int *out, size_t k, unsigned seed) {
    if (k > n) k = n;
    unsigned s = seed;
    for (size_t i = 0; i < k; i++) out[i] = a[i];
    for (size_t i = k; i < n; i++) {
        s = s * 1103515245u + 12345u;
        size_t j = (size_t)(s % (unsigned)(i + 1));
        if (j < k) out[j] = a[i];
    }
    return k;
}

size_t p2_stratified_sample(const int *keys, size_t n, int *out, size_t k, unsigned seed) {
    size_t m = 0;
    int *u = (int *)malloc(n * sizeof(int));
    size_t *c = (size_t *)calloc(n ? n : 1, sizeof(size_t));
    if (!u || !c) { free(u); free(c); return 0; }
    for (size_t i = 0; i < n; i++) {
        size_t f = m;
        for (size_t j = 0; j < m; j++) if (u[j] == keys[i]) { f = j; break; }
        if (f == m) { u[m] = keys[i]; c[m] = 0; m++; }
        c[f]++;
    }
    unsigned s = seed;
    size_t got = 0;
    for (size_t g = 0; g < m && got < k; g++) {
        size_t take = c[g] * k / n;
        if (take == 0) take = 1;
        for (size_t r = 0; r < take && got < k; r++) {
            size_t idx = (size_t)((s = s * 1103515245u + 12345u) % (unsigned)n);
            out[got++] = keys[idx];
        }
    }
    free(u); free(c);
    return got;
}

double p2_bootstrap_mean(const double *a, size_t n, size_t rounds, unsigned seed) {
    if (!n || !rounds) return 0.0;
    unsigned s = seed;
    double acc = 0;
    for (size_t r = 0; r < rounds; r++) {
        double sum = 0;
        for (size_t i = 0; i < n; i++) {
            s = s * 1103515245u + 12345u;
            sum += a[(size_t)(s % (unsigned)n)];
        }
        acc += sum / (double)n;
    }
    return acc / (double)rounds;
}
