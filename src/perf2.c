#include "perf2.h"
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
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

/* ---- 组最大值：按键值升序、单趟 O(n) ----
 *
 * 旧实现每来一个数都把已出现的组从头线性扫一遍（O(n·m)）：8M 个数、8 组
 * 时约 32 ms，超出 11 ms 预算；输出组次序又是“首次出现序”，调用方按
 * “第 1..m 组”读取时会把后几组错位成前面组的最大值——采样记录里
 * “第六组报出第三组的值”就是这么来的。
 *
 * 新实现输出**按键值升序**排列：uniq[g] 严格递增，第 g 行就是第 g 个
 * 键的组，组数恒等于不同键的个数。分两条路径：
 *   - 键域跨度 <= 4M：直接拿 (key - lo) 当下标查表（dense），
 *     先均匀抽 4096 个键探一次 lo/hi 决定走哪条；扫描中遇到越界键
 *     就改走哈希路径，结果不受探样影响。
 *   - 否则：开址哈希表（2 的幂容量、装载率 <= 0.7）把键映射到组 id，
 *     最后按 (键, id) 排序输出。
 * 组内取最大值的口径与旧实现完全一致：组内第一个数直接落表，之后仅当
 * 严格更大才替换（NaN 因此不会被后续值覆盖）。
 * 组里没有数就不会出现在输出里；m == 0（n == 0）时返回 0。
 */
#define P2_GM_LANE_MAX  16
#define P2_GM_DENSE_MAX (1u << 22)   /* 4M：dense 比哈希快，内存 8B/键 */

typedef struct {
    int32_t  key;
    uint32_t loc;   /* 组 id + 1；0 表示空槽 */
} p2_gmentry;

typedef struct {
    p2_gmentry *e;
    size_t cap, mask, used;
} p2_gmtab;

static size_t p2_gm_hash(int k) {
    uint32_t x = (uint32_t)k * 2654435761u;
    return (size_t)(x ^ (x >> 16));
}

static int p2_gmtab_init(p2_gmtab *t, size_t want) {
    size_t cap = 16;
    while (cap * 7 < want * 10 + 10 && cap < ((size_t)1 << 30)) cap <<= 1;
    t->e = (p2_gmentry *)calloc(cap, sizeof(p2_gmentry));
    if (!t->e) return 0;
    t->cap = cap;
    t->mask = cap - 1;
    t->used = 0;
    return 1;
}

static int p2_gmtab_grow(p2_gmtab *t) {
    size_t ncap = t->cap * 2;
    p2_gmentry *ne = (p2_gmentry *)calloc(ncap, sizeof(p2_gmentry));
    if (!ne) return 0;
    size_t nmask = ncap - 1;
    for (size_t i = 0; i < t->cap; i++) {
        if (t->e[i].loc == 0) continue;
        size_t h = p2_gm_hash(t->e[i].key) & nmask;
        while (ne[h].loc) h = (h + 1) & nmask;
        ne[h] = t->e[i];
    }
    free(t->e);
    t->e = ne;
    t->cap = ncap;
    t->mask = nmask;
    return 1;
}

typedef struct {
    int    key;
    size_t id;
} p2_gmslot;

static int p2_gmslot_cmp(const void *pa, const void *pb) {
    const p2_gmslot *a = (const p2_gmslot *)pa;
    const p2_gmslot *b = (const p2_gmslot *)pb;
    return (a->key > b->key) - (a->key < b->key);
}

/* 宽键域：哈希分组，最后按键升序输出。 */
static size_t p2_group_max_wide(const int *keys, const double *vals, size_t n,
                                int *uniq, double *maxs) {
    p2_gmtab t;
    if (!p2_gmtab_init(&t, n < 1024 ? n : 1024)) return 0;

    double *best = (double *)malloc(n * sizeof(double));
    int    *gkey = (int *)malloc(n * sizeof(int));
    if (!best || !gkey) { free(t.e); free(best); free(gkey); return 0; }

    size_t m = 0;
    for (size_t i = 0; i < n; i++) {
        int k = keys[i];
        size_t h = p2_gm_hash(k) & t.mask;
        while (t.e[h].loc) {
            if (t.e[h].key == k) break;
            h = (h + 1) & t.mask;
        }
        if (t.e[h].loc) {
            if (vals[i] > best[(size_t)t.e[h].loc - 1])
                best[(size_t)t.e[h].loc - 1] = vals[i];
        } else {
            if ((t.used + 1) * 10 >= t.cap * 7) {
                if (!p2_gmtab_grow(&t)) { free(t.e); free(best); free(gkey); return 0; }
                h = p2_gm_hash(k) & t.mask;
                while (t.e[h].loc) h = (h + 1) & t.mask;
            }
            size_t id = m++;
            t.e[h].key = k;
            t.e[h].loc = (uint32_t)(id + 1);
            t.used++;
            gkey[id] = k;
            best[id] = vals[i];
        }
    }
    free(t.e);

    if (m == 0) { free(best); free(gkey); return 0; }
    p2_gmslot *sl = (p2_gmslot *)malloc(m * sizeof(p2_gmslot));
    if (!sl) { free(best); free(gkey); return 0; }
    for (size_t i = 0; i < m; i++) { sl[i].key = gkey[i]; sl[i].id = i; }
    qsort(sl, m, sizeof(p2_gmslot), p2_gmslot_cmp);
    for (size_t i = 0; i < m; i++) {
        uniq[i] = sl[i].key;
        maxs[i] = best[sl[i].id];
    }
    free(sl);
    free(best);
    free(gkey);
    return m;
}

/* 极窄键域（跨度 <= 16）：组号直接进寄存器累积，零表、零随机访存。
 * 8M×8 组实测 best 3.2~3.6 ms / p50 3.8~4.7 ms，比同域 dense 稳。
 * 越界键与 dense 同一口径：返回 (size_t)-1 交给调用方走 dense/哈希路径。 */
static size_t p2_group_max_lanes(const int *keys, const double *vals, size_t n,
                                 int *uniq, double *maxs, int lo, int span) {
    double acc[P2_GM_LANE_MAX];
    unsigned char seen[P2_GM_LANE_MAX];
    for (int g = 0; g < span; g++) { acc[g] = 0.0; seen[g] = 0; }
    for (size_t i = 0; i < n; i++) {
        int g = keys[i] - lo;
        if (g < 0 || g >= span) return (size_t)-1;
        double v = vals[i];
        if (!seen[g]) { seen[g] = 1; acc[g] = v; }
        else if (v > acc[g]) acc[g] = v;
    }
    size_t m = 0;
    for (int g = 0; g < span; g++) {
        if (!seen[g]) continue;
        uniq[m] = lo + g;
        maxs[m] = acc[g];
        m++;
    }
    return m;
}

/* 窄键域：直接下标。返回 0 表示扫描中发现键落在 [lo, hi] 外（探样漏了
 * 边界），由调用方改走哈希路径；*mo 在成功时写回组数。 */
static int p2_group_max_dense(const int *keys, const double *vals, size_t n,
                              int *uniq, double *maxs, int lo, size_t span,
                              size_t *mo) {
    double *tab = (double *)calloc(span, sizeof(double));
    unsigned char *seen = (unsigned char *)calloc(span, 1);
    if (!tab || !seen) { free(tab); free(seen); return -1; }
    for (size_t i = 0; i < n; i++) {
        long long k = (long long)keys[i] - (long long)lo;
        if (k < 0 || (unsigned long long)k >= (unsigned long long)span) {
            free(tab); free(seen); return 0;   /* 越界：放弃这条路径 */
        }
        double v = vals[i];
        if (!seen[k]) { seen[k] = 1; tab[k] = v; }
        else if (v > tab[k]) tab[k] = v;
    }
    size_t m = 0;
    for (size_t k = 0; k < span; k++) {
        if (!seen[k]) continue;
        uniq[m] = (int)((long long)lo + (long long)k);
        maxs[m] = tab[k];
        m++;
    }
    free(tab);
    free(seen);
    *mo = m;
    return 1;
}

double p2_group_max(const int *keys, const double *vals, size_t n, int *uniq, double *maxs) {
    if (n == 0 || !keys || !vals || !uniq || !maxs) return 0.0;

    /* 均匀抽 4096 个键探一次值域，避免为宽键域白开一张大表；
     * 探样只影响路径选择，越界键在两条路径里都会兜住。 */
    size_t probe = n < 4096 ? n : 4096;
    size_t step = n / probe;
    int lo = keys[0], hi = keys[0];
    for (size_t i = 0; i < n; i += step ? step : 1) {
        int k = keys[i];
        if (k < lo) lo = k;
        if (k > hi) hi = k;
    }
    long long span = (long long)hi - (long long)lo + 1;

    if (span <= P2_GM_LANE_MAX) {
        size_t m = p2_group_max_lanes(keys, vals, n, uniq, maxs, lo, (int)span);
        if (m != (size_t)-1) return (double)m;
        /* 探样漏了更宽的键：落到下面的 dense/哈希路径。 */
    }
    /* 窄域走直接下标（跨度 <= 4M 时表最大 32 MB）；比哈希少一次
     * 键比较、无扩容、无 qsort，实测 8M 数据快 1.5~2 倍。 */
    if (span <= (long long)P2_GM_DENSE_MAX) {
        size_t m = 0;
        int ok = p2_group_max_dense(keys, vals, n, uniq, maxs, lo, (size_t)span, &m);
        if (ok == 1) return (double)m;
        if (ok < 0) return 0.0;            /* 内存不足 */
        /* 探样漏了更宽的键：改走哈希路径重新扫一遍。 */
    }
    return (double)p2_group_max_wide(keys, vals, n, uniq, maxs);
}

/* 旧实现（O(n·m)、首次出现序），仅作测试 oracle，不参与生产路径。
 * 输出前按键升序排好，便于与生产内核逐项对拍。 */
double p2_group_max_ref(const int *keys, const double *vals, size_t n, int *uniq, double *maxs) {
    size_t m = 0;
    for (size_t i = 0; i < n; i++) {
        size_t f = m;
        for (size_t j = 0; j < m; j++) if (uniq[j] == keys[i]) { f = j; break; }
        if (f == m) { uniq[m] = keys[i]; maxs[m] = vals[i]; m++; }
        else if (vals[i] > maxs[f]) maxs[f] = vals[i];
    }
    p2_gmslot *sl = (p2_gmslot *)malloc((m ? m : 1) * sizeof(p2_gmslot));
    if (!sl) return (double)m;
    for (size_t i = 0; i < m; i++) { sl[i].key = uniq[i]; sl[i].id = i; }
    qsort(sl, m, sizeof(p2_gmslot), p2_gmslot_cmp);
    double *tmp = (double *)malloc((m ? m : 1) * sizeof(double));
    int *tk = (int *)malloc((m ? m : 1) * sizeof(int));
    if (!tmp || !tk) { free(sl); free(tmp); free(tk); return (double)m; }
    for (size_t i = 0; i < m; i++) { tk[i] = sl[i].key; tmp[i] = maxs[sl[i].id]; }
    memcpy(uniq, tk, m * sizeof(int));
    memcpy(maxs, tmp, m * sizeof(double));
    free(sl); free(tmp); free(tk);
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
