/* 链接期 malloc 计数：配合 -Wl,--wrap=malloc 等使用，仅用于测试。 */
#include <stdlib.h>
#include <stdio.h>

unsigned long p3_malloc_calls;
unsigned long p3_calloc_calls;
unsigned long p3_realloc_calls;

void *__real_malloc(size_t);
void *__real_calloc(size_t, size_t);
void *__real_realloc(void *, size_t);

void *__wrap_malloc(size_t size) {
    p3_malloc_calls++;
    return __real_malloc(size);
}

void *__wrap_calloc(size_t nmemb, size_t size) {
    p3_calloc_calls++;
    return __real_calloc(nmemb, size);
}

void *__wrap_realloc(void *ptr, size_t size) {
    p3_realloc_calls++;
    return __real_realloc(ptr, size);
}
