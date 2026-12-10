#include "perf2.h"
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdint.h>
#include <limits.h>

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

/* ================= 熵：单遍频表（替代“每个符号重扫整份数据”） =================
 *
 * 旧实现对每个首次出现的符号调用 p2_count_eq 全量重扫，外加 O(n^2) 去重，
 * 复杂度 O(n*m)（m 为不同符号数），5k->50k 耗时超线性上涨。
 * 这里：
 *   1. 一遍求 min/max；值域跨度 span <= n 时用直接计数表 + 首次出现顺序表，
 *      否则用三路 LSD 基数排序副本后按游程计数（任意 int32 值域都成立）；
 *   2. 按旧实现相同的公式与“首次出现顺序”累加，单项 g(c,n) 按计数记忆化，
 *      除法/取对数只在不同计数取值上发生（至多 O(sqrt n) 种）；
 *   3. 全部相同直接返回 +0.0，保证精确为零。
 * 直接路径暂存 <= 8n 字节（u32 计数表 + 顺序表各至多 4n），基数路径 <= 8n
 * 字节（两块 int 副本），均不超过输入字节数 4n 的三倍。
 * 计数用 uint32：本统计路径批量上限为千万级（验收四点最大 1e7），远小于 2^32。
 */

static size_t p2e_live_bytes = 0;
static size_t p2e_peak_bytes = 0;

void p2_entropy_mem_reset(void) { p2e_live_bytes = 0; p2e_peak_bytes = 0; }
size_t p2_entropy_mem_peak(void) { return p2e_peak_bytes; }
size_t p2_entropy_mem_live(void) { return p2e_live_bytes; }

static void *p2e_malloc(size_t n) {
    void *p = malloc(n);
    if (p) { p2e_live_bytes += n; if (p2e_live_bytes > p2e_peak_bytes) p2e_peak_bytes = p2e_live_bytes; }
    return p;
}
static void *p2e_calloc(size_t nm, size_t sz) {
    void *p = calloc(nm, sz);
    if (p) { size_t b = nm * sz; p2e_live_bytes += b; if (p2e_live_bytes > p2e_peak_bytes) p2e_peak_bytes = p2e_live_bytes; }
    return p;
}
static void p2e_free(void *p, size_t n) {
    if (p) { free(p); p2e_live_bytes -= n; }
}

#define P2E_EMPTY INT_MIN

/* 计数 c -> 旧公式中的单项 g = p*(log(p)/log(2))（值 <= 0）。
 * 同一 (c,n) 的位模式确定；记忆化既省掉重复 log，也让按首次出现顺序的
 * 逐次相减与旧 p2_entropy 逐位一致。 */
typedef struct { int *key; double *val; size_t cap, used; } P2TermCache;

static void p2e_tc_init(P2TermCache *t) {
    t->cap = 16;
    t->used = 0;
    t->key = (int *)p2e_malloc(t->cap * sizeof(int));
    t->val = (double *)p2e_malloc(t->cap * sizeof(double));
    for (size_t i = 0; i < t->cap; i++) t->key[i] = P2E_EMPTY;
}
static void p2e_tc_grow(P2TermCache *t) {
    size_t nc = t->cap * 2;
    int *nk = (int *)p2e_malloc(nc * sizeof(int));
    double *nv = (double *)p2e_malloc(nc * sizeof(double));
    for (size_t i = 0; i < nc; i++) nk[i] = P2E_EMPTY;
    for (size_t i = 0; i < t->cap; i++) {
        if (t->key[i] == P2E_EMPTY) continue;
        size_t h = (size_t)((unsigned)t->key[i] * 2654435761u) & (nc - 1);
        while (nk[h] != P2E_EMPTY) h = (h + 1) & (nc - 1);
        nk[h] = t->key[i];
        nv[h] = t->val[i];
    }
    p2e_free(t->key, t->cap * sizeof(int));
    p2e_free(t->val, t->cap * sizeof(double));
    t->key = nk; t->val = nv; t->cap = nc;
}
static double p2e_tc_get(P2TermCache *t, int c, size_t n) {
    if (t->used * 10 >= t->cap * 7) p2e_tc_grow(t);
    size_t mask = t->cap - 1;
    size_t h = (size_t)((unsigned)c * 2654435761u) & mask;
    while (t->key[h] != P2E_EMPTY && t->key[h] != c) h = (h + 1) & mask;
    if (t->key[h] == c) return t->val[h];
    double p = (double)c / (double)n;
    double g = p * (log(p) / log(2.0));
    t->key[h] = c;
    t->val[h] = g;
    t->used++;
    return g;
}
static void p2e_tc_free(P2TermCache *t) {
    p2e_free(t->key, t->cap * sizeof(int));
    p2e_free(t->val, t->cap * sizeof(double));
}

/* 累加一项；相邻相同计数走 last_c 快路径（全不同时 c 恒为 1、模 1000
 * 等均匀批次计数相同），省去缓存查表，求和顺序与位模式不变。 */
static inline double p2e_add(double h, int c, size_t n, P2TermCache *tc,
                             int *last_c, double *last_g) {
    double g;
    if (c == *last_c) {
        g = *last_g;
    } else {
        g = p2e_tc_get(tc, c, n);
        *last_c = c;
        *last_g = g;
    }
    return h - g;
}

/* 直接计数表路径：cnt 按下标 key-min 索引，order 按首次出现存 key。
 * 不同符号数 m <= span，故 order 只开 span 个 int；两块表各 4*span 字节。 */
static double p2e_entropy_direct(const int *a, size_t n, int mn, int mx,
                                size_t *distinct) {
    size_t span = (size_t)((int64_t)mx - (int64_t)mn + 1);
    uint32_t *cnt = (uint32_t *)p2e_calloc(span, sizeof(uint32_t));
    int *order = (int *)p2e_malloc(span * sizeof(int));
    if (!cnt || !order) {
        p2e_free(cnt, span * sizeof(uint32_t));
        p2e_free(order, span * sizeof(int));
        return 0.0;
    }
    size_t m = 0;
    for (size_t i = 0; i < n; i++) {
        size_t idx = (size_t)((int64_t)a[i] - (int64_t)mn);
        if (cnt[idx] == 0) order[m++] = a[i];
        cnt[idx]++;
    }
    P2TermCache tc;
    p2e_tc_init(&tc);
    double h = 0.0;
    int last_c = -1;
    double last_g = 0.0;
    for (size_t k = 0; k < m; k++) {
        int c = (int)cnt[(size_t)((int64_t)order[k] - (int64_t)mn)];
        h = p2e_add(h, c, n, &tc, &last_c, &last_g);
    }
    p2e_tc_free(&tc);
    p2e_free(cnt, span * sizeof(uint32_t));
    p2e_free(order, span * sizeof(int));
    if (distinct) *distinct = m;
    return h;
}

/* 三路 LSD 基数排序（位段 11/11/10），XOR 0x80000000 把有符号序映成无符号序。
 * 4 字节整数 3 趟即可排完，比 8 位四趟少一趟扫描。结果回写到 src。 */
static void p2e_radix_i32(int *src, int *tmp, size_t n) {
    uint32_t *a = (uint32_t *)src;
    uint32_t *b = (uint32_t *)tmp;
    for (size_t i = 0; i < n; i++) a[i] ^= 0x80000000u;
    static const unsigned SH[3] = {0, 11, 22};
    static const unsigned MB[3] = {2047u, 2047u, 1023u};
    for (int p = 0; p < 3; p++) {
        uint32_t bc[2048];
        uint32_t pos[2048];
        memset(bc, 0, sizeof(bc));
        unsigned sh = SH[p], mb = MB[p], nb = mb + 1;
        for (size_t i = 0; i < n; i++) bc[(a[i] >> sh) & mb]++;
        uint32_t acc = 0;
        for (unsigned k = 0; k < nb; k++) { pos[k] = acc; acc += bc[k]; }
        for (size_t i = 0; i < n; i++) {
            unsigned d = (unsigned)((a[i] >> sh) & mb);
            b[pos[d]++] = a[i];
        }
        uint32_t *t = a; a = b; b = t;
    }
    if (a != (uint32_t *)src) memcpy(src, a, n * sizeof(int));
}

/* 稀疏值域兜底：排序副本后按游程计数；累加按 key 升序，与首次出现顺序
 * 的差别只在 double 求和末位，等计数输入（含全不同）各项位模式相同。 */
static double p2e_entropy_radix(const int *a, size_t n, size_t *distinct) {
    int *x = (int *)p2e_malloc(n * sizeof(int));
    int *y = (int *)p2e_malloc(n * sizeof(int));
    if (!x || !y) {
        p2e_free(x, n * sizeof(int));
        p2e_free(y, n * sizeof(int));
        return 0.0;
    }
    memcpy(x, a, n * sizeof(int));
    p2e_radix_i32(x, y, n);

    P2TermCache tc;
    p2e_tc_init(&tc);
    double h = 0.0;
    int last_c = -1;
    double last_g = 0.0;
    size_t m = 0, i = 0;
    while (i < n) {
        size_t j = i + 1;
        int v = x[i];
        while (j < n && x[j] == v) j++;
        int c = (int)(j - i);
        h = p2e_add(h, c, n, &tc, &last_c, &last_g);
        m++;
        i = j;
    }
    p2e_tc_free(&tc);
    p2e_free(x, n * sizeof(int));
    p2e_free(y, n * sizeof(int));
    if (distinct) *distinct = m;
    return h;
}

double p2_entropy_ex(const int *a, size_t n, size_t *distinct) {
    if (distinct) *distinct = 0;
    if (n == 0) return 0.0;
    int mn = a[0], mx = a[0];
    for (size_t i = 1; i < n; i++) {
        if (a[i] < mn) mn = a[i];
        if (a[i] > mx) mx = a[i];
    }
    int64_t span = (int64_t)mx - (int64_t)mn + 1;
    if (span == 1) {           /* 全部相同：p=1，严格零 */
        if (distinct) *distinct = 1;
        return 0.0;
    }
    if (span <= (int64_t)n) return p2e_entropy_direct(a, n, mn, mx, distinct);
    return p2e_entropy_radix(a, n, distinct);
}

double p2_entropy(const int *a, size_t n) {
    return p2_entropy_ex(a, n, NULL);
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
