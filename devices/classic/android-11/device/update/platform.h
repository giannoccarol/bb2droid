// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
//
// What q20-update asks of the phone. platform.cpp answers on the phone, hosttest/platform_host.cpp on a computer, with
// ordinary files in the place of the device-mapper devices.
#pragma once

#include <stdint.h>

#include <string>
#include <vector>

// A part of the stage file and where it lies in BB10's userdata.img (all in bytes)
struct Piece {
    uint64_t stage, at, size;
};

namespace platform {

// The folder of the update (init.classic.rc makes it): root's files; the app's are in its folder app/
std::string folder();

// The block device q20-emmc-init made of BB10's file <name>.img: system, vendor, userdata or marker. direct = past the
// page cache, for reading what is really stored. -1 when there is none (Android on the card)
int open_block(const char *name, bool write, bool direct);

// Its size in bytes, 0 when that cannot be told
uint64_t block_size(int fd);

// Where the file lies on the device of /data, in order and without a gap. false (with the reason) when a part of it has
// no place yet or one that cannot be read as it is
bool pieces_of(int fd, uint64_t size, std::vector<Piece> *pieces, std::string *problem);

// Bytes an ordinary file of the folder may still take
uint64_t space(const std::string &folder);

// q20-boot.sh, which knows the marker key: the request for BB10 (update <sum of the plan> <its bytes>), or no request
bool ask_bb10(const std::string &sum, size_t bytes);
bool unask_bb10();

void log(const std::string &line);

}  // namespace platform
