CC ?= gcc
# 性能实验室：-O3 让归约循环自动向量化，-march=native 启用本机 SIMD；
# 可用 `make OPT=-O2` 覆盖。
OPT ?= -O3 -march=native
BASE ?= -D_POSIX_C_SOURCE=200809L -std=c11 -Wall -Wextra -Iinclude -g $(OPT) -fPIC
MODE ?= plain
ifeq ($(MODE),asan)
SAN := -fsanitize=address,undefined -fno-omit-frame-pointer
else
SAN :=
endif
CFLAGS := $(BASE) $(SAN)
LDFLAGS := $(SAN)

all: build/$(MODE)/libperf2.so build/$(MODE)/test_perf2 build/$(MODE)/test_linear_fit

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf2.o: src/perf2.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf2.so: build/$(MODE)/perf2.o
	$(CC) -shared $< $(LDFLAGS) -lm -o $@

build/$(MODE)/test_perf2: tests/test_perf2.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o $(LDFLAGS) -lm -o $@

build/$(MODE)/test_linear_fit: tests/test_linear_fit.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o $(LDFLAGS) -lm -o $@

# 堆行为核查用 --wrap 拦截 malloc/calloc/realloc；ASan 自带分配拦截，仅 plain 构建。
ifeq ($(MODE),plain)
all: build/$(MODE)/bench_linear_fit

build/$(MODE)/bench_linear_fit: bench/bench_linear_fit.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o $(LDFLAGS) \
		-Wl,--wrap=malloc,--wrap=calloc,--wrap=realloc,--wrap=free -lm -o $@
endif

test: all
	./build/$(MODE)/test_perf2
	./build/$(MODE)/test_linear_fit
	python3 tests/test_linear_fit.py

test-py: all
	python3 tests/test_linear_fit.py

bench: all
	python3 bench/bench.py

bench-fit: build/$(MODE)/bench_linear_fit
	./build/$(MODE)/bench_linear_fit

verify: test bench-fit

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test test-py bench bench-fit verify clean
