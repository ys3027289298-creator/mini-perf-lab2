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

/* ================= 中位数：只取中间一/两个秩的快速选择 =================
 *
 * 旧实现把整份数组拷贝后 qsort 全排，而中位数只用到排序后正中的一个
 * （奇数 n）或两个（偶数 n）位置，O(n log n) 的排序绝大多数劳动是
 * 浪费的。这里在一块 n 个 double 的工作副本上做迭代式三路 quickselect，
 * 一次分区同时路由中位数约定需要的秩：
 *   奇数 n=2m+1：目标秩 m 一个；
 *   偶数 n=2m  ：目标秩 m-1 与 m 两个，合成表达式与旧实现完全相同
 *               （(c[m-1] + c[m]) / 2.0），选出的就是全排序同一位置上
 *               的同一个 double 位模式，因此结果逐位一致。
 * Dutch-flag 三路分区把等于枢轴的元素收进连续块，重复值密集（整数
 * 网格）与输入全部相同时只扫一段即收敛，不会退化成 O(n^2)；枢轴取
 * 段内三个随机位置的中位（确定性 xorshift），对有序、逆序、构造性
 * 坏布局都保持均衡；分区次数超过深度守卫时回退全排，极端输入下
 * 正确性仍然优先。
 * 额外堆占用只有 p2_median 的一块工作副本（1 倍输入）；原地入口
 * p2_median_inplace 零堆分配。 */

static inline double p2_med3d(double x, double y, double z) {
    return (x < y) ? (y < z ? y : (x < z ? z : x))
                   : (y > z ? y : (x > z ? z : x));
}

/* xorshift64：枢轴采样用的确定性伪随机源（每次调用一个局部状态，
 * 同规模重复运行的枢轴序列稳定，便于基准复现）。 */
static inline uint64_t p2_xorshift64(uint64_t *s) {
    uint64_t x = *s;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *s = x;
    return x;
}

/* 段内随机三取中枢轴。不能固定取段首/段尾/中点：三路分区的交换会把
 * 一侧的元素旋转到段端点，下一轮固定 med3 可能因此取到接近段极值的
 * 枢轴，在有序输入上退化成近平方（实测 sorted 10M 从十几 ms 涨到
 * 数百 ms）。随机三个位置的中位始终贴近当前段的真实中位，期望线性，
 * 且全相同输入下枢轴仍是该值，三路分区一遍收敛。 */
static inline double p2_pivot3(const double *a, size_t lo, size_t hi,
                              uint64_t *rs) {
    size_t len = hi - lo;
    size_t i0 = lo + (size_t)(p2_xorshift64(rs) % (uint64_t)len);
    size_t i1 = lo + (size_t)(p2_xorshift64(rs) % (uint64_t)len);
    size_t i2 = lo + (size_t)(p2_xorshift64(rs) % (uint64_t)len);
    return p2_med3d(a[i0], a[i1], a[i2]);
}

/* 三路分区：返回等值块起点 e0，*e1 为等值块终点。
 * 分区后 [lo,e0) < pivot，[e0,e1) == pivot，[e1,hi) > pivot。 */
static inline size_t p2_part3(double *a, size_t lo, size_t hi,
                              double pivot, size_t *e1) {
    size_t i = lo, lt = lo, gt = hi;
    while (i < gt) {
        double v = a[i];
        if (v < pivot) {
            if (lt != i) { double t = a[lt]; a[lt] = v; a[i] = t; }
            ++lt;
            ++i;
        } else if (v > pivot) {
            --gt;
            double t = a[gt];
            a[gt] = v;
            a[i] = t;   /* 换上来的元素还要在本轮重新比较 */
        } else {
            ++i;
        }
    }
    *e1 = gt;
    return lt;
}

/* 双秩三路选择核心：在可变缓冲 a[0..n) 上定位秩 r0、r1（r0<=r1，
 * 相邻或相同）的次序值，按中位数约定合成返回。a 会被分区重排，
 * 不做堆分配。r0/r1 可以是任意合法秩（桶内局部秩也用它）。 */
static double p2_select_ranks(double *a, size_t n, size_t r0, size_t r1) {
    size_t lo = 0, hi = n;
    int got0 = 0;
    int got1 = (r1 == r0);         /* 两个秩重合时只选一次 */
    unsigned parts = 0;
    /* 健康的三路选择单路径分区数约为 O(log n)；给到约 2*bitlen+32，
     * 超过就说明遇到了刻意构造的坏枢轴，回退全排保底。 */
    unsigned bitlen = 0;
    for (size_t x = n > 1 ? n - 1 : 1; x; x >>= 1) ++bitlen;
    const unsigned guard = 2u * bitlen + 32u;
    uint64_t rs = 0x9e3779b97f4a7c15ULL ^ ((uint64_t)n * 0xbf58476d1ce4e5b9ULL + 1ULL);

    for (;;) {
        if (got0 && got1) break;
        if (hi - lo <= 1) { got0 = 1; got1 = 1; break; }

        if (++parts > guard) {
            qsort(a, n, sizeof(double), cmp_d);
            return (r0 == r1) ? a[r0] : (a[r0] + a[r1]) / 2.0;
        }

        double pivot = p2_pivot3(a, lo, hi, &rs);
        size_t e1;
        size_t e0 = p2_part3(a, lo, hi, pivot, &e1);

        /* 两个目标秩相邻（或重合），分区后至多一个还需要继续收窄，
         * 另一个必落在左段/等值块/右段之一被解决。 */
        if (!got0) {
            if (r0 < e0)      hi = e0;       /* 目标在左段 */
            else if (r0 < e1) got0 = 1;     /* 落在等值块，a[r0] 即该次序值 */
            else              lo = e1;      /* 目标在右段 */
        }
        if (!got1) {
            if (r1 < e0)      hi = e0;
            else if (r1 < e1) got1 = 1;
            else              lo = e1;
        }
    }

    if (r0 == r1) return a[r0];
    return (a[r0] + a[r1]) / 2.0;
}

/* 原地中位数入口：a 可被重排，零堆分配。 */
double p2_median_inplace(double *a, size_t n) {
    if (n == 0) return 0.0;
    return p2_select_ranks(a, n, (n - 1) / 2, n / 2);
}

/* double 的保序 64 位键：有限 double 按此键升序与数值升序一致
 * （负数按位取反，正数置符号位）。 */
static inline uint64_t p2_d2key(double x) {
    uint64_t b;
    memcpy(&b, &x, sizeof(b));
    return (b & 0x8000000000000000ULL) ? ~b : (b | 0x8000000000000000ULL);
}

/* 小数据直接走三路选择：直方图 65536 桶的固定开销在 n 很小时不划算。 */
#define P2_HYBRID_MIN_N 20000

/* 非破坏中位数快速入口（p2_median 的实现）：
 * 大规模时先对最高 16 位保序键做一遍直方图，定位中位数秩所在的顶桶
 * （随机 double 在 10M 下顶桶只有约十几万元素），再把该桶元素收集到
 * 一块 m 个 double 的缓冲里做双秩三路选择。两遍顺序扫描都是可预测的
 * 流式访问，避开了纯 quickselect 在随机数据上的分支误预测瓶颈。
 * 成对秩落在相邻顶桶、或顶桶大到超过 n/4（重度聚集/全相同）时，
 * 回退到整块工作副本上的三路选择。任何分配失败都退回全排参考实现。
 * 堆上峰值只有一块不超过 n*sizeof(double) 的缓冲（1 倍输入）。 */
static double p2_median_fast(const double *a, size_t n) {
    if (n == 0) return 0.0;

    if (n <= P2_HYBRID_MIN_N) {
        double *c = (double *)malloc(n * sizeof(double));
        if (!c) return p2_median_ref(a, n);
        memcpy(c, a, n * sizeof(double));
        double r = p2_median_inplace(c, n);
        free(c);
        return r;
    }

    const size_t r0 = (n - 1) / 2;
    const size_t r1 = n / 2;

    uint32_t hist[65536];
    memset(hist, 0, sizeof(hist));
    for (size_t i = 0; i < n; i++)
        hist[(unsigned)(p2_d2key(a[i]) >> 48)]++;

    /* 一遍前缀累加，同时找到 r0/r1 所在顶桶与 r0 之前的元素数。 */
    uint64_t cum = 0, before0 = 0;
    unsigned b0 = 0, b1 = 0;
    int found0 = 0, found1 = 0;
    for (unsigned b = 0; b < 65536; b++) {
        uint64_t cnt = hist[b];
        if (!found0 && r0 < cum + cnt) { b0 = b; before0 = cum; found0 = 1; }
        if (!found1 && r1 < cum + cnt) { b1 = b; found1 = 1; }
        cum += cnt;
    }
    if (!found0 || !found1) return p2_median_ref(a, n); /* 理论不可达 */

    if (b0 != b1 || hist[b0] > (uint32_t)(n / 4)) {
        double *c = (double *)malloc(n * sizeof(double));
        if (!c) return p2_median_ref(a, n);
        memcpy(c, a, n * sizeof(double));
        double r = p2_median_inplace(c, n);
        free(c);
        return r;
    }

    const size_t m = hist[b0];
    double *buf = (double *)malloc(m * sizeof(double));
    if (!buf) return p2_median_ref(a, n);
    size_t j = 0;
    for (size_t i = 0; i < n; i++) {
        if ((unsigned)(p2_d2key(a[i]) >> 48) == b0) buf[j++] = a[i];
    }
    double r = p2_select_ranks(buf, m, r0 - (size_t)before0, r1 - (size_t)before0);
    free(buf);
    return r;
}

/* 中位数：const 非破坏契约，内部按规模走“直方图顶桶 + 桶内选择”
 * 或小数据三路选择；堆上峰值额外占用不超过 1 倍输入。 */
double p2_median(const double *a, size_t n) {
    return p2_median_fast(a, n);
}

/* 参考实现：整份拷贝 + 全量 qsort + 同一中位数表达式，差分测试对照用。 */
double p2_median_ref(const double *a, size_t n) {
    if (n == 0) return 0.0;
    double *c = (double *)malloc(n * sizeof(double));
    if (!c) return 0.0;
    memcpy(c, a, n * sizeof(double));
    qsort(c, n, sizeof(double), cmp_d);
    double r = (n & 1) ? c[n / 2] : (c[n / 2 - 1] + c[n / 2]) / 2.0;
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
