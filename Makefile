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

all: build/$(MODE)/libperf2.so build/$(MODE)/test_perf2 build/$(MODE)/libperf3.so build/$(MODE)/test_perf3

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf2.o: src/perf2.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/perf3.o: src/perf3.c include/perf3.h | build/$(MODE)
	$(CC) $(CFLAGS) -ffp-contract=off -c $< -o $@

build/$(MODE)/libperf2.so: build/$(MODE)/perf2.o
	$(CC) -shared $< $(LDFLAGS) -lm -o $@

build/$(MODE)/libperf3.so: build/$(MODE)/perf3.o
	$(CC) -shared $< $(LDFLAGS) -lm -o $@

build/$(MODE)/test_perf2: tests/test_perf2.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o $(LDFLAGS) -lm -o $@

build/$(MODE)/test_perf3: tests/test_perf3.c build/$(MODE)/perf3.o build/$(MODE)/perf2.o build/$(MODE)/malloc_wrap.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf3.o build/$(MODE)/perf2.o build/$(MODE)/malloc_wrap.o $(LDFLAGS) \
		-Wl,--wrap=malloc -Wl,--wrap=calloc -Wl,--wrap=realloc -lm -o $@

build/$(MODE)/malloc_wrap.o: tests/malloc_wrap.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

test: all
	./build/$(MODE)/test_perf2
	./build/$(MODE)/test_perf3

bench: all
	python3 bench/bench.py
	python3 bench/bench_perf3.py

accept: all
	python3 bench/acceptance.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench accept clean
