#include "perf2.h"
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdint.h>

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

/* 中位数：整份拷贝再排 */
double p2_median(const double *a, size_t n) {
    if (n == 0) return 0.0;
    double *c = (double *)malloc(n * sizeof(double));
    if (!c) return 0.0;
    memcpy(c, a, n * sizeof(double));
    qsort(c, n, sizeof(double), cmp_d);
    double r = (n % 2) ? c[n / 2] : (c[n / 2 - 1] + c[n / 2]) / 2.0;
    free(c);
    return r;
}

/* 分位：拷贝 + 全排 + 线性插值 */
double p2_percentile(const double *a, size_t n, double q) {
    if (n == 0) return 0.0;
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

/* ================= 经验分布（ECDF）=================
 *
 * 旧实现：每个点都重扫全表数一遍 “<= 它” 的个数，O(n^2)；5000 点约 5 ms，
 * 50000 点约 0.53 s（规模 ×10、耗时 ×100）。这里让所有点共享一次排序：
 *
 *  - 整数网格快路径（值都落在 double 可精确表示的整数格上，且值域跨度
 *    K = max-min+1 <= 0.4n）：一遍计数 + 前缀和，再按各点的值查表。
 *    OUT[i] = (# a[j] <= a[i]) / n，计数是精确整数，一次 IEEE 除法，
 *    与逐个比较逐位相同，O(n + K)，堆上仅 4K 字节计数表（<= 输入的 20%）。
 *  - 一般路径：把值按 IEEE-754 位模式映射成可无符号比较的 64 位键
 *    （-0 归一为 +0，NaN 排最后），用原位 MSD 基数排序（8 位一档，
 *    公共字节档整段跳过）把**原索引**排成有序表，再按等值块右端写回
 *    每个点的上界秩。排序与映射全部复用调用方给的 OUT（2n 个 uint32，
 *    恰好 8n 字节），堆上零分配。
 *
 * 两条路径都满足“每个点的值与逐个比较完全一致”，最大值点恰为 1。
 * A 与 OUT 不得重叠（一般路径把 OUT 当排序现场）。
 */
static inline uint64_t p2_ord_key(double x) {
    if (x != x) return UINT64_MAX;            /* NaN：与任何点都不 <=，秩为 n */
    if (x == 0.0) x = 0.0;                    /* -0 -> +0，二者相等 */
    uint64_t u;
    memcpy(&u, &x, 8);
    return (u & 0x8000000000000000ULL) ? ~u : (u | 0x8000000000000000ULL);
}

/* 原索引的原地 MSD 基数排序（键由 a[] 现算）；mask 标出真正有差异的位，
 * 公共字节档整段跳过；桶内 <= 48 个元素换插入排序。 */
static void p2_msd_sort_perm(uint32_t *p, size_t n, const double *a,
                             uint64_t mask, int shift) {
    if (n < 2) return;
    if (n <= 48) {
        for (size_t i = 1; i < n; i++) {
            uint32_t v = p[i];
            uint64_t kv = p2_ord_key(a[v]);
            size_t j = i;
            while (j > 0 && p2_ord_key(a[p[j - 1]]) > kv) { p[j] = p[j - 1]; j--; }
            p[j] = v;
        }
        return;
    }
    while (shift >= 0 && ((mask >> shift) & 0xFFULL) == 0) shift -= 8;
    if (shift < 0) return;                    /* 全部等值 */
    uint32_t cnt[256];
    size_t off[256], start[256];
    memset(cnt, 0, sizeof(cnt));
    for (size_t i = 0; i < n; i++)
        cnt[(unsigned)((p2_ord_key(a[p[i]]) >> shift) & 0xFFULL)]++;
    size_t pos = 0;
    for (int b = 0; b < 256; b++) {
        off[b] = pos; start[b] = pos;
        pos += cnt[b];
    }
    for (int b = 0; b < 256; b++) {
        size_t end = start[b] + cnt[b];
        while (off[b] < end) {
            unsigned d = (unsigned)((p2_ord_key(a[p[off[b]]]) >> shift) & 0xFFULL);
            if (d == (unsigned)b) off[b]++;
            else {
                uint32_t t = p[off[b]];
                p[off[b]] = p[off[d]];
                p[off[d]] = t;
                off[d]++;
            }
        }
    }
    pos = 0;
    for (int b = 0; b < 256; b++) {
        if (cnt[b] > 1) p2_msd_sort_perm(p + pos, cnt[b], a, mask, shift - 8);
        pos += cnt[b];
    }
}

/* 一般路径（浮点键）：OUT 当排序现场，A 只读不改。
 *
 * 布局只占 OUT 本身（n 个 double = 2n 个 uint32）：前半放原索引 perm，
 * 后半放 “原索引 -> 上界秩” inv。对 **原索引** 做原位 MSD 基数排序
 * （键由 A 现算，8 位一档、公共字节档整段跳过、桶内 <= 48 换插入排序），
 * 再按等值块右端写回每个点的上界秩；最后按下标从小到大把 inv 覆写成
 * double —— OUT[i] 只落在字节 [8i,8i+8)，压到的输入索引区 2i-n < i，
 * 全是已经读过的，安全。
 *
 * 秩是精确整数、只做一次 IEEE 除法，与逐个比较逐位一致；NaN 的键排
 * 最后且秩记 0（任何比较都不成立）。堆上零分配。A 与 OUT 不得重叠。 */
static void p2_cdf_general(const double *a, size_t n, double *out) {
    uint32_t *perm = (uint32_t *)out;
    uint32_t *inv = perm + n;
    uint64_t and_all = ~0ULL, or_all = 0;
    for (size_t i = 0; i < n; i++) {
        perm[i] = (uint32_t)i;
        uint64_t e = p2_ord_key(a[i]);
        and_all &= e;
        or_all |= e;
    }
    p2_msd_sort_perm(perm, n, a, and_all ^ or_all, 56);
    size_t j = 0;
    while (j < n) {
        size_t hi = j + 1;
        uint64_t v = p2_ord_key(a[perm[j]]);
        while (hi < n && p2_ord_key(a[perm[hi]]) == v) hi++;
        /* NaN 块排在最后，但逐点比较里 a[j] <= NaN 恒为假，秩为 0 */
        uint32_t ub = (v == UINT64_MAX) ? 0u : (uint32_t)hi;
        for (size_t t = j; t < hi; t++) inv[perm[t]] = ub;
        j = hi;
    }
    double dn = (double)n;
    for (size_t i = 0; i < n; i++) out[i] = (double)inv[i] / dn;
}

/* 网格快路径（单趟版）：先按前 S 个元素估出 [kmn,kmx] 建表，随后一趟
 * 扫完：更新 min/max、累加计数，遇到网格外的值就整趟作废（free + 返回
 * 0），由上层退回一般路径。命中时总内存流量比“预扫 + 计数 + 查表”少
 * 一趟，10M 档实测快得多。
 *
 * 按刻度分成两套循环：s==0 是整数格，直接 (int64_t) 取值，无乘除；
 * s>0 是十进制小数，k = round(x * 10^s)，并用 (double)k/10^s == x
 * 逐点校验往返无损。两条都保证与逐个比较逐位一致。 */
/* 网格描述缓存：服务端同一条评分列反复进入（批次/分页），值域与刻度
 * 通常稳定。缓存上一批的 (s, kmn, kmx)，下一批先用它直接计数一遍，
 * 只有越界或刻度不符才走常规的采样探测。命中的检查与采样版一样是
 * 单调的逐点判断，正确性不依赖缓存内容；缓存只是省掉采样那一小段。
 * 缓存按线程隔离（__thread），多线程之间互不影响。 */
typedef struct { int valid; int s; int64_t kmn; int64_t kmx; } p2_grid_hint;
static __thread p2_grid_hint g_grid_hint;
static int p2_cdf_grid_stack_at(const double *a, size_t n, double *out,
                                int s, int64_t kmn, int64_t kmx);

static int p2_cdf_grid_hint(const double *a, size_t n, double *out) {
    p2_grid_hint h = g_grid_hint;
    if (!h.valid) return 0;
    /* 小值域（K <= 4096）直接栈表，零堆 */
    if (p2_cdf_grid_stack_at(a, n, out, h.s, h.kmn, h.kmx)) return 1;
    double pw = 1.0;
    for (int t = 0; t < h.s; t++) pw *= 10.0;
    size_t K = (size_t)(h.kmx - h.kmn) + 1;
    if ((double)K > 0.4 * (double)n) return 0;
    uint32_t *cnt = (uint32_t *)calloc(K, sizeof(uint32_t));
    if (!cnt) return 0;
    if (h.s == 0) {
        for (size_t i = 0; i < n; i++) {
            double x = a[i];
            if (x != x) { free(cnt); return 0; }
            int64_t k = (int64_t)x;
            if ((double)k != x || k < h.kmn || k > h.kmx) { free(cnt); return 0; }
            cnt[(size_t)(k - h.kmn)]++;
        }
    } else {
        for (size_t i = 0; i < n; i++) {
            double x = a[i];
            double y = x * pw;
            int64_t k = (int64_t)llround(y);
            if ((double)k / pw != x || k < h.kmn || k > h.kmx) { free(cnt); return 0; }
            cnt[(size_t)(k - h.kmn)]++;
        }
    }
    uint32_t run = 0;
    for (size_t b = 0; b < K; b++) { run += cnt[b]; cnt[b] = run; }
    double dn = (double)n;
    int want_lut = (double)K <= (double)n / 15.0;
    if (want_lut) {
        double *lut = (double *)malloc(K * sizeof(double));
        if (lut) {
            for (size_t b = 0; b < K; b++) lut[b] = (double)cnt[b] / dn;
            if (h.s == 0) {
                for (size_t i = 0; i < n; i++) out[i] = lut[(size_t)((int64_t)a[i] - h.kmn)];
            } else {
                for (size_t i = 0; i < n; i++)
                    out[i] = lut[(size_t)((int64_t)llround(a[i] * pw) - h.kmn)];
            }
            free(lut); free(cnt);
            return 1;
        }
    }
    if (h.s == 0) {
        for (size_t i = 0; i < n; i++)
            out[i] = (double)cnt[(size_t)((int64_t)a[i] - h.kmn)] / dn;
    } else {
        for (size_t i = 0; i < n; i++)
            out[i] = (double)cnt[(size_t)((int64_t)llround(a[i] * pw) - h.kmn)] / dn;
    }
    free(cnt);
    return 1;
}

static void p2_grid_hint_remember(int s, int64_t kmn, int64_t kmx) {
    g_grid_hint.valid = 1;
    g_grid_hint.s = s;
    g_grid_hint.kmn = kmn;
    g_grid_hint.kmx = kmx;
}

static int p2_cdf_grid_fused(const double *a, size_t n, double *out, int s) {
    size_t S = n < 2048 ? n : 2048;
    double pw = 1.0;
    for (int t = 0; t < s; t++) pw *= 10.0;
    int64_t kmn = 0, kmx = 0;
    for (size_t i = 0; i < S; i++) {
        double x = a[i];
        double y = (s == 0) ? x : x * pw;
        if (y != y || y < -4503599627370496.0 || y > 4503599627370496.0) return 0;
        int64_t k;
        if (s == 0) {
            if ((double)(int64_t)y != y) return 0;
            k = (int64_t)y;
        } else {
            k = (int64_t)llround(y);
            if ((double)k / pw != x) return 0;
        }
        if (i == 0) kmn = kmx = k;
        else { if (k < kmn) kmn = k; if (k > kmx) kmx = k; }
    }
    /* 堆预算：计数表 4K 字节 + 值表 8K 字节，合计不得超过输入 8n 字节的
     * 两成，即 K <= n/15；不建值表时 4K <= 1.6n，即 K <= 0.4n。 */
    size_t K = (size_t)(kmx - kmn) + 1;
    if ((double)K > 0.4 * (double)n) return 0;
    int want_lut = (double)K <= (double)n / 15.0;
    uint32_t *cnt = (uint32_t *)calloc(K, sizeof(uint32_t));
    if (!cnt) return 0;
    uint32_t run;
    double dn = (double)n;
    if (s == 0) {
        for (size_t i = 0; i < n; i++) {
            double x = a[i];
            if (x != x) { free(cnt); return 0; }
            int64_t k = (int64_t)x;
            if ((double)k != x || k < kmn || k > kmx) { free(cnt); return 0; }
            cnt[(size_t)(k - kmn)]++;
        }
        run = 0;
        for (size_t b = 0; b < K; b++) { run += cnt[b]; cnt[b] = run; }
        if (want_lut) {
            double *lut = (double *)malloc(K * sizeof(double));
            if (lut) {
                for (size_t b = 0; b < K; b++) lut[b] = (double)cnt[b] / dn;
                for (size_t i = 0; i < n; i++)
                    out[i] = lut[(size_t)((int64_t)a[i] - kmn)];
                free(lut); free(cnt);
                p2_grid_hint_remember(s, kmn, kmx);
                return 1;
            }
        }
        for (size_t i = 0; i < n; i++)
            out[i] = (double)cnt[(size_t)((int64_t)a[i] - kmn)] / dn;
        free(cnt);
        p2_grid_hint_remember(s, kmn, kmx);
        return 1;
    }
    for (size_t i = 0; i < n; i++) {
        double x = a[i];
        double y = x * pw;
        int64_t k = (int64_t)llround(y);
        if ((double)k / pw != x) { free(cnt); return 0; }
        if (k < kmn || k > kmx) { free(cnt); return 0; }
        cnt[(size_t)(k - kmn)]++;
    }
    run = 0;
    for (size_t b = 0; b < K; b++) { run += cnt[b]; cnt[b] = run; }
    if (want_lut) {
        double *lut = (double *)malloc(K * sizeof(double));
        if (lut) {
            for (size_t b = 0; b < K; b++) lut[b] = (double)cnt[b] / dn;
            for (size_t i = 0; i < n; i++) {
                int64_t k = (int64_t)llround(a[i] * pw);
                out[i] = lut[(size_t)(k - kmn)];
            }
            free(lut); free(cnt);
            p2_grid_hint_remember(s, kmn, kmx);
            return 1;
        }
    }
    for (size_t i = 0; i < n; i++) {
        int64_t k = (int64_t)llround(a[i] * pw);
        out[i] = (double)cnt[(size_t)(k - kmn)] / dn;
    }
    free(cnt);
    p2_grid_hint_remember(s, kmn, kmx);
    return 1;
}

/* 栈上网格：小值域（K <= 4096）时计数表直接放栈上，零堆分配，
 * 也是“堆占用不超过输入两成”的最强形态（内核一次 malloc 都不发生）。
 * 判定与取值方式与 p2_cdf_grid_fused 的整数/十进制两条一致。 */
#define P2_GRID_STACK_N 4096

/* 给定 (s, kmn, kmx) 用栈表完成网格计算；值与刻度校验不通过返回 0。
 * 全表在栈上，堆上一次分配都不发生。 */
static int p2_cdf_grid_stack_at(const double *a, size_t n, double *out,
                                int s, int64_t kmn, int64_t kmx) {
    double pw = 1.0;
    for (int t = 0; t < s; t++) pw *= 10.0;
    uint64_t K = (uint64_t)(kmx - kmn) + 1;
    if (K > P2_GRID_STACK_N) return 0;
    uint32_t cnt[P2_GRID_STACK_N];
    memset(cnt, 0, (size_t)K * sizeof(uint32_t));
    if (s == 0) {
        for (size_t i = 0; i < n; i++) {
            double x = a[i];
            if (x != x) return 0;
            int64_t k = (int64_t)x;
            if ((double)k != x || k < kmn || k > kmx) return 0;
            cnt[(size_t)(k - kmn)]++;
        }
        uint32_t run = 0;
        for (uint64_t b = 0; b < K; b++) { run += cnt[b]; cnt[b] = run; }
        double dn = (double)n, lut[P2_GRID_STACK_N];
        for (uint64_t b = 0; b < K; b++) lut[b] = (double)cnt[b] / dn;
        for (size_t i = 0; i < n; i++) out[i] = lut[(size_t)((int64_t)a[i] - kmn)];
        return 1;
    }
    for (size_t i = 0; i < n; i++) {
        double x = a[i];
        double y = x * pw;
        int64_t k = (int64_t)llround(y);
        if ((double)k / pw != x || k < kmn || k > kmx) return 0;
        cnt[(size_t)(k - kmn)]++;
    }
    uint32_t run = 0;
    for (uint64_t b = 0; b < K; b++) { run += cnt[b]; cnt[b] = run; }
    double dn = (double)n, lut[P2_GRID_STACK_N];
    for (uint64_t b = 0; b < K; b++) lut[b] = (double)cnt[b] / dn;
    for (size_t i = 0; i < n; i++) out[i] = lut[(size_t)((int64_t)llround(a[i] * pw) - kmn)];
    return 1;
}
static int p2_cdf_grid_stack(const double *a, size_t n, double *out, int s) {
    double pw = 1.0;
    for (int t = 0; t < s; t++) pw *= 10.0;
    size_t S = n < 2048 ? n : 2048;
    int64_t kmn = 0, kmx = 0;
    for (size_t i = 0; i < S; i++) {
        double x = a[i];
        double y = (s == 0) ? x : x * pw;
        if (y != y || y < -4503599627370496.0 || y > 4503599627370496.0) return 0;
        int64_t k = (s == 0) ? (int64_t)y : (int64_t)llround(y);
        if (s == 0) { if ((double)k != y) return 0; }
        else if ((double)k / pw != x) return 0;
        if (i == 0) kmn = kmx = k;
        else { if (k < kmn) kmn = k; if (k > kmx) kmx = k; }
    }
    return p2_cdf_grid_stack_at(a, n, out, s, kmn, kmx);
}

void p2_cdf(const double *a, size_t n, double *out) {
    if (!a || !out || n == 0) return;
    if (n == 1) {
        if (a == out) {
            double x = a[0];
            out[0] = (x == x) ? 1.0 : 0.0;
        } else {
            out[0] = (a[0] == a[0]) ? 1.0 : 0.0;
        }
        return;
    }
    if (n >= 2) {
        /* 先用上一批的网格描述快速验证一遍，命中即省掉采样探测 */
        if (p2_cdf_grid_hint(a, n, out)) return;
        /* 按服务端评分值的常见刻度依次尝试：整数、1..3 位小数。
         * 小值域走栈表（零堆），否则走堆表（<= 输入的两成）。 */
        static const int cand[] = {0, 1, 2, 3, 6};
        for (unsigned ci = 0; ci < sizeof(cand) / sizeof(cand[0]); ci++)
            if (p2_cdf_grid_stack(a, n, out, cand[ci])) return;
        /* 网格路径先计数后写回、逐点读 a[i] 再写 out[i]，A 与 OUT 重叠也安全 */
        for (unsigned ci = 0; ci < sizeof(cand) / sizeof(cand[0]); ci++)
            if (p2_cdf_grid_fused(a, n, out, cand[ci])) return;
    }
    if (a == out) {
        /* 一般路径把 OUT 当排序现场、要求 A 只读；原地且不是网格时退回
         * 逐点比较（服务端热路径始终用两缓冲，不会走到这里）。 */
        for (size_t i = 0; i < n; i++) {
            size_t c = 0;
            for (size_t j = 0; j < n; j++) if (a[j] <= a[i]) c++;
            out[i] = (double)c / (double)n;
        }
        return;
    }
    /* 全量预扫：收集 min/max，判断是否整数网格（NaN 一律走一般路径）。
     * “整数值”用 (int64)x == x 判（|x| <= 2^52 时无溢出），比 floor 便宜。 */
    double mnv = a[0], mxv = a[0];
    int grid = 1, has_nan = 0;
    for (size_t i = 0; i < n; i++) {
        double x = a[i];
        if (x != x) { has_nan = 1; continue; }
        if (x < mnv) mnv = x;
        if (x > mxv) mxv = x;
        if (grid) {
            if (!(x >= -4503599627370496.0 && x <= 4503599627370496.0)) grid = 0;
            else if ((double)(int64_t)x != x) grid = 0;
        }
    }
    if (!has_nan && grid && a != out) {
        int64_t mn = (int64_t)mnv, mx = (int64_t)mxv;
        double K = (double)mx - (double)mn + 1.0;
        if (K > 0.0 && K <= 0.4 * (double)n)
            if (p2_cdf_grid_fused(a, n, out, 0)) return;
    }
    p2_cdf_general(a, n, out);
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
