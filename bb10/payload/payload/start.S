/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */

/*
 * start.S — entry, header, exception vectors and the few privileged instructions of the payload.
 * Everything else is payload.c.
 *
 * Entry contract (see ../README.md): CPU0, MMU off, IRQ and asynchronous aborts masked, SYS or SVC
 * mode, registers and stack undefined. The entry point is the blob base. The blob is position
 * independent: the base comes from the pc.
 *
 * Every privileged write of the payload is in this file:
 *   cpsid aif, #0x13                 SVC mode, masks (the device ignores F: FIQ belongs to TZ)
 *   mcr VBAR, mcr SCTLR (V bit only) own exception vectors, only with F_VECTORS
 *   mcr ICIALLU, mcr BPIALL          before the jump to H_ENTRY_PA
 *   (PAYLOAD_TZ only) smc #0, mcr BPIALL before and after: the TrustZone pet, only with F_TZ_PET
 * build.sh checks that list on the linked image.
 */
#include "payload.h"

    .syntax unified
    .arch armv7-a
    .arm

    .section .text.head, "ax", %progbits
    .global _blob_start
    .hidden _blob_start
_blob_start:
    b       _start                          @ H_BRANCH
    .word   PAYLOAD_MAGIC0                     @ H_MAGIC0
    .word   PAYLOAD_MAGIC1                     @ H_MAGIC1
#ifdef PAYLOAD_TZ
    .word   PAYLOAD_VERSION_TZ                 @ H_VERSION
#else
    .word   PAYLOAD_VERSION                    @ H_VERSION
#endif
    .word   PAYLOAD_HDR_SIZE                   @ H_HDR_SIZE
    .word   __payload_file_size                @ H_FILE_SIZE (absolute symbol from payload.ld)
    .word   __payload_mem_size                 @ H_MEM_SIZE
    .space  PAYLOAD_HDR_SIZE - 0x1C            @ make-payload.py and the loader fill the rest
                                            @ (build.sh checks that _start is at PAYLOAD_HDR_SIZE)

    .global _start
    .hidden _start
    .type _start, %function
_start:
    mrs     r5, cpsr                        @ for the trace
    cpsid   aif, #0x13                      @ SVC; A and I masked
    mrc     p15, 0, r6, c1, c0, 0           @ SCTLR
    tst     r6, #1
1:  bne     1b                              @ MMU on is not the contract: touch nothing, spin
    adr     r4, _start
    sub     r4, r4, #PAYLOAD_HDR_SIZE          @ blob base
    movw    r3, #:lower16:__payload_mem_size
    movt    r3, #:upper16:__payload_mem_size
    add     sp, r4, r3                      @ the stack is the top of the blob's own memory
    mov     r0, r4
    mov     r1, r5
    mov     r2, r6
    bl      payload_main                       @ (base, cpsr at entry, sctlr, mem size); never returns
2:  b       2b
    .size _start, . - _start

/* Exception vectors (VBAR needs 32-byte alignment). Nothing returns from an exception: the
 * handler records the vector, lr and spsr, then waits for the watchdog. */
    .balign 32
    .global payload_vectors
    .hidden payload_vectors
payload_vectors:
    b       Lvec_reset
    b       Lvec_undef
    b       Lvec_svc
    b       Lvec_pabt
    b       Lvec_dabt
    b       Lvec_unused
    b       Lvec_irq
    b       Lvec_fiq
Lvec_reset:
    mov     r0, #0x00
    b       Lvec_common
Lvec_undef:
    mov     r0, #0x04
    b       Lvec_common
Lvec_svc:
    mov     r0, #0x08
    b       Lvec_common
Lvec_pabt:
    mov     r0, #0x0C
    b       Lvec_common
Lvec_dabt:
    mov     r0, #0x10
    b       Lvec_common
Lvec_unused:
    mov     r0, #0x14
    b       Lvec_common
Lvec_irq:
    mov     r0, #0x18
    b       Lvec_common
Lvec_fiq:
    mov     r0, #0x1C
Lvec_common:
    mov     r1, lr
    mrs     r2, spsr
    cpsid   aif, #0x13
    adr     r4, _start
    sub     r4, r4, #PAYLOAD_HDR_SIZE
    movw    r3, #:lower16:__payload_mem_size
    movt    r3, #:upper16:__payload_mem_size
    add     sp, r4, r3                      @ a fresh stack: the interrupted frames are abandoned
    bl      payload_exception                  @ (vector offset, lr, spsr); never returns
3:  b       3b

/* u32 payload_set_vectors(u32 address): VBAR first, then SCTLR.V <- 0. Returns VBAR read back. */
    .global payload_set_vectors
    .hidden payload_set_vectors
    .type payload_set_vectors, %function
payload_set_vectors:
    mcr     p15, 0, r0, c12, c0, 0          @ VBAR
    isb
    mrc     p15, 0, r1, c1, c0, 0
    bic     r1, r1, #0x2000                 @ SCTLR.V
    mcr     p15, 0, r1, c1, c0, 0
    isb
    mrc     p15, 0, r0, c12, c0, 0
    bx      lr
    .size payload_set_vectors, . - payload_set_vectors

/* void payload_icache_inval(void): ICIALLU + BPIALL. The copies were made with data writes, so no
 * stale instruction line may exist for the destination when the instruction cache is on. */
    .global payload_icache_inval
    .hidden payload_icache_inval
    .type payload_icache_inval, %function
payload_icache_inval:
    mov     r0, #0
    mcr     p15, 0, r0, c7, c5, 0           @ ICIALLU
    mcr     p15, 0, r0, c7, c5, 6           @ BPIALL
    dsb
    isb
    bx      lr
    .size payload_icache_inval, . - payload_icache_inval

    .global payload_mpidr
    .hidden payload_mpidr
    .type payload_mpidr, %function
payload_mpidr:
    mrc     p15, 0, r0, c0, c0, 5
    bx      lr
    .size payload_mpidr, . - payload_mpidr

    .global payload_cpsr
    .hidden payload_cpsr
    .type payload_cpsr, %function
payload_cpsr:
    mrs     r0, cpsr
    bx      lr
    .size payload_cpsr, . - payload_cpsr

/* void payload_spin(void): never returns. In assembly so that no compiler can treat the endless
 * loop as unreachable and drop the checks that lead to it. */
    .global payload_spin
    .hidden payload_spin
    .type payload_spin, %function
payload_spin:
    b       payload_spin
    .size payload_spin, . - payload_spin

/* void payload_jump(u32 entry, u32 r0, u32 r1, u32 r2): SVC mode, masked, ARM state. */
    .global payload_jump
    .hidden payload_jump
    .type payload_jump, %function
payload_jump:
    mov     r12, r0
    mov     r0, r1
    mov     r1, r2
    mov     r2, r3
    mov     r3, #0
    mov     lr, #0
    bx      r12
    .size payload_jump, . - payload_jump

#ifdef PAYLOAD_TZ
/* u32 payload_smc(u32 cmd_pa, u32 most, u32 *used): one SCM call the way the stock manager makes it
 * (the stock trustzone-msm8x60 manager saves r4-r12 and lr, passes 1 in r0, the stack pointer in
 * r1 and the buffer address in r2, invalidates the branch predictor, executes smc #0, repeats it
 * while r0 comes back as 1, and invalidates the branch predictor again). The stock loop has no
 * bound. Here r0 == 1 ("interrupted")
 * is answered with another smc at most `most` times in all, because this payload never takes the
 * interrupt TrustZone would be making room for. *used gets the number of smc instructions.
 * r4-r6 hold the bookkeeping across the call: the caller's r4-r12 come back unchanged from the
 * secure world (the 3.4 kernel's smc() relies on the same and lists only r3 as clobbered). */
    .arch_extension sec
    .global payload_smc
    .hidden payload_smc
    .type payload_smc, %function
payload_smc:
    push    {r4-r12, lr}
    mov     r4, r1
    mov     r5, r2
    mov     r6, #0
    mov     r2, r0
    mov     r0, #1
    mov     r1, sp
    mcr     p15, 0, r0, c7, c5, 6           @ BPIALL
    isb
1:  add     r6, r6, #1
    smc     #0
    teq     r0, #1
    bne     2f
    cmp     r6, r4
    blo     1b
2:  mcr     p15, 0, r0, c7, c5, 6           @ BPIALL
    str     r6, [r5]
    pop     {r4-r12, lr}
    bx      lr
    .size payload_smc, . - payload_smc

/* The loader's token table: the first bytes of the blob's memory above the file image
 * (base + H_FILE_SIZE). The payload only reads it. */
    .section .tztab, "aw", %nobits
    .balign 16
    .space  TZ_TAB_BYTES
#endif

    .section .stack, "aw", %nobits
    .balign 16
    .space  0x1000
