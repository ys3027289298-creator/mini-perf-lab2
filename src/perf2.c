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
