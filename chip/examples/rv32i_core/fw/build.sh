#!/bin/sh
# Builds fw/hex/<test>.hex for every fw/riscv-tests/rv32ui/*.S that the core can run (see SKIP below).
# Uses riscv64-unknown-elf-gcc from the PATH, or the pinned tool container when it is not there:
#   chip/examples/rv32i_core/fw/build.sh
# The hex files are committed, so `icflow build` needs no compiler. Output: one 32-bit word per line, address 0 first,
# and hex/tests.txt, the list of test names that the testbench runs.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
IMAGE=hpretl/iic-osic-tools@sha256:bc8a36ad88a3c9a8edf24cb4fa97141aaa570e1243be50b28eb90f980498e380
# fence_i needs Zifencei and ma_data needs misaligned access support: both are outside the ISA of this core.
SKIP="fence_i ma_data"

if [ "${1:-}" != "--inside" ] && ! command -v riscv64-unknown-elf-gcc >/dev/null 2>&1; then
    exec docker run --rm --user "$(id -u):$(id -g)" -e IIC_OSIC_TOOLS_QUIET=1 -v "$HERE:/fw" -w /fw "$IMAGE" \
        --skip sh /fw/build.sh --inside
fi

cd "$HERE"
mkdir -p hex
rm -f hex/*.hex hex/tests.txt
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
for src in riscv-tests/rv32ui/*.S; do
    t=$(basename "$src" .S)
    case " $SKIP " in *" $t "*) continue ;; esac
    riscv64-unknown-elf-gcc -march=rv32i -mabi=ilp32 -nostdlib -nostartfiles -static -Wl,-T,link.ld -Wl,--no-warn-rwx-segments \
        -Ienv -Iriscv-tests/macros/scalar "$src" -o "$tmp/$t.elf"
    riscv64-unknown-elf-objcopy -O binary "$tmp/$t.elf" "$tmp/$t.bin"
    od -An -v -tx4 -w4 "$tmp/$t.bin" | tr -d ' ' > "hex/$t.hex"
    echo "$t" >> hex/tests.txt
done
echo "built $(ls hex/*.hex | wc -l) tests into hex/"
