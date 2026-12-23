// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
/* Host test of q20-emmc-init's map reader: the unchanged source with main renamed, read_map() on one file.
 * The second argument is the size of the eMMC in sectors, which wait_emmc() reads on the phone. With a third,
 * fence() runs after a map that was read: what it writes to the write fence goes to that file (on the computer
 * the file is no fence, so fence() itself then reports that it is not sealed). */
#define _GNU_SOURCE
static const char *test_map_path, *test_fence_path = "/nonexistent";
#define MAP_PATH test_map_path
#define FENCE_PATH test_fence_path
#define main emmc_init_main
#include "../q20-emmc-init.c"
#undef main

int main(int argc, char **argv)
{
    int rc;

    if (argc != 3 && argc != 4)
        return 2;
    test_map_path = argv[1];
    emmc_sectors = strtoul(argv[2], NULL, 10);
    rc = read_map();
    printf("rc=%d extents=%d system=%llu vendor=%llu userdata=%llu firmware=%llu marker=%llu\n", rc, n_extents,
           (unsigned long long)file_bytes[0], (unsigned long long)file_bytes[1],
           (unsigned long long)file_bytes[2], (unsigned long long)file_bytes[3],
           (unsigned long long)file_bytes[4]);
    if (argc == 4 && rc == 0) {
        test_fence_path = argv[3];
        printf("fence=%d\n", fence());
    }
    return 0;
}
