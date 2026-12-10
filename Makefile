CC ?= gcc
# 性能实验室：-O3 让 GCC 对归约循环自动向量化，-march=native 启用本机 SIMD
# （本机 Zen 5，AVX-512 vpmaxsd 单指令处理 16 个 int）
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

all: build/$(MODE)/libperf2.so build/$(MODE)/test_perf2

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf2.o: src/perf2.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf2.so: build/$(MODE)/perf2.o
	$(CC) -shared $< $(LDFLAGS) -lm -o $@

build/$(MODE)/test_perf2: tests/test_perf2.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o $(LDFLAGS) -lm -o $@

build/$(MODE)/bench_max: bench/bench_max.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o $(LDFLAGS) \
		-Wl,--wrap=malloc,--wrap=calloc,--wrap=realloc,--wrap=free -lm -o $@

test: all
	./build/$(MODE)/test_perf2
	python3 -I tests/test_max.py

bench: all
	python3 bench/bench.py

bench-max: build/$(MODE)/bench_max
	./build/$(MODE)/bench_max

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench clean
