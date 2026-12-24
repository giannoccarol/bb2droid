// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
//
// Reads a release zip (tools/release/package.py): one top folder, entries stored or deflated, below 4 GiB.
// Anything else is refused. The caller compares what it reads with a SHA-256, so the CRC is not looked at.
#pragma once

#include <stdint.h>

#include <functional>
#include <map>
#include <string>

class Zip {
  public:
    struct Entry {
        std::string name;  // as in the zip, with the top folder
        int method;        // 0 stored, 8 deflated
        uint64_t packed, size, header;
    };
    // called with the data in blocks of the asked size, the last one shorter; false ends the reading
    using Sink = std::function<bool(const uint8_t *data, size_t size)>;

    Zip() = default;
    ~Zip();
    Zip(const Zip &) = delete;
    Zip &operator=(const Zip &) = delete;

    // false with the reason in problem()
    bool open(const std::string &path);
    // the entry of this name below the top folder, or nullptr
    const Entry *find(const std::string &name) const;
    bool read(const Entry &entry, size_t block, const Sink &sink);
    // empty when the sink ended the reading
    const std::string &problem() const { return problem_; }

  private:
    bool refuse(const std::string &why);
    bool directory(const std::string &data, size_t entries);
    bool at(uint64_t offset, void *data, size_t size);

    int fd_ = -1;
    uint64_t directory_at_ = 0;
    std::string top_, problem_;
    std::map<std::string, Entry> entries_;
};
