// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
//
// platform.h for the host tests (test_update.py): the phone is the folder $Q20_HOST.
//   data/                  the folder of the update
//   emmc/<name>.img        the devices, ordinary files
//   layout                 where the stage lies in userdata.img: "<offset in userdata.img> <bytes>" a line, taken in turn
//                          until the stage is placed. pieces_of() copies the stage there, as if it had been written there
//   layout.next            taken instead from the second look on: a file that moved
//   space                  what space() answers; without it 1 GiB
//   rot                    "<offset in userdata.img>": one bit is changed there after the copy
//   ask                    a program for ask_bb10 and unask_bb10: update <sum> <bytes>, or check
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>

#include "../platform.h"

namespace platform {

static std::string phone(const std::string &name) { return std::string(getenv("Q20_HOST")) + "/" + name; }

std::string folder() { return phone("data"); }

int open_block(const char *name, bool write, bool direct) {
    // the program reads whole pages where it says so; an ordinary file takes anything
    (void)direct;
    return open(phone(std::string("emmc/") + name + ".img").c_str(), (write ? O_RDWR : O_RDONLY) | O_CLOEXEC);
}

uint64_t block_size(int fd) {
    struct stat info;
    return fstat(fd, &info) == 0 ? info.st_size : 0;
}

bool pieces_of(int fd, uint64_t size, std::vector<Piece> *pieces, std::string *problem) {
    static int looks;
    std::string layout = phone("layout");
    if (looks++ > 0 && access(phone("layout.next").c_str(), F_OK) == 0) layout = phone("layout.next");
    FILE *list = fopen(layout.c_str(), "r");
    FILE *data = fopen(phone("emmc/userdata.img").c_str(), "r+");
    if (!list || !data) abort();
    pieces->clear();
    uint64_t at = 0;
    unsigned long long where, bytes;
    std::vector<char> block;
    while (at < size && fscanf(list, "%llu %llu", &where, &bytes) == 2) {
        uint64_t length = std::min<uint64_t>(bytes, size - at);
        block.resize(length);
        if (pread(fd, block.data(), length, at) != static_cast<ssize_t>(length)) abort();
        if (fseeko(data, where, SEEK_SET) != 0 || fwrite(block.data(), 1, length, data) != length) abort();
        pieces->push_back({at, where, length});
        at += length;
    }
    fclose(list);
    FILE *rot = fopen(phone("rot").c_str(), "r");
    if (rot && fscanf(rot, "%llu", &where) == 1) {
        fflush(data);
        fseeko(data, where, SEEK_SET);
        int byte = fgetc(data);
        fseeko(data, where, SEEK_SET);
        fputc(byte ^ 1, data);
    }
    if (rot) fclose(rot);
    fclose(data);
    if (at < size) *problem = "a hole at " + std::to_string(at);
    return at >= size;
}

uint64_t space(const std::string &) {
    unsigned long long bytes = 1ull << 30;
    if (FILE *file = fopen(phone("space").c_str(), "r")) {
        if (fscanf(file, "%llu", &bytes) != 1) abort();
        fclose(file);
    }
    return bytes;
}

bool ask_bb10(const std::string &sum, size_t bytes) {
    return system((phone("ask") + " update " + sum + " " + std::to_string(bytes)).c_str()) == 0;
}

bool unask_bb10() { return system((phone("ask") + " check").c_str()) == 0; }

void log(const std::string &line) { fprintf(stderr, "%s\n", line.c_str()); }

}  // namespace platform
