/*
 * 按边界落桶的快速实现。
 *
 * 语义与 src/perf2.c 里的 p2_bucketize（逐点线性全扫）逐桶一致：
 *     bucket(x) = 扫描全部边界，满足 x >= edges[j] 的条数，取值 [0, ne]，
 * NaN 与小于首边界的值落 0 号桶，大于等于末边界的值落 ne 号桶。
 *
 * 三条路径，按输入自动选择：
 *   LINEAR  —— 边界未排序/退化时的参考实现，O(n*ne)；
 *   UNIFORM —— 等距边界纯算术，O(n) 且每点 O(1)，零额外工作集；
 *   LUT     —— 一般非递减边界：等距索引表把每个点定位到一个槽，
 *              槽内只做极少量精确比较，构建 O(K+ne)、落桶期望 O(1)。
 *
 * 两种用法：
 *   无状态 p2_bucketize_fast：一次性调用，工作区可外部传入或内部分配；
 *   会话式 session：边界绑定一次、LUT 构建一次，之后每批只传输入/输出两个
 *   指针，apply 阶段零堆分配——对应整批两次封送的调用模型。
 */
#include "perf2.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>

/* ---------- 小工具 ---------- */

static int is_sorted_nondecreasing(const double *e, size_t ne) {
    for (size_t i = 1; i < ne; i++)
        if (e[i] < e[i - 1]) return 0;
    return 1;
}

/* 严格等距：已非递减、首间距为正、每条边都落在 e0 + i*step 上（相对容差）。 */
static int is_uniform(const double *e, size_t ne) {
    if (ne <= 1) return 1;
    double step = e[1] - e[0];
    if (!(step > 0.0)) return 0;
    double tol = 1e-12 * (fabs(e[ne - 1]) + fabs(e[0]) + 1.0);
    for (size_t i = 2; i < ne; i++) {
        double expect = e[0] + (double)i * step;
        if (fabs(e[i] - expect) > tol) return 0;
    }
    return 1;
}

/* 索引宽度：边界数能放进 uint16 就用 16 位，槽数密度翻倍。 */
static int lut_wide(size_t ne) { return ne > 65535; }

size_t p2_bucket_lut_slots(size_t n, size_t ne) {
    /*
     * 槽越多空槽率越高、槽内精确比较越少，因此在预算内尽量取大 K：
     *   1. LUT 工作集 <= 输入字节数的 10%，预留会话结构开销（按 256B 计）；
     *      16 位索引每槽 2 字节、32 位每槽 4 字节；
     *   2. 大输入 16 位封顶 8192 槽、32 位封顶 65536 槽（落在 L2 内），
     *      小输入分别封顶 8192 / 4096；
     * 同时希望槽均边数 <= 0.5（K >= 2ne+16）。预算够就取预算上限，预算不够
     * （大 ne）则退而取预算允许的最大值，正确性由槽内精确比较保证。
     */
    int wide = lut_wide(ne);
    size_t slot_bytes = wide ? 4 : 2;
    size_t size_cap = wide ? (n >= 1000000 ? 65536 : 4096)
                           : (n >= 1000000 ? 8192 : 8192);
    double heap_budget = 0.10 * (double)(n + ne) * 8.0 - 256.0;
    size_t heap_cap = heap_budget > 0
                          ? (size_t)(heap_budget / (double)slot_bytes) - 1
                          : 0;
    size_t cap = heap_cap < size_cap ? heap_cap : size_cap;
    size_t need = ne * 2 + 16;
    size_t k = (cap >= need) ? cap : need;    /* 预算充足取最大，否则保密度 */
    if (k > cap) k = cap;                      /* 但绝不突破堆预算 */
    if (k < 64) k = 64;
    return k;
}

/* ---------- 路径一：线性全扫（参考/兜底），与 p2_bucketize 逐字同语义 ---------- */

static void apply_linear(const double *a, size_t n,
                         const double *edges, size_t ne, int *out) {
    for (size_t i = 0; i < n; i++) {
        size_t b = 0;
        for (size_t j = 0; j < ne; j++)
            if (a[i] >= edges[j]) b = j + 1;
        out[i] = (int)b;
    }
}

/* ---------- 路径二：等距边界，纯算术 ---------- */

static void apply_uniform(const double *a, size_t n,
                          double e0, double inv_step, size_t ne, int *out) {
    for (size_t i = 0; i < n; i++) {
        double x = a[i];
        size_t b;
        if (!(x >= e0)) {
            b = 0;                       /* NaN 或低于首边界 */
        } else {
            b = (size_t)((x - e0) * inv_step) + 1;
            if (b > ne) b = ne;
        }
        out[i] = (int)b;
    }
}

/* ---------- 路径三：等距索引表 + 槽内精确比较 ---------- */

/*
 * lo 基数组布局：lo[k] = 第 k 槽的起始边号，lo[k+1] = 结束边号，
 * 末尾哨兵 lo[K] = ne。相比"前缀计数 + 回读 idx[k-1]"，每个点只做一次
 * 依赖加载即可拿到槽下界，上界是相邻的顺序读，热循环更短。
 *
 * 索引宽度自适应：边界数 ne <= 65535 时用 int16（每个槽 2 字节，同样的堆
 * 预算下槽数翻倍、空槽率更高、热循环更快）；否则退回 int32。
 */
typedef struct {
    double e0, inv_step, last;
    size_t K, ne;
    const double *edges;
    const void *lo;                       /* int16_t* 或 int32_t* */
    int wide;                             /* 0=int16, 1=int32 */
    int degenerate;                       /* 首末边界重合（含全等） */
} lut_view;

static inline size_t lut_get(const lut_view *L, size_t k) {
    return L->wide ? (size_t)((const int32_t *)L->lo)[k]
                   : (size_t)((const int16_t *)L->lo)[k];
}

/* lo[k+1] = 严格小于第 k 槽上界的边数；边指针 j 单调，故 O(K+ne)。 */
static void lut_build(lut_view *L, const double *edges, size_t ne,
                      void *lo, size_t K, int wide) {
    double e0 = edges[0], last = edges[ne - 1], span = last - e0;
    L->edges = edges; L->lo = lo; L->ne = ne; L->K = K; L->wide = wide;
    L->e0 = e0; L->last = last;
    if (!(span > 0.0)) { L->degenerate = 1; L->inv_step = 0.0; return; }
    L->degenerate = 0;
    L->inv_step = (double)K / span;
    size_t j = 0;
    if (wide) {
        int32_t *p = (int32_t *)lo;
        p[0] = 0;
        for (size_t k = 0; k < K; k++) {
            double upper = e0 + (double)(k + 1) / L->inv_step;
            while (j < ne && edges[j] < upper) j++;
            p[k + 1] = (int32_t)j;
        }
    } else {
        int16_t *p = (int16_t *)lo;
        p[0] = 0;
        for (size_t k = 0; k < K; k++) {
            double upper = e0 + (double)(k + 1) / L->inv_step;
            while (j < ne && edges[j] < upper) j++;
            p[k + 1] = (int16_t)j;
        }
    }
}

static inline size_t lut_one(const lut_view *L, double x) {
    if (L->degenerate) return (x >= L->e0) ? L->ne : 0;
    if (!(x >= L->e0)) return 0;
    if (x >= L->last) return L->ne;
    size_t k = (size_t)((x - L->e0) * L->inv_step);
    if (k >= L->K) k = L->K - 1;
    size_t lo = lut_get(L, k);
    size_t hi = lut_get(L, k + 1);
    if (lo == hi) return lo;             /* 空槽：桶号确定，零访边（大概率路径） */
    size_t b = lo;
    /* 非空槽内逐条精确比较，桶号与逐个判断完全一致 */
    while (b < hi && L->edges[b] <= x) b++;
    return b;
}

static void apply_lut(const double *a, size_t n, const lut_view *L, int *out) {
    for (size_t i = 0; i < n; i++) out[i] = (int)lut_one(L, a[i]);
}

/* ---------- 无状态入口 ---------- */

p2_bucket_plan p2_bucketize_fast(const double *a, size_t n,
                                 const double *edges, size_t ne,
                                 int *out, int32_t *scratch) {
    p2_bucket_plan plan = {P2_BUCKET_LINEAR, ne, 0, n};

    if (n == 0) { plan.fallback = 0; return plan; }
    if (ne == 0) {
        for (size_t i = 0; i < n; i++) out[i] = 0;
        plan.fallback = 0;
        return plan;
    }

    /* 未排序（含 NaN 边界）无法走有序路径，退回参考实现保证语义一致 */
    if (!is_sorted_nondecreasing(edges, ne)) {
        apply_linear(a, n, edges, ne, out);
        return plan;
    }

    if (ne > 1 && is_uniform(edges, ne)) {
        double inv_step = 1.0 / (edges[1] - edges[0]);
        apply_uniform(a, n, edges[0], inv_step, ne, out);
        plan.strategy = P2_BUCKET_UNIFORM;
        plan.fallback = 0;
        return plan;
    }

    size_t K = p2_bucket_lut_slots(n, ne);
    int wide = lut_wide(ne);
    size_t slot_bytes = wide ? sizeof(int32_t) : sizeof(int16_t);
    void *idx = scratch;
    int owned = 0;
    if (!idx) {
        idx = malloc((K + 1) * slot_bytes);
        if (!idx) {                                 /* 分配失败也不能出错结果 */
            apply_linear(a, n, edges, ne, out);
            return plan;
        }
        owned = 1;
    }
    lut_view L;
    lut_build(&L, edges, ne, idx, K, wide);
    apply_lut(a, n, &L, out);
    if (owned) free(idx);

    plan.strategy = P2_BUCKET_LUT;
    plan.lut_slots = K;
    plan.fallback = 0;
    return plan;
}

p2_bucket_plan p2_bucket_counts(const double *a, size_t n,
                                const double *edges, size_t ne,
                                int *out, size_t *counts, int32_t *scratch) {
    p2_bucket_plan plan = p2_bucketize_fast(a, n, edges, ne, out, scratch);
    for (size_t b = 0; b <= ne; b++) counts[b] = 0;
    for (size_t i = 0; i < n; i++) counts[out[i]]++;
    return plan;
}

size_t p2_bucket_layer_counts(const size_t *counts, size_t nbins,
                              size_t coarse_width, size_t *coarse) {
    if (coarse_width == 0) coarse_width = 1;
    size_t layers = (nbins + coarse_width - 1) / coarse_width;
    for (size_t L = 0; L < layers; L++) {
        size_t sum = 0;
        size_t begin = L * coarse_width;
        size_t end = begin + coarse_width;
        if (end > nbins) end = nbins;
        for (size_t b = begin; b < end; b++) sum += counts[b];
        coarse[L] = sum;
    }
    return layers;
}

/* ---------- 会话式 API ---------- */

struct p2_bucket_session {
    const double *edges;
    size_t ne;
    p2_bucket_strategy strategy;
    void *idx;                          /* LUT 工作区，create 时一次分配 */
    size_t K;
    int wide;                           /* 索引宽度 0=int16 1=int32 */
    lut_view view;                      /* LUT 路径的常驻视图 */
    double e0, inv_step;                /* uniform 路径参数 */
};

p2_bucket_session *p2_bucket_session_create(const double *edges, size_t ne,
                                            size_t typical_n) {
    p2_bucket_session *s = (p2_bucket_session *)calloc(1, sizeof(*s));
    if (!s) return NULL;
    s->edges = edges;
    s->ne = ne;
    s->strategy = P2_BUCKET_LINEAR;

    if (ne == 0) { s->strategy = P2_BUCKET_UNIFORM; return s; }

    if (!is_sorted_nondecreasing(edges, ne)) {
        s->strategy = P2_BUCKET_LINEAR;             /* apply 时走兜底 */
        return s;
    }

    if (ne > 1 && is_uniform(edges, ne)) {
        s->strategy = P2_BUCKET_UNIFORM;
        s->e0 = edges[0];
        s->inv_step = 1.0 / (edges[1] - edges[0]);
        return s;
    }

    size_t K = p2_bucket_lut_slots(typical_n ? typical_n : 5000, ne);
    int wide = lut_wide(ne);
    size_t slot_bytes = wide ? sizeof(int32_t) : sizeof(int16_t);
    void *idx = malloc((K + 1) * slot_bytes);
    if (!idx) { free(s); return NULL; }
    s->idx = idx;
    s->K = K;
    s->wide = wide;
    lut_build(&s->view, edges, ne, idx, K, wide);
    s->strategy = P2_BUCKET_LUT;
    return s;
}

void p2_bucket_session_destroy(p2_bucket_session *s) {
    if (!s) return;
    free(s->idx);
    free(s);
}

p2_bucket_plan p2_bucket_session_apply(p2_bucket_session *s,
                                       const double *a, size_t n, int *out) {
    p2_bucket_plan plan = {s->strategy, s->ne, s->K, 0};

    if (n == 0) { plan.fallback = 0; return plan; }
    if (s->ne == 0) {
        for (size_t i = 0; i < n; i++) out[i] = 0;
        plan.fallback = 0;
        return plan;
    }

    switch (s->strategy) {
    case P2_BUCKET_UNIFORM:
        apply_uniform(a, n, s->e0, s->inv_step, s->ne, out);
        break;
    case P2_BUCKET_LUT:
        apply_lut(a, n, &s->view, out);
        break;
    default:
        apply_linear(a, n, s->edges, s->ne, out);
        plan.fallback = n;
        break;
    }
    return plan;
}

p2_bucket_plan p2_bucket_session_apply_counts(p2_bucket_session *s,
                                              const double *a, size_t n,
                                              int *out, size_t *counts) {
    p2_bucket_plan plan = p2_bucket_session_apply(s, a, n, out);
    for (size_t b = 0; b <= s->ne; b++) counts[b] = 0;
    for (size_t i = 0; i < n; i++) counts[out[i]]++;
    return plan;
}

size_t p2_bucket_session_bytes(const p2_bucket_session *s) {
    if (!s) return 0;
    size_t slot_bytes = s->wide ? sizeof(int32_t) : sizeof(int16_t);
    return sizeof(*s) + (s->K + 1) * slot_bytes;
}
