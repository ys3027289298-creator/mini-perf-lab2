CC ?= gcc
BASE ?= -D_POSIX_C_SOURCE=200809L -std=c11 -Wall -Wextra -Iinclude -g -O2 -fPIC
MODE ?= plain
ifeq ($(MODE),asan)
SAN := -fsanitize=address,undefined -fno-omit-frame-pointer
TEST_DEFS := -DP2_SANITIZER_BUILD
else
SAN :=
TEST_DEFS :=
endif
CFLAGS := $(BASE) $(SAN)
LDFLAGS := $(SAN)

all: build/$(MODE)/libperf2.so build/$(MODE)/test_perf2 build/$(MODE)/test_mean

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf2.o: src/perf2.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf2.so: build/$(MODE)/perf2.o
	$(CC) -shared $< $(LDFLAGS) -lm -o $@

build/$(MODE)/test_perf2: tests/test_perf2.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $(TEST_DEFS) $< build/$(MODE)/perf2.o $(LDFLAGS) -lm -o $@

build/$(MODE)/test_mean: tests/test_mean.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $(TEST_DEFS) $< build/$(MODE)/perf2.o $(LDFLAGS) -lm -o $@

test: all
	./build/$(MODE)/test_perf2
	./build/$(MODE)/test_mean

bench: all
	python3 bench/bench.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench clean
