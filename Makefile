CC ?= gcc
BASE ?= -D_POSIX_C_SOURCE=200809L -std=c11 -Wall -Wextra -Iinclude -g -O3 -fPIC
MODE ?= plain
ifeq ($(MODE),asan)
SAN := -fsanitize=address,undefined -fno-omit-frame-pointer
else
SAN :=
endif
CFLAGS := $(BASE) $(SAN)
LDFLAGS := $(SAN)

BIN := build/$(MODE)

all: $(BIN)/libperf2.so $(BIN)/test_perf2 $(BIN)/test_median $(BIN)/bench_median $(BIN)/heap_probe

$(BIN):
	mkdir -p $(BIN)

$(BIN)/perf2.o: src/perf2.c | $(BIN)
	$(CC) $(CFLAGS) -c $< -o $@

$(BIN)/libperf2.so: $(BIN)/perf2.o
	$(CC) -shared $< $(LDFLAGS) -lm -o $@

$(BIN)/test_perf2: tests/test_perf2.c $(BIN)/perf2.o | $(BIN)
	$(CC) $(CFLAGS) $< $(BIN)/perf2.o $(LDFLAGS) -lm -o $@

$(BIN)/test_median: tests/test_median.c $(BIN)/perf2.o | $(BIN)
	$(CC) $(CFLAGS) $< $(BIN)/perf2.o $(LDFLAGS) -lm -o $@

$(BIN)/bench_median: bench/bench_median.c $(BIN)/perf2.o | $(BIN)
	$(CC) $(CFLAGS) $< $(BIN)/perf2.o $(LDFLAGS) -lm -o $@

$(BIN)/heap_probe: bench/heap_probe.c $(BIN)/perf2.o | $(BIN)
	$(CC) $(CFLAGS) $< $(BIN)/perf2.o $(LDFLAGS) -lm -o $@

test: all
	./$(BIN)/test_perf2 >/dev/null
	./$(BIN)/test_median

test-asan:
	$(MAKE) clean
	$(MAKE) MODE=asan test

bench: all
	python3 bench/bench.py

bench-median: all
	./$(BIN)/bench_median

accept: all
	python3 bench/accept_median.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test test-asan bench bench-median accept clean
