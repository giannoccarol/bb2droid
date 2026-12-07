/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */

/* Flat image of the payload. PAYLOAD_LINK_BASE is 0 for the shipped binary; build.sh links a
 * second time at another base and requires the same bytes (position independence). */
ENTRY(_blob_start)
SECTIONS
{
    . = PAYLOAD_LINK_BASE;
    __payload_base = .;
    .text : {
        KEEP(*(.text.head))
        *(.text .text.*)
    }
    .rodata : {
        *(.rodata .rodata.*)
        *(.data .data.*)
        . = ALIGN(16);
    }
    __payload_file_end = .;
    /* above the file image: the loader's token table (PAYLOAD_TZ builds only; without the input
     * section this output section does not exist), state (zeroed by the payload) and the stack */
    .tztab (NOLOAD) : {
        *(.tztab)
    }
    .bss (NOLOAD) : {
        *(.bss .bss.* COMMON)
        . = ALIGN(16);
    }
    .stack (NOLOAD) : {
        *(.stack)
        . = ALIGN(0x1000);
    }
    __payload_mem_end = .;
    __payload_file_size = ABSOLUTE(__payload_file_end - __payload_base);
    __payload_mem_size = ABSOLUTE(__payload_mem_end - __payload_base);
    /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) *(.note*) }
}
