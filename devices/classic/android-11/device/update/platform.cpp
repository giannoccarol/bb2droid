// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
//
// platform.h on the phone.
#include "platform.h"

#include <android/log.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/fiemap.h>
#include <linux/fs.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/statvfs.h>
#include <sys/wait.h>
#include <unistd.h>

#include <algorithm>
#include <memory>

namespace platform {

std::string folder() { return "/data/q20-update"; }

int open_block(const char *name, bool write, bool direct) {
    // the numbers of the devices follow the order q20-emmc-init made them in: go by the name
    for (int i = 0; i < 16; i++) {
        std::string dm = "dm-" + std::to_string(i);
        char have[32] = {};
        int fd = open(("/sys/block/" + dm + "/dm/name").c_str(), O_RDONLY | O_CLOEXEC);
        if (fd < 0) continue;
        ssize_t got = read(fd, have, sizeof(have) - 1);
        close(fd);
        if (got <= 0) continue;
        have[strcspn(have, "\n")] = 0;
        if (strcmp(have, name) != 0) continue;
        return open(("/dev/block/" + dm).c_str(), (write ? O_RDWR : O_RDONLY) | (direct ? O_DIRECT : 0) | O_CLOEXEC);
    }
    errno = ENODEV;
    return -1;
}

uint64_t block_size(int fd) {
    uint64_t size = 0;
    return ioctl(fd, BLKGETSIZE64, &size) == 0 ? size : 0;
}

bool pieces_of(int fd, uint64_t size, std::vector<Piece> *pieces, std::string *problem) {
    constexpr unsigned kBatch = 256;
    const size_t bytes = sizeof(fiemap) + kBatch * sizeof(fiemap_extent);
    std::unique_ptr<uint64_t[]> memory(new uint64_t[(bytes + 7) / 8]);
    auto *map = reinterpret_cast<fiemap *>(memory.get());
    pieces->clear();
    uint64_t at = 0;
    while (at < size) {
        memset(map, 0, bytes);
        map->fm_start = at;
        map->fm_length = size - at;
        map->fm_flags = FIEMAP_FLAG_SYNC;
        map->fm_extent_count = kBatch;
        if (ioctl(fd, FS_IOC_FIEMAP, map) != 0) {
            *problem = std::string("FIEMAP: ") + strerror(errno);
            return false;
        }
        if (map->fm_mapped_extents == 0) {
            *problem = "a hole at " + std::to_string(at);
            return false;
        }
        for (unsigned i = 0; i < map->fm_mapped_extents && at < size; i++) {
            const fiemap_extent &one = map->fm_extents[i];
            // any other flag: not written yet, not on the device as it is, or shared with something else
            if (one.fe_logical != at || one.fe_length == 0 || (one.fe_flags & ~(FIEMAP_EXTENT_LAST | FIEMAP_EXTENT_MERGED))) {
                char text[96];
                snprintf(text, sizeof(text), "extent at %llu, wanted %llu, flags 0x%x", (unsigned long long)one.fe_logical,
                         (unsigned long long)at, one.fe_flags);
                *problem = text;
                return false;
            }
            uint64_t length = std::min<uint64_t>(one.fe_length, size - at);
            if (!pieces->empty() && pieces->back().at + pieces->back().size == one.fe_physical)
                pieces->back().size += length;
            else
                pieces->push_back({at, one.fe_physical, length});
            at += length;
        }
    }
    return true;
}

uint64_t space(const std::string &folder) {
    struct statvfs info;
    return statvfs(folder.c_str(), &info) == 0 ? static_cast<uint64_t>(info.f_bavail) * info.f_frsize : 0;
}

static bool marker(const char *what, const char *sum, const char *bytes) {
    pid_t child = fork();
    if (child == 0) {
        execl("/system/bin/sh", "sh", "/vendor/bin/q20-boot.sh", "marker", what, sum, bytes, nullptr);
        _exit(127);
    }
    int state = 0;
    if (child < 0) return false;
    while (waitpid(child, &state, 0) < 0)
        if (errno != EINTR) return false;
    return WIFEXITED(state) && WEXITSTATUS(state) == 0;
}

bool ask_bb10(const std::string &sum, size_t bytes) { return marker("update", sum.c_str(), std::to_string(bytes).c_str()); }

// "marker check" clears an update request, as at every start of Android
bool unask_bb10() { return marker("check", nullptr, nullptr); }

void log(const std::string &line) { __android_log_write(ANDROID_LOG_INFO, "q20-update", line.c_str()); }

}  // namespace platform
