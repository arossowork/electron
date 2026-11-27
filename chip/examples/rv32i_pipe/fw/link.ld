/* Linker script for the ISA tests: code at address 0 (the core's default reset vector), data right behind it.
   The memory of the testbench is 64 KiB. */
OUTPUT_ARCH(riscv)
ENTRY(_start)
SECTIONS
{
    . = 0x0;
    .text : { *(.text.init) *(.text .text.*) }
    . = ALIGN(16);
    .data : { *(.data .data.*) *(.sdata .sdata.*) }
    .bss  : { *(.bss .bss.*) *(COMMON) }
    _end = .;
    /DISCARD/ : { *(.riscv.attributes) *(.comment) *(.note*) }
}
