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

all: build/$(MODE)/libperf2.so build/$(MODE)/test_perf2

build/$(MODE):
	mkdir -p build/$(MODE)

build/$(MODE)/perf2.o: src/perf2.c | build/$(MODE)
	$(CC) $(CFLAGS) -c $< -o $@

build/$(MODE)/libperf2.so: build/$(MODE)/perf2.o
	$(CC) -shared $< $(LDFLAGS) -lm -o $@

build/$(MODE)/test_perf2: tests/test_perf2.c build/$(MODE)/perf2.o | build/$(MODE)
	$(CC) $(CFLAGS) $< build/$(MODE)/perf2.o $(LDFLAGS) -lm -o $@

test: all
	./build/$(MODE)/test_perf2

# 熵任务的八条验收标准（四项规模点 / 80us / 50ms / 末位一致 / 全相同为零 / 3x 堆 / 两种特殊输入 / 单次封送）
accept: all
	python3 tests/accept_entropy.py

gate: accept

# 服务端统计路径 + SQLite 统计表 + 前端接口
serve: all
	python3 bench/entropy_api_server.py

bench: all
	python3 bench/bench.py

clean:
	rm -rf build

-include $(wildcard build/*/*.d)

.PHONY: all test bench clean
