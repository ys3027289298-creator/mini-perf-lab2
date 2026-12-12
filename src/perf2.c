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

/* 一元线性拟合 y = slope*x + intercept（最小二乘）。
 *
 * 两趟中心化：第一趟求两列均值，第二趟累加中心化后的 Sxx/Sxy。
 * 中心化是数值正确的关键——直接用 Σx²、Σxy 的单趟原始求和在大基数小波动
 * 场景会因灾难性抵消把斜率符号都算反（两批一起涨却得到负/错斜率）。
 * 每趟用 4 条独立浮点累加器打破串行依赖、供编译器自动向量化；
 * tail 按 n%4 分块边界处理，n 不被 4 整除也不会越界。零堆分配，O(n)。
 */
void p2_linear_fit(const double *x, const double *y, size_t n, double *slope, double *intercept) {
    if (n == 0) {
        if (slope) *slope = 0.0;
        if (intercept) *intercept = 0.0;
        return;
    }
    double sx0 = 0, sx1 = 0, sx2 = 0, sx3 = 0;
    double sy0 = 0, sy1 = 0, sy2 = 0, sy3 = 0;
    size_t i = 0, lim = n - (n % 4);
    for (; i < lim; i += 4) {
        sx0 += x[i];     sx1 += x[i + 1]; sx2 += x[i + 2]; sx3 += x[i + 3];
        sy0 += y[i];     sy1 += y[i + 1]; sy2 += y[i + 2]; sy3 += y[i + 3];
    }
    for (; i < n; i++) { sx0 += x[i]; sy0 += y[i]; }
    double mx = ((sx0 + sx1) + (sx2 + sx3)) / (double)n;
    double my = ((sy0 + sy1) + (sy2 + sy3)) / (double)n;

    double q0 = 0, q1 = 0, q2 = 0, q3 = 0;   /* Sxx 四路 */
    double r0 = 0, r1 = 0, r2 = 0, r3 = 0;   /* Sxy 四路 */
    i = 0;
    for (; i < lim; i += 4) {
        double d0 = x[i] - mx,     d1 = x[i + 1] - mx;
        double d2 = x[i + 2] - mx, d3 = x[i + 3] - mx;
        double e0 = y[i] - my,     e1 = y[i + 1] - my;
        double e2 = y[i + 2] - my, e3 = y[i + 3] - my;
        q0 += d0 * d0; q1 += d1 * d1; q2 += d2 * d2; q3 += d3 * d3;
        r0 += d0 * e0; r1 += d1 * e1; r2 += d2 * e2; r3 += d3 * e3;
    }
    for (; i < n; i++) {
        double d = x[i] - mx;
        q0 += d * d;
        r0 += d * (y[i] - my);
    }
    double sxx = ((q0 + q1) + (q2 + q3));
    double sxy = ((r0 + r1) + (r2 + r3));
    double b = (sxx != 0.0) ? sxy / sxx : 0.0;
    if (slope) *slope = b;
    if (intercept) *intercept = my - b * mx;
}

/* 高精度参考：朴素两趟，单累加器，仅供测试对照真值，不参与性能路径。 */
void p2_linear_fit_ref(const double *x, const double *y, size_t n,
                       double *slope, double *intercept) {
    if (n == 0) {
        if (slope) *slope = 0.0;
        if (intercept) *intercept = 0.0;
        return;
    }
    double sx = 0, sy = 0;
    for (size_t i = 0; i < n; i++) { sx += x[i]; sy += y[i]; }
    double mx = sx / (double)n, my = sy / (double)n, sxy = 0, sxx = 0;
    for (size_t i = 0; i < n; i++) {
        double dx = x[i] - mx;
        sxy += dx * (y[i] - my);
        sxx += dx * dx;
    }
    double b = (sxx != 0.0) ? sxy / sxx : 0.0;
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
