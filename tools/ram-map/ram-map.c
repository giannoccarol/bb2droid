// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
//
// Prints the physical address map BB10 reports: walks the address-space table of the QNX system
// page (read-only, public <sys/syspage.h> API) and prints one line per entry with its full path
// name, e.g. /memory/ram/sysram. Needs no privilege and changes nothing.

#include <inttypes.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syspage.h>

static int valid_section(const struct syspage_entry *page, syspage_entry_info section)
{
    return section.entry_size && section.entry_off >= page->size &&
           (size_t)section.entry_off + section.entry_size <= page->total_size;
}

static const char *entry_path(char *path, size_t capacity,
                              const struct asinfo_entry *entries, size_t count,
                              const char *strings, size_t strings_size,
                              size_t offset)
{
    char *cursor = path + capacity - 1;
    size_t depth = 0;

    *cursor = '\0';
    while (offset != AS_NULL_OFF) {
        if (offset % sizeof(*entries) || offset / sizeof(*entries) >= count ||
            depth++ == count)
            return NULL;

        const struct asinfo_entry *entry = &entries[offset / sizeof(*entries)];
        if (entry->name >= strings_size)
            return NULL;

        const char *name = strings + entry->name;
        const char *end = memchr(name, '\0', strings_size - entry->name);
        if (!end || end == name)
            return NULL;

        size_t length = (size_t)(end - name);
        if (length >= (size_t)(cursor - path) || strcspn(name, "/ \t\r\n\v\f") != length)
            return NULL;

        cursor -= length;
        memcpy(cursor, name, length);
        *--cursor = '/';
        offset = entry->owner;
    }
    return cursor;
}

int main(void)
{
    const struct syspage_entry *page = _syspage_ptr;
    _Static_assert(sizeof(struct asinfo_entry) == 32, "Expected the BB10 ARM32 asinfo entry");

    if (!page || page->size < offsetof(struct syspage_entry, strings) + sizeof(page->strings) ||
        !valid_section(page, page->asinfo) || !valid_section(page, page->strings) ||
        page->asinfo.entry_off % _Alignof(struct asinfo_entry) ||
        page->asinfo.entry_size % sizeof(struct asinfo_entry)) {
        fputs("ram-map: invalid system page\n", stderr);
        return EXIT_FAILURE;
    }

    const struct asinfo_entry *entries = SYSPAGE_ENTRY(asinfo);
    const char *strings = (const char *)SYSPAGE_ENTRY(strings);
    size_t table_size = SYSPAGE_ENTRY_SIZE(asinfo);
    size_t strings_size = SYSPAGE_ENTRY_SIZE(strings);

    printf("Section:asinfo offset:0x%04x size:0x%04x elsize:0x%02x\n",
           (unsigned)page->asinfo.entry_off, (unsigned)table_size, (unsigned)sizeof(*entries));
    for (size_t offset = 0; offset < table_size; offset += sizeof(*entries)) {
        const struct asinfo_entry *entry = &entries[offset / sizeof(*entries)];
        char path[1024];
        const char *name = entry_path(path, sizeof(path), entries, table_size / sizeof(*entries),
                                      strings, strings_size, offset);
        if (!name || entry->end < entry->start) {
            fprintf(stderr, "ram-map: invalid entry at 0x%04x\n", (unsigned)offset);
            return EXIT_FAILURE;
        }

        printf("  %04x) %016" PRIx64 "-%016" PRIx64 " o:%04x %s\n", (unsigned)offset,
               (uint64_t)entry->start, (uint64_t)entry->end, (unsigned)entry->owner, name);
    }
    if (fflush(stdout) == EOF || ferror(stdout)) {
        perror("ram-map: stdout");
        return EXIT_FAILURE;
    }
    return EXIT_SUCCESS;
}
