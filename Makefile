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

all: build/$(MODE)/libperf2.so build/$(MODE)/test_perf2 build/$(MODE)/test_bucket

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf2.o: src/perf2.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/bucket.o: src/bucket.c include/perf2.h | build/$(MODE)
	$(CC) $(CFLAGS) -c src/bucket.c -o $@

build/$(MODE)/libperf2.so: build/$(MODE)/perf2.o build/$(MODE)/bucket.o
	$(CC) -shared $^ $(LDFLAGS) -lm -o $@

build/$(MODE)/test_perf2: tests/test_perf2.c build/$(MODE)/perf2.o build/$(MODE)/bucket.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o build/$(MODE)/bucket.o $(LDFLAGS) -lm -o $@

build/$(MODE)/test_bucket: tests/test_bucket.c build/$(MODE)/perf2.o build/$(MODE)/bucket.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o build/$(MODE)/bucket.o $(LDFLAGS) -lm -o $@

test: all
	./build/$(MODE)/test_perf2
	./build/$(MODE)/test_bucket
	python3 tests/test_bucket.py
	python3 tests/test_server.py

bench: all
	python3 bench/bench.py
	python3 bench/bucket_bench.py

pytest: all
	python3 tests/test_bucket.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench pytest clean
