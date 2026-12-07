/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */
/*
 * start.S — entry point of the BB10-side executables (QNX Neutrino, ARMv7, position independent).
 *
 * This file and start-libc.c are the project's own start-up code. They are linked first into
 * every executable in place of the BB10 SDK's start-up objects, so that an executable holds only
 * code compiled from this repository. The design note in README.md lists every fact about the
 * platform that this code relies on and where each fact comes from.
 *
 * State on entry (see README.md):
 *   sp   -> argc, argv[0..argc-1], NULL, envp[...], NULL, auxiliary vector (ends with AT_NULL)
 *   r0   = function the run-time linker wants called at exit, or 0
 * _start keeps both, clears the frame pointer and the link register so that a stack walk ends
 * here, aligns the stack to 8 bytes as the procedure call standard requires at a call, and
 * enters C. bb2droid_start_libc() does not return.
 */

    .syntax unified
    .arch   armv7-a
    .arm

    .text
    .balign 4
    .global _start
    .type   _start, %function
_start:
    mov     r1, r0                      @ exit function of the run-time linker
    mov     r0, sp                      @ the initial stack block
    mov     fp, #0
    mov     lr, #0
    bic     sp, sp, #7
    bl      bb2droid_start_libc
    udf     #0                          @ not reached
    .size   _start, . - _start

/*
 * _init and _fini: the functions the dynamic section names as DT_INIT and DT_FINI. The
 * executables have nothing to do there (constructors and destructors go through .init_array and
 * .fini_array, which bb2droid_start_libc() runs), so both return at once.
 */
    .section .init, "ax", %progbits
    .balign 4
    .global _init
    .type   _init, %function
_init:
    bx      lr
    .size   _init, . - _init

    .section .fini, "ax", %progbits
    .balign 4
    .global _fini
    .type   _fini, %function
_fini:
    bx      lr
    .size   _fini, . - _fini

/*
 * QNX stack note: tells the process loader how to set up the main thread's stack. Owner "QNX",
 * type 3 (QNT_STACK), two 32-bit words: the stack size (0 = the system default) and the number
 * of bytes of it to allocate when the process starts (4096; the rest is allocated on first use).
 * These are the values the executables have always been built with.
 */
    .section .note, "a", %note
    .balign 4
    .long   2f - 1f                     @ size of the owner name
    .long   4f - 3f                     @ size of the descriptor
    .long   3                           @ QNT_STACK
1:  .asciz  "QNX"
2:  .balign 4
3:  .long   0                           @ stack size: system default
    .long   4096                        @ allocated at start
4:

    .section .note.GNU-stack, "", %progbits
