/*
 * SPDX-License-Identifier: Apache-2.0
 * Copyright The bb2droid Authors
 *
 * loader-table.h — ARMv7 short-descriptor level-1 table helpers. Pure functions (no system
 * calls, no libc), shared by handoff-loader.c and the host tests.
 *
 * Reference: ARM DDI 0406C B3.5 (short-descriptor format), B3.8.3 (TEX remap, PRRR/NMRR).
 */
#ifndef LOADER_TABLE_H
#define LOADER_TABLE_H

#include <stddef.h>
#include <stdint.h>

#define TBL_L1_ENTRIES 4096u
#define TBL_HALF 2048u
#define TBL_SECTION 0x00100000u

enum tbl_kind { TBL_FAULT, TBL_TABLE, TBL_SECT, TBL_SUPER, TBL_RESERVED };

static inline enum tbl_kind tbl_kind(uint32_t entry)
{
    switch (entry & 3u) {
    case 0:
        return TBL_FAULT;
    case 1:
        return TBL_TABLE;
    case 2:
        return (entry & (1u << 18)) ? TBL_SUPER : TBL_SECT;
    default:
        return TBL_RESERVED;
    }
}

/* Size in bytes of the table TTBR0 points at for TTBCR.N. */
static inline uint32_t tbl_ttbr0_size(uint32_t n)
{
    return 0x4000u >> n;
}

/* Bytes to skip from pa to the next multiple of size (a power of two). */
static inline uint32_t tbl_align_offset(uint32_t pa, uint32_t size)
{
    return (size - (pa & (size - 1))) & (size - 1);
}

/* TEX remap: memory type of region n = {TEX[0], C, B}. 0 strongly-ordered, 1 device, 2 normal. */
static inline unsigned tbl_prrr_type(uint32_t prrr, unsigned n)
{
    return (prrr >> (2 * n)) & 3u;
}

/* Inner (bits 2n+1:2n) and outer (bits 2n+17:2n+16) cache policy of region n:
 * 0 non-cacheable, 1 write-back write-allocate, 2 write-through, 3 write-back no allocate. */
static inline unsigned tbl_nmrr_inner(uint32_t nmrr, unsigned n)
{
    return (nmrr >> (2 * n)) & 3u;
}

static inline unsigned tbl_nmrr_outer(uint32_t nmrr, unsigned n)
{
    return (nmrr >> (2 * n + 16)) & 3u;
}

/* Picks the region index for an executable normal-memory section: normal memory with inner and
 * outer write-back write-allocate first, then any write-back, then any cacheable, then any normal.
 * Returns the index 0..7, or -1 when PRRR has no normal region. */
static inline int tbl_pick_region(uint32_t prrr, uint32_t nmrr)
{
    int best = -1, best_score = -1;
    unsigned n;

    for (n = 0; n < 8; n++) {
        unsigned inner = tbl_nmrr_inner(nmrr, n), outer = tbl_nmrr_outer(nmrr, n);
        int score;

        if (tbl_prrr_type(prrr, n) != 2)
            continue;
        if (inner == 1 && outer == 1)
            score = 4;
        else if ((inner == 1 || inner == 3) && (outer == 1 || outer == 3))
            score = 3;
        else if (inner != 0 && outer != 0)
            score = 2;
        else if (inner != 0 || outer != 0)
            score = 1;
        else
            score = 0;
        if (score > best_score) {
            best_score = score;
            best = (int)n;
        }
    }
    return best;
}

/* Region index and S bit of a second-level small-page descriptor. Returns 0, or -1 when the
 * entry is not a small page. */
static inline int tbl_small_page_region(uint32_t pte, unsigned *region, unsigned *shared)
{
    if ((pte & 2u) == 0)
        return -1;
    *region = ((pte >> 6) & 1u) << 2 | ((pte >> 3) & 1u) << 1 | ((pte >> 2) & 1u);
    *shared = (pte >> 10) & 1u;
    return 0;
}

/* The same for a second-level large-page descriptor (bits 1:0 = 01) and for a first-level
 * section descriptor: a big contiguous buffer may be mapped with either. */
static inline int tbl_large_page_region(uint32_t pte, unsigned *region, unsigned *shared)
{
    if ((pte & 3u) != 1u)
        return -1;
    *region = ((pte >> 12) & 1u) << 2 | ((pte >> 3) & 1u) << 1 | ((pte >> 2) & 1u);
    *shared = (pte >> 10) & 1u;
    return 0;
}

static inline int tbl_section_region(uint32_t entry, unsigned *region, unsigned *shared)
{
    if (tbl_kind(entry) != TBL_SECT)
        return -1;
    *region = ((entry >> 12) & 1u) << 2 | ((entry >> 3) & 1u) << 1 | ((entry >> 2) & 1u);
    *shared = (entry >> 16) & 1u;
    return 0;
}

/* Section descriptor: PL1 read/write only (AP[2:0] = 001), domain 0, executable (XN = 0),
 * global (nG = 0), memory type from the region index (TEX[0], C, B) with TEX[2:1] = 0. */
static inline uint32_t tbl_section(uint32_t pa, unsigned region, unsigned shared)
{
    return (pa & 0xFFF00000u) | (shared ? 1u << 16 : 0) | ((region >> 2) & 1u) << 12 | 1u << 10 |
           ((region >> 1) & 1u) << 3 | (region & 1u) << 2 | 2u;
}

/* How tbl_build() placed the identity section. */
enum tbl_place {
    TBL_PLACE_FREE = 0,     /* the slot was a fault entry */
    TBL_PLACE_IDENTITY = 1, /* the slot already was a section mapping the same megabyte */
    TBL_PLACE_CONFLICT = -1 /* the slot maps something else: nothing was written to it */
};

/* What the level-1 entry `old` means for an identity section of the megabyte of tramp_pa. */
static inline enum tbl_place tbl_classify(uint32_t old, uint32_t tramp_pa)
{
    if (tbl_kind(old) == TBL_FAULT)
        return TBL_PLACE_FREE;
    if (tbl_kind(old) == TBL_SECT && (old & 0xFFF00000u) == (tramp_pa & 0xFFF00000u))
        return TBL_PLACE_IDENTITY;
    return TBL_PLACE_CONFLICT;
}

/* The entry the full table would inherit at the slot of tramp_pa (TTBCR.N = 1 layout). */
static inline uint32_t tbl_slot_entry(const volatile uint32_t *process,
                                       const volatile uint32_t *kernel, uint32_t tramp_pa)
{
    uint32_t slot = tramp_pa >> 20;

    return slot < TBL_HALF ? process[slot] : kernel[slot];
}

#define TBL_TABLE_LEN 0x4000u
#define TBL_TRAMP_PAGE 0x1000u
#define TBL_USE_LEN (TBL_TABLE_LEN + TBL_TRAMP_PAGE) /* table, then one trampoline page */
#define TBL_NO_PLACE 0xFFFFFFFFu

/*
 * Where inside the physically contiguous run [pa, pa + len) the table and the trampoline page
 * can go so that the megabyte of the trampoline has a usable identity slot. Candidates are the
 * first 16 KiB boundary of the run and every megabyte boundary inside it. `need` is the number of
 * contiguous bytes wanted from the table on (TBL_USE_LEN, plus whatever the caller puts behind
 * the trampoline page); candidates below `floor` (a megabyte boundary, or 0) are skipped. Returns
 * the offset of the table from pa (the trampoline page follows at +16 KiB), or TBL_NO_PLACE.
 * Reads only. The caller guarantees pa + len <= 4 GiB.
 * avoid[0..avoid_count): physical ranges the `need` bytes must not touch (handoff: the places the
 * payload copies its segments to). *avoided counts the candidates given up for that reason only.
 */
struct tbl_range {
    uint32_t pa, len;
};

static inline uint32_t tbl_find_place_avoid(const volatile uint32_t *process,
                                             const volatile uint32_t *kernel, uint32_t pa, uint32_t len,
                                             uint32_t need, uint32_t floor,
                                             const struct tbl_range *avoid, unsigned avoid_count,
                                             enum tbl_place *kind, unsigned *avoided)
{
    uint32_t offset = tbl_align_offset(pa, TBL_TABLE_LEN);

    if (avoided)
        *avoided = 0;
    while (need >= TBL_USE_LEN && offset <= len && len - offset >= need) {
        uint32_t tramp_pa = pa + offset + TBL_TABLE_LEN, megabyte = (pa + offset) >> 20;
        enum tbl_place k = tbl_classify(tbl_slot_entry(process, kernel, tramp_pa), tramp_pa);

        if (k != TBL_PLACE_CONFLICT && pa + offset >= floor) {
            uint64_t first = (uint64_t)pa + offset, end = first + need;
            unsigned i, hit = 0;

            for (i = 0; i < avoid_count; i++)
                if (avoid[i].len != 0 && first < (uint64_t)avoid[i].pa + avoid[i].len && avoid[i].pa < end)
                    hit = 1;
            if (!hit) {
                *kind = k;
                return offset;
            }
            if (avoided)
                (*avoided)++;
        }
        if (megabyte >= 0xFFFu)
            break;
        offset = ((megabyte + 1) << 20) - pa;
    }
    *kind = TBL_PLACE_CONFLICT;
    return TBL_NO_PLACE;
}

static inline uint32_t tbl_find_place_ex(const volatile uint32_t *process,
                                          const volatile uint32_t *kernel, uint32_t pa, uint32_t len,
                                          uint32_t need, uint32_t floor, enum tbl_place *kind)
{
    return tbl_find_place_avoid(process, kernel, pa, len, need, floor, NULL, 0, kind, NULL);
}

static inline uint32_t tbl_find_place(const volatile uint32_t *process,
                                       const volatile uint32_t *kernel, uint32_t pa, uint32_t len,
                                       enum tbl_place *kind)
{
    return tbl_find_place_ex(process, kernel, pa, len, TBL_USE_LEN, 0, kind);
}

/*
 * Full 16 KiB table for TTBCR.N = 0:
 *   entries 0..2047    = the process table (what TTBR0 covers while TTBCR.N = 1)
 *   entries 2048..4095 = the same entries of the kernel table (what TTBR1 covers)
 *   entry tramp_pa>>20 = `section`, unless the slot maps something else (CONFLICT)
 * The sources may be live kernel memory, hence volatile.
 */
static inline enum tbl_place tbl_build(uint32_t *full, const volatile uint32_t *process,
                                         const volatile uint32_t *kernel, uint32_t tramp_pa,
                                         uint32_t section)
{
    uint32_t slot = tramp_pa >> 20, i;
    volatile uint32_t *out = full;
    enum tbl_place place;

    for (i = 0; i < TBL_HALF; i++)
        out[i] = process[i];
    for (i = TBL_HALF; i < TBL_L1_ENTRIES; i++)
        out[i] = kernel[i];
    place = tbl_classify(out[slot], tramp_pa);
    if (place != TBL_PLACE_CONFLICT)
        out[slot] = section;
    return place;
}

/* Number of words that differ between the table and what tbl_build() would write now. */
static inline uint32_t tbl_verify(const uint32_t *full, const volatile uint32_t *process,
                                   const volatile uint32_t *kernel, uint32_t tramp_pa,
                                   uint32_t section)
{
    const volatile uint32_t *in = full;
    uint32_t slot = tramp_pa >> 20, bad = 0, i;

    for (i = 0; i < TBL_L1_ENTRIES; i++) {
        uint32_t want = i < TBL_HALF ? process[i] : kernel[i];

        if (i == slot)
            want = section;
        if (in[i] != want)
            bad++;
    }
    return bad;
}

/* One word of the table that is not what tbl_build() would write now. */
struct tbl_diffw {
    uint32_t index, copy, live;
};
#define TBL_DIFF_MAX 16u
#define TBL_SETTLE_TRIES 3u

/* tbl_verify() that also records the first `max` differing words. Each live word is read once:
 * the value recorded is the value compared. */
static inline uint32_t tbl_verify_list(const uint32_t *full, const volatile uint32_t *process,
                                        const volatile uint32_t *kernel, uint32_t tramp_pa,
                                        uint32_t section, struct tbl_diffw *list, uint32_t max)
{
    const volatile uint32_t *in = full;
    uint32_t slot = tramp_pa >> 20, bad = 0, i;

    for (i = 0; i < TBL_L1_ENTRIES; i++) {
        uint32_t want = i < TBL_HALF ? process[i] : kernel[i], have = in[i];

        if (i == slot)
            want = section;
        if (have != want) {
            if (bad < max) {
                list[bad].index = i;
                list[bad].copy = have;
                list[bad].live = want;
            }
            bad++;
        }
    }
    return bad;
}

/*
 * Copy and verify back to back, again when the two differ, at most `max_tries` times. There is
 * nothing between a copy and its verification but the two loops, so a caller that makes no
 * system call around this gets a table that matched the live ones a few microseconds ago.
 * Returns the number of differing words of the last try (0 = settled); *tries = tries made;
 * *place = result of the last tbl_build(). list/max: the differing words of the last try that
 * failed, if any (*listed = how many of them there were, 0 when every try matched).
 */
static inline uint32_t tbl_settle(uint32_t *full, const volatile uint32_t *process,
                                   const volatile uint32_t *kernel, uint32_t tramp_pa, uint32_t section,
                                   uint32_t max_tries, uint32_t *tries, enum tbl_place *place,
                                   struct tbl_diffw *list, uint32_t max, uint32_t *listed)
{
    struct tbl_diffw now[TBL_DIFF_MAX];
    uint32_t bad = 0, i;

    *tries = 0;
    *listed = 0;
    *place = TBL_PLACE_CONFLICT;
    while (*tries < max_tries) {
        (*tries)++;
        *place = tbl_build(full, process, kernel, tramp_pa, section);
        if (*place == TBL_PLACE_CONFLICT)
            return TBL_L1_ENTRIES;
        bad = tbl_verify_list(full, process, kernel, tramp_pa, section, now, TBL_DIFF_MAX);
        if (bad == 0)
            return 0;
        *listed = bad;
        for (i = 0; i < bad && i < max && i < TBL_DIFF_MAX; i++)
            list[i] = now[i];
    }
    return bad;
}

/* Plain copy and compare for the `ttbr` test (words = table size / 4). */
static inline void tbl_copy(uint32_t *to, const volatile uint32_t *from, uint32_t words)
{
    volatile uint32_t *out = to;
    uint32_t i;

    for (i = 0; i < words; i++)
        out[i] = from[i];
}

static inline uint32_t tbl_diff(const uint32_t *a, const volatile uint32_t *b, uint32_t words)
{
    const volatile uint32_t *in = a;
    uint32_t bad = 0, i;

    for (i = 0; i < words; i++)
        if (in[i] != b[i])
            bad++;
    return bad;
}

#endif
