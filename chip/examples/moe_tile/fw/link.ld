/* Linker script of the tile firmware: code at address 0 (the reset vector of rv32i_core), no data, no stack. */
OUTPUT_ARCH(riscv)
ENTRY(_start)
SECTIONS
{
    . = 0x0;
    .text : { *(.text.init) *(.text .text.*) }
    /DISCARD/ : { *(.riscv.attributes) *(.comment) *(.note*) *(.data*) *(.bss*) }
}
