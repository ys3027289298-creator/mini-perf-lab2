#ifndef PERF2_H
#define PERF2_H
#include <stddef.h>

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

#endif
