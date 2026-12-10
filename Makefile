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

all: build/$(MODE)/libperf2.so build/$(MODE)/test_perf2 build/$(MODE)/test_group_count

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf2.o: src/perf2.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf2.so: build/$(MODE)/perf2.o
	$(CC) -shared $< $(LDFLAGS) -lm -o $@

build/$(MODE)/test_perf2: tests/test_perf2.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o $(LDFLAGS) -lm -o $@

build/$(MODE)/test_group_count: tests/test_group_count.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o $(LDFLAGS) \
		-Wl,--wrap=malloc -Wl,--wrap=calloc -Wl,--wrap=realloc -Wl,--wrap=free \
		-lm -o $@

build/$(MODE)/bench_group_count: bench/bench_group_count.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o $(LDFLAGS) -lm -o $@

test: all
	./build/$(MODE)/test_perf2
	./build/$(MODE)/test_group_count

test-py: all
	python3 tests/test_group_count.py

bench: all build/$(MODE)/bench_group_count
	python3 bench/bench.py
	python3 bench/bench_group_count.py

bench-group: all build/$(MODE)/bench_group_count
	python3 bench/bench_group_count.py

verify: test test-py bench-group

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test test-py bench bench-group verify clean
