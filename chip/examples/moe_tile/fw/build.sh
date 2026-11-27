#!/bin/sh
# Builds fw/hex/moe_tile_fw.hex from fw/moe_tile_fw.S and the program ROM rtl/moe_tile_rom.v from it.
# Uses riscv64-unknown-elf-gcc from the PATH, or the pinned tool container when it is not there:
#   chip/examples/moe_tile/fw/build.sh [project folder]     (default: the folder of this script's project)
# The hex file and the ROM are committed, so `icflow build` needs no compiler. Output: one 32-bit word per line.
# The mutation script runs it on a copy of the project (argument), inside the container.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
IMAGE=hpretl/iic-osic-tools@sha256:bc8a36ad88a3c9a8edf24cb4fa97141aaa570e1243be50b28eb90f980498e380
PROJ=${2:-$(dirname "$HERE")}
if [ "${1:-}" != "--inside" ] && ! command -v riscv64-unknown-elf-gcc >/dev/null 2>&1; then
    ROOT=$(cd "$HERE/../../../.." && pwd)
    exec docker run --rm --user "$(id -u):$(id -g)" -e IIC_OSIC_TOOLS_QUIET=1 -v "$ROOT:/ws" -w /ws "$IMAGE" \
        --skip sh "/ws/${HERE#$ROOT/}/build.sh" --inside "/ws/${PROJ#$ROOT/}"
fi
[ "${1:-}" = "--inside" ] || PROJ=${1:-$PROJ}
cd "$PROJ/fw"
mkdir -p hex
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
riscv64-unknown-elf-gcc -march=rv32i -mabi=ilp32 -nostdlib -nostartfiles -static -Wl,-T,link.ld -Wl,--no-warn-rwx-segments \
    moe_tile_fw.S -o "$tmp/fw.elf"
riscv64-unknown-elf-objcopy -O binary "$tmp/fw.elf" "$tmp/fw.bin"
od -An -v -tx4 -w4 "$tmp/fw.bin" | tr -d ' ' > hex/moe_tile_fw.hex
riscv64-unknown-elf-objdump -d -M no-aliases "$tmp/fw.elf" > hex/moe_tile_fw.lst
python3 mkrom.py --project "$PROJ"
echo "built $(wc -l < hex/moe_tile_fw.hex) words"
