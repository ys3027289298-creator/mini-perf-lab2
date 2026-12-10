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

all: build/$(MODE)/libperf2.so build/$(MODE)/test_perf2 build/$(MODE)/test_sliding_max

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf2.o: src/perf2.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf2.so: build/$(MODE)/perf2.o
	$(CC) -shared $< $(LDFLAGS) -lm -o $@

build/$(MODE)/test_perf2: tests/test_perf2.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o $(LDFLAGS) -lm -o $@

build/$(MODE)/test_sliding_max: tests/test_sliding_max.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o $(LDFLAGS) -lm -o $@

test: all
	./build/$(MODE)/test_perf2 >/dev/null && ./build/$(MODE)/test_sliding_max

test-c-max: all
	./build/$(MODE)/test_sliding_max

# 一键复现题面五条：C 层差分/回归/计时 + Python 侧全档验收
verify: test accept-max

accept-max: all
	python3 tests/accept_sliding_max.py

bench-max: all
	python3 bench/bench_sliding_max.py

bench: all
	python3 bench/bench.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test verify test-c-max accept-max bench-max bench clean
