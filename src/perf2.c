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

/* ================= 组中位数：单趟窗口候选 + 精确选择 =================
 *
 * 旧实现为每组反复 realloc 造桶、再对整组 qsort，9 组 × 100 万要十秒级。
 * 新实现按“键→组”映射把数据看成 m 条独立的列，核心是每个组只实际
 * 搬一次性状窗口内的候选值：
 *   1) 一趟扫键建组表（键域紧凑用直接映射、否则开址哈希），组顺序保持
 *      每组键首次出现的次序，同趟计数；
 *   2) 按位置等距抽 32 元一簇（约 6.5 万点）作样本，样本按 (组, 值)
 *      排好后为每组取一个带余量的名次窗口 [lo, hi]——窗口边界都来自
 *      样本真实值，不是猜测的桶边界；
 *   3) 再做一趟全量扫描：每组精确计数“严格小于 lo”的个数 below，并把
 *      落在 [lo, hi] 的值搬进候选缓冲；若这一窗口确实覆盖了第
 *      floor((c-1)/2)、floor(c/2) 两个名次（below ≤ k1 ≤ k2 < below+候选数），
 *      就在候选上做三路内省选择得到精确名次；
 *   4) 窗口没盖住（分布极端偏斜）或样本太少时，回退到直方图定位或按组
 *      物化 + 精确选择，任何回退都仍是精确值、不降级。
 *
 * 组内全等（min == max）、单元素组直接取该值；NaN 无法建立全序，走回退。
 * 偶数长度取中间两数之和除以 2，与 p2_median 同式。
 */

static void gm_isort(double *a, size_t n) {
    for (size_t i = 1; i < n; i++) {
        double v = a[i];
        size_t j = i;
        while (j > 0 && a[j - 1] > v) { a[j] = a[j - 1]; j--; }
        a[j] = v;
    }
}

static void gm_swap(double *a, double *b) { double t = *a; *a = *b; *b = t; }

/* 三路内省选择：返回第 k 小（0 基）。返回后 a[k] 为第 k 名，左侧均不大于
 * 它、右侧均不小于它，因此可在 a+k+1 起继续求更高名次。 */
static double gm_select(double *a, size_t n, size_t k) {
    size_t lo = 0, hi = n;
    size_t depth = 0;
    for (size_t t = n; t > 1; t >>= 1) depth++;
    depth = depth * 2 + 4;
    while (hi - lo > 32) {
        if (depth-- == 0) { gm_isort(a + lo, hi - lo); return a[k]; }
        size_t m = lo + (hi - lo) / 2;
        if (a[m] < a[lo]) gm_swap(&a[m], &a[lo]);
        if (a[hi - 1] < a[lo]) gm_swap(&a[hi - 1], &a[lo]);
        if (a[hi - 1] < a[m]) gm_swap(&a[hi - 1], &a[m]);
        double p = a[m];
        size_t lt = lo, gt = hi, i = lo;
        while (i < gt) {
            double v = a[i];
            if (v < p) { gm_swap(&a[lt], &a[i]); lt++; i++; }
            else if (v > p) { gt--; gm_swap(&a[i], &a[gt]); }
            else i++;
        }
        if (k < lt) hi = lt;
        else if (k < gt) return p;
        else lo = gt;
    }
    gm_isort(a + lo, hi - lo);
    return a[k];
}

/* 组表 */
typedef struct { int key; int32_t gid; } gm_ent;

typedef struct {
    int hash;
    int32_t *gid;
    int64_t kmin;
    uint64_t span;
    gm_ent *h;
    uint32_t hmask;
    int *uniq;
    size_t m, cap;
    size_t *cnt;
} gm_map;

static inline uint32_t gm_hash(int key) {
    uint64_t x = (uint64_t)(uint32_t)key;
    x ^= x >> 33; x *= 0xff51afd7ed558ccdULL; x ^= x >> 33;
    return (uint32_t)x;
}

static int gm_grow(gm_map *M) {
    size_t nc = M->cap ? M->cap * 2 : 16;
    int *nu = realloc(M->uniq, nc * sizeof(int));
    if (!nu) return 0;
    M->uniq = nu;
    size_t *ncnt = realloc(M->cnt, nc * sizeof(size_t));
    if (!ncnt) return 0;
    M->cnt = ncnt;
    M->cap = nc;
    return 1;
}

static void gm_free(gm_map *M) {
    free(M->gid); free(M->h); free(M->uniq); free(M->cnt);
}

/* 建组表并计数。成功返回 1，组顺序按首次出现。 */
static int gm_build(gm_map *M, const int *keys, size_t n, int *uniq) {
    memset(M, 0, sizeof *M);
    M->cap = 16;
    M->uniq = malloc(M->cap * sizeof(int));
    M->cnt = malloc(M->cap * sizeof(size_t));
    if (!M->uniq || !M->cnt) return 0;
    int64_t mn = keys[0], mx = keys[0];
    for (size_t i = 1; i < n; i++) {
        int64_t k = keys[i];
        if (k < mn) mn = k;
        if (k > mx) mx = k;
    }
    uint64_t span = (uint64_t)(mx - mn) + 1;
    if (span <= ((uint64_t)1 << 24) && span <= (uint64_t)64 * n + 256) {
        M->gid = malloc((size_t)span * sizeof(int32_t));
        if (!M->gid) return 0;
        memset(M->gid, 0xff, (size_t)span * sizeof(int32_t));
        M->kmin = mn;
        M->span = span;
        for (size_t i = 0; i < n; i++) {
            int32_t b = (int32_t)((int64_t)keys[i] - mn);
            int32_t g = M->gid[b];
            if (g < 0) {
                if (M->m == M->cap && !gm_grow(M)) return 0;
                g = (int32_t)M->m++;
                M->gid[b] = g;
                M->uniq[g] = keys[i];
                M->cnt[g] = 1;
            } else {
                M->cnt[g]++;
            }
        }
    } else {
        /* 开址哈希：装载率到 3/4 前先扩容重排，避免表满后线性探测死循环 */
        uint32_t cap = 64;
        M->h = malloc((size_t)cap * sizeof(gm_ent));
        if (!M->h) return 0;
        memset(M->h, 0xff, (size_t)cap * sizeof(gm_ent));
        M->hmask = cap - 1;
        M->m = 0;
        for (size_t i = 0; i < n; i++) {
            int key = keys[i];
            /* 探测已有键 */
            uint32_t j = gm_hash(key) & M->hmask;
            int found = 0;
            for (;;) {
                if (M->h[j].gid < 0) break;
                if (M->h[j].key == key) { M->cnt[M->h[j].gid]++; found = 1; break; }
                j = (j + 1) & M->hmask;
            }
            if (found) continue;
            if (M->m == M->cap && !gm_grow(M)) return 0;
            /* 新键；若装载率会超 3/4，先扩容再插入 */
            if ((uint64_t)(M->m + 1) * 4 > (uint64_t)cap * 3) {
                uint32_t ncap = cap * 2;
                if (ncap < cap || cap >= (1u << 27)) return 0;
                gm_ent *nh = malloc((size_t)ncap * sizeof(gm_ent));
                if (!nh) return 0;
                memset(nh, 0xff, (size_t)ncap * sizeof(gm_ent));
                uint32_t nmask = ncap - 1;
                for (uint32_t t = 0; t < cap; t++) {
                    if (M->h[t].gid < 0) continue;
                    uint32_t q = gm_hash(M->h[t].key) & nmask;
                    while (nh[q].gid >= 0) q = (q + 1) & nmask;
                    nh[q] = M->h[t];
                }
                free(M->h);
                M->h = nh;
                cap = ncap;
                M->hmask = nmask;
                j = gm_hash(key) & M->hmask;
                while (M->h[j].gid >= 0) j = (j + 1) & M->hmask;
            }
            M->h[j].key = key;
            M->h[j].gid = (int32_t)M->m;
            M->uniq[M->m] = key;
            M->cnt[M->m] = 1;
            M->m++;
        }
        M->hash = 1;
    }
    for (size_t g = 0; g < M->m; g++) uniq[g] = M->uniq[g];
    return 1;
}

static inline int32_t gm_lookup(gm_map *M, int key) {
    if (!M->hash) return M->gid[(size_t)((int64_t)key - M->kmin)];
    uint32_t j = gm_hash(key) & M->hmask;
    for (;;) {
        if (M->h[j].gid < 0) return -1;
        if (M->h[j].key == key) return M->h[j].gid;
        j = (j + 1) & M->hmask;
    }
}

/* 回退：按组物化后逐组精确选择 */
static int gm_slow(gm_map *M, const int *keys, const double *vals, size_t n,
                   double *meds) {
    size_t m = M->m;
    size_t *start = malloc((m + 1) * sizeof(size_t));
    double *buf = malloc((n ? n : 1) * sizeof(double));
    size_t *cur = malloc((m ? m : 1) * sizeof(size_t));
    if (!start || !buf || !cur) { free(start); free(buf); free(cur); return 0; }
    start[0] = 0;
    for (size_t g = 0; g < m; g++) start[g + 1] = start[g] + M->cnt[g];
    memcpy(cur, start, m * sizeof(size_t));
    for (size_t i = 0; i < n; i++) {
        int32_t g = gm_lookup(M, keys[i]);
        buf[cur[g]++] = vals[i];
    }
    size_t maxc = 0;
    for (size_t g = 0; g < m; g++) if (M->cnt[g] > maxc) maxc = M->cnt[g];
    double *w = malloc((maxc ? maxc : 1) * sizeof(double));
    if (!w) { free(start); free(buf); free(cur); return 0; }
    for (size_t g = 0; g < m; g++) {
        size_t c = M->cnt[g];
        double *b = buf + start[g];
        if (c == 0) { meds[g] = 0.0; continue; }
        double gmn = b[0], gmx = b[0];
        for (size_t i = 1; i < c; i++) {
            if (b[i] < gmn) gmn = b[i];
            if (b[i] > gmx) gmx = b[i];
        }
        if (gmn == gmx) { meds[g] = gmn; continue; }
        size_t k1 = (c - 1) / 2, k2 = c / 2;
        memcpy(w, b, c * sizeof(double));
        double lo = gm_select(w, c, k1);
        if (k1 == k2) { meds[g] = lo; continue; }
        double hi = gm_select(w + k1 + 1, c - k1 - 1, k2 - k1 - 1);
        meds[g] = (lo + hi) / 2.0;
    }
    free(w); free(start); free(buf); free(cur);
    return 1;
}

double p2_group_median(const int *keys, const double *vals, size_t n,
                       int *uniq, double *meds) {
    if (!keys || !vals || !uniq || !meds) return 0.0;
    if (n == 0) return 0.0;

    gm_map M;
    if (!gm_build(&M, keys, n, uniq)) { gm_free(&M); return 0.0; }
    size_t m = M.m;
    if (m == 0) { gm_free(&M); return 0.0; }
    if (m == 1) {
        /* 单组：整份即该组，避免任何分组开销 */
        double *w = malloc(n * sizeof(double));
        if (!w) { gm_free(&M); return 0.0; }
        double mn = vals[0], mx = vals[0];
        for (size_t i = 1; i < n; i++) {
            if (vals[i] < mn) mn = vals[i];
            if (vals[i] > mx) mx = vals[i];
        }
        if (mn == mx) meds[0] = mn;
        else {
            size_t k1 = (n - 1) / 2, k2 = n / 2;
            memcpy(w, vals, n * sizeof(double));
            double lo = gm_select(w, n, k1);
            if (k1 == k2) meds[0] = lo;
            else {
                double hi = gm_select(w + k1 + 1, n - k1 - 1, k2 - k1 - 1);
                meds[0] = (lo + hi) / 2.0;
            }
        }
        free(w);
        gm_free(&M);
        return 1.0;
    }

    /* 样本：等距 32 元一簇，约 64K 点 */
    enum { GM_RUN = 32 };
    size_t nruns = 65536 / GM_RUN;
    if (nruns < 1) nruns = 1;
    if (nruns > n / GM_RUN + 1) nruns = n / GM_RUN + 1;
    size_t smax = nruns * GM_RUN;
    int32_t *sg = malloc(smax * sizeof(int32_t));
    double *sv = malloc(smax * sizeof(double));
    size_t *sstart = calloc(m + 1, sizeof(size_t));
    double *ssorted = malloc((smax ? smax : 1) * sizeof(double));
    size_t *scur = malloc((m ? m : 1) * sizeof(size_t));
    int sparse_ok = sg && sv && sstart && ssorted && scur;
    size_t sc = 0;
    if (sparse_ok) {
        for (size_t r = 0; r < nruns; r++) {
            size_t base = (size_t)(((uint64_t)r * n) / nruns);
            size_t lim = base + GM_RUN;
            if (lim > n) lim = n;
            for (size_t i = base; i < lim; i++) {
                double v = vals[i];
                if (v != v) continue;              /* NaN：样本里跳过 */
                int32_t g = gm_lookup(&M, keys[i]);
                sg[sc] = g;
                sv[sc] = v;
                sc++;
            }
        }
        for (size_t i = 0; i < sc; i++) sstart[sg[i] + 1]++;
        for (size_t g = 0; g < m; g++) sstart[g + 1] += sstart[g];
        memcpy(scur, sstart, m * sizeof(size_t));
        for (size_t i = 0; i < sc; i++) ssorted[scur[sg[i]]++] = sv[i];
        for (size_t g = 0; g < m; g++) {
            size_t c = sstart[g + 1] - sstart[g];
            if (c > 1) qsort(ssorted + sstart[g], c, sizeof(double), cmp_d);
        }
    }
    free(sg); free(sv); free(scur);
    if (!sparse_ok) {
        free(sstart); free(ssorted);
        int r = gm_slow(&M, keys, vals, n, meds);
        gm_free(&M);
        return r ? (double)m : 0.0;
    }

    /* 每组窗口 [lo, hi]，容量预留 4 倍期望 + 64；期望候选总量受 n 约束 */
    double *wlo = malloc(m * sizeof(double));
    double *whi = malloc(m * sizeof(double));
    size_t *below = malloc(m * sizeof(size_t));
    size_t *ccap = malloc(m * sizeof(size_t));
    size_t *ccur = malloc(m * sizeof(size_t));
    double **cbuf = malloc(m * sizeof(double *));
    int win_ok = wlo && whi && below && ccap && ccur && cbuf;
    size_t total_cap = 0;
    if (win_ok) {
        for (size_t g = 0; g < m; g++) {
            size_t c = M.cnt[g];
            size_t s0 = sstart[g], sn = sstart[g + 1] - s0;
            if (c < 2 || sn < 64) { win_ok = 0; break; }
            size_t k1 = (c - 1) / 2, k2 = c / 2;
            size_t slack = c / 32 + 64;
            double r1 = ((double)k1 - (double)slack) * (double)(sn - 1) / (double)c;
            double r2 = ((double)k2 + (double)slack) * (double)(sn - 1) / (double)c;
            long i1 = (long)r1, i2 = (long)r2;
            if (i1 < 0) i1 = 0;
            if (i2 < 0) i2 = 0;
            if (i2 >= (long)sn) i2 = (long)sn - 1;
            if (i1 > i2) i1 = i2;
            wlo[g] = ssorted[s0 + i1];
            whi[g] = ssorted[s0 + i2];
            size_t est = (size_t)((double)c * (double)(i2 - i1 + 1) / (double)sn);
            size_t cap = est * 4 + 64;
            if (cap > c) cap = c;
            ccap[g] = cap;
            total_cap += cap;
        }
    }
    free(sstart); free(ssorted);
    if (!win_ok) {
        free(wlo); free(whi); free(below); free(ccap); free(ccur); free(cbuf);
        int r = gm_slow(&M, keys, vals, n, meds);
        gm_free(&M);
        return r ? (double)m : 0.0;
    }
    double *arena = malloc((total_cap ? total_cap : 1) * sizeof(double));
    if (!arena) {
        free(wlo); free(whi); free(below); free(ccap); free(ccur); free(cbuf);
        int r = gm_slow(&M, keys, vals, n, meds);
        gm_free(&M);
        return r ? (double)m : 0.0;
    }
    size_t o = 0;
    for (size_t g = 0; g < m; g++) { cbuf[g] = arena + o; o += ccap[g]; }

    /* 单趟全量：精确 below + 收集窗口内候选 */
    for (size_t g = 0; g < m; g++) { below[g] = 0; ccur[g] = 0; }
    int overflow = 0, nan_seen = 0;
    if (!M.hash) {
        const int32_t *gid = M.gid;
        int64_t kmin = M.kmin;
        for (size_t i = 0; i < n; i++) {
            unsigned g = (unsigned)gid[(size_t)((int64_t)keys[i] - kmin)];
            double v = vals[i];
            if (v != v) { nan_seen = 1; break; }
            if (v < wlo[g]) below[g]++;
            else if (v <= whi[g]) {
                if (ccur[g] < ccap[g]) cbuf[g][ccur[g]++] = v;
                else { overflow = 1; break; }
            }
        }
    } else {
        for (size_t i = 0; i < n; i++) {
            unsigned g = (unsigned)gm_lookup(&M, keys[i]);
            double v = vals[i];
            if (v != v) { nan_seen = 1; break; }
            if (v < wlo[g]) below[g]++;
            else if (v <= whi[g]) {
                if (ccur[g] < ccap[g]) cbuf[g][ccur[g]++] = v;
                else { overflow = 1; break; }
            }
        }
    }
    int okwin = !overflow && !nan_seen;
    if (okwin) {
        for (size_t g = 0; g < m; g++) {
            size_t c = M.cnt[g];
            size_t k1 = (c - 1) / 2, k2 = c / 2;
            if (!(below[g] <= k1 && k2 < below[g] + ccur[g])) { okwin = 0; break; }
        }
    }
    if (okwin) {
        double *w = malloc((n ? n : 1) * sizeof(double));
        if (!w) okwin = 0;
        if (okwin) {
            for (size_t g = 0; g < m; g++) {
                size_t c = M.cnt[g];
                size_t k1 = (c - 1) / 2, k2 = c / 2;
                size_t base = below[g];
                double *b = cbuf[g];
                size_t cc = ccur[g];
                if (c == 0) { meds[g] = 0.0; continue; }
                if (cc == 1) { meds[g] = b[0]; continue; }
                memcpy(w, b, cc * sizeof(double));
                double lo = gm_select(w, cc, k1 - base);
                if (k1 == k2) { meds[g] = lo; continue; }
                double hi = gm_select(w + (k1 - base) + 1,
                                      cc - (k1 - base) - 1,
                                      (k2 - base) - (k1 - base) - 1);
                meds[g] = (lo + hi) / 2.0;
            }
        }
        free(w);
    }
    free(arena); free(wlo); free(whi); free(below); free(ccap); free(ccur);
    free(cbuf);
    if (!okwin) {
        int r = gm_slow(&M, keys, vals, n, meds);
        gm_free(&M);
        return r ? (double)m : 0.0;
    }
    gm_free(&M);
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
