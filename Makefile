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

all: build/$(MODE)/libperf2.so build/$(MODE)/test_perf2 build/$(MODE)/test_sliding

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf2.o: src/perf2.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf2.so: build/$(MODE)/perf2.o
	$(CC) -shared $< $(LDFLAGS) -lm -o $@

build/$(MODE)/test_perf2: tests/test_perf2.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o $(LDFLAGS) -lm -o $@

build/$(MODE)/test_sliding: tests/test_sliding.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o $(LDFLAGS) -lm -o $@

# 堆行为核查用 --wrap 拦截 malloc/free；ASan 自带分配拦截，仅在 plain 模式构建/运行。
ifeq ($(MODE),plain)
all: build/$(MODE)/test_sliding_mem

build/$(MODE)/test_sliding_mem: tests/test_sliding_mem.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o $(LDFLAGS) \
		-Wl,--wrap=malloc -Wl,--wrap=free -lm -o $@
endif

test: all
	./build/$(MODE)/test_perf2
	./build/$(MODE)/test_sliding
ifeq ($(MODE),plain)
	./build/$(MODE)/test_sliding_mem
endif

test-py: all
	python3 tests/test_sliding.py

bench: all
	python3 bench/bench.py
	python3 bench/bench_sliding.py

bench-sliding: all
	python3 bench/bench_sliding.py

verify: test test-py bench-sliding

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test test-py bench bench-sliding verify clean
