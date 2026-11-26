#!/bin/sh
# Builds fw/long/hex/loop.hex and tests.txt from loop.S, with the same flags as ../build.sh (compiler from the PATH, or
# the pinned tool container). The expected checksum in loop.S comes from this Python model of the loop:
#   s ^= s<<13; s ^= s>>17; s ^= s<<5 (32 bit); mem[s & 0x3c] = s; chk += mem[s & 0x3c]; 30000 rounds from s = 12345.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
IMAGE=hpretl/iic-osic-tools@sha256:bc8a36ad88a3c9a8edf24cb4fa97141aaa570e1243be50b28eb90f980498e380
if [ "${1:-}" != "--inside" ] && ! command -v riscv64-unknown-elf-gcc >/dev/null 2>&1; then
    exec docker run --rm --user "$(id -u):$(id -g)" -e IIC_OSIC_TOOLS_QUIET=1 -v "$HERE/..:/fw" -w /fw/long "$IMAGE" \
        --skip sh /fw/long/build.sh --inside
fi
cd "$HERE"
mkdir -p hex
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
riscv64-unknown-elf-gcc -march=rv32i -mabi=ilp32 -nostdlib -nostartfiles -static -Wl,-T,../link.ld -Wl,--no-warn-rwx-segments \
    -I../env loop.S -o "$tmp/loop.elf"
riscv64-unknown-elf-objcopy -O binary "$tmp/loop.elf" "$tmp/loop.bin"
od -An -v -tx4 -w4 "$tmp/loop.bin" | tr -d ' ' > hex/loop.hex
echo loop > hex/tests.txt
echo "built hex/loop.hex"
