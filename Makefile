CC ?= gcc
BASE ?= -D_POSIX_C_SOURCE=200809L -std=c11 -Wall -Wextra -Iinclude -g -O2 -fPIC
MODE ?= plain
ifeq ($(MODE),asan)
SAN := -fsanitize=address,undefined -fno-omit-frame-pointer
else
SAN :=
endif
CFLAGS := $(BASE) $(SAN)
LDFLAGS := $(SAN)

all: build/$(MODE)/libperf2.so build/$(MODE)/test_perf2 build/$(MODE)/test_histogram

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf2.o: src/perf2.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf2.so: build/$(MODE)/perf2.o
	$(CC) -shared $< $(LDFLAGS) -lm -o $@

build/$(MODE)/test_perf2: tests/test_perf2.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o $(LDFLAGS) -lm -o $@

# 直方图验收：--wrap 拦截堆分配，证明落桶内核零堆分配（查表在栈上）
build/$(MODE)/test_histogram: tests/test_histogram.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o $(LDFLAGS) \
		-Wl,--wrap=malloc -Wl,--wrap=calloc -Wl,--wrap=realloc -lm -o $@

test: all
	./build/$(MODE)/test_perf2
	./build/$(MODE)/test_histogram

test-py: all
	python3 tests/accept_histogram.py

bench: all
	python3 bench/bench.py
	python3 bench/bench_histogram.py

bench-histogram: all
	python3 bench/bench_histogram.py

verify: test test-py bench-histogram

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test test-py bench bench-histogram verify clean
