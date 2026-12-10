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

all: build/$(MODE)/libperf2.so build/$(MODE)/test_perf2 build/$(MODE)/test_min

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf2.o: src/perf2.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf2.so: build/$(MODE)/perf2.o
	$(CC) -shared $< $(LDFLAGS) -lm -o $@

build/$(MODE)/test_perf2: tests/test_perf2.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o $(LDFLAGS) -lm -o $@

# 最小值验收：--wrap 拦截 malloc/calloc/realloc，证明内核零堆分配
build/$(MODE)/test_min: tests/test_min.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o $(LDFLAGS) \
		-Wl,--wrap=malloc -Wl,--wrap=calloc -Wl,--wrap=realloc -lm -o $@

test: all
	./build/$(MODE)/test_perf2
	./build/$(MODE)/test_min
	python3 -I tests/accept_min.py

bench: all
	python3 -I bench/bench.py
	python3 -I bench/bench_min.py

# 最小值专项：验收基准（落 SQLite）+ 取数接口
bench-min: all
	python3 -I bench/bench_min.py

report-min: bench/min_bench.db
	python3 -I bench/report_min.py

serve-min: bench/min_bench.db
	python3 -I bench/api_server.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench bench-min report-min serve-min clean
