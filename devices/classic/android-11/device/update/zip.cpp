// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
#include "zip.h"

#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include <zlib.h>

#include <algorithm>
#include <vector>

namespace {

constexpr size_t kEnd = 22;                     // the end record without its comment
constexpr size_t kHead = 30;                    // an entry's own header, without the name
constexpr size_t kLine = 46;                    // an entry of the directory, without the name
constexpr size_t kMaxDirectory = 1 << 20;
constexpr size_t kMaxEntries = 1000;            // installer/lib/package.py takes no more either
constexpr size_t kInput = 256 << 10;

uint32_t le16(const uint8_t *p) { return p[0] | p[1] << 8; }
uint32_t le32(const uint8_t *p) { return le16(p) | le16(p + 2) << 16; }

}  // namespace

Zip::~Zip() {
    if (fd_ >= 0) close(fd_);
}

bool Zip::refuse(const std::string &why) {
    problem_ = why;
    return false;
}

bool Zip::at(uint64_t offset, void *data, size_t size) {
    auto *p = static_cast<uint8_t *>(data);
    while (size > 0) {
        ssize_t got = pread(fd_, p, size, static_cast<off_t>(offset));
        if (got < 0 && errno == EINTR) continue;
        if (got <= 0) return false;
        p += got;
        offset += got;
        size -= got;
    }
    return true;
}

bool Zip::open(const std::string &path) {
    fd_ = ::open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd_ < 0) return refuse(std::string("open: ") + strerror(errno));
    struct stat info;
    if (fstat(fd_, &info) != 0 || !S_ISREG(info.st_mode)) return refuse("not a file");
    uint64_t size = info.st_size;
    if (size < kEnd) return refuse("not a zip");

    // the end record is the last thing in the file, but for a comment that says how long it is
    std::vector<uint8_t> tail(std::min<uint64_t>(size, kEnd + 0xffff));
    if (!at(size - tail.size(), tail.data(), tail.size())) return refuse("not readable");
    size_t i = tail.size() - kEnd;
    while (le32(&tail[i]) != 0x06054b50 || le16(&tail[i + 20]) != tail.size() - kEnd - i) {
        if (i == 0) return refuse("not a zip, or one that is cut short");
        i--;
    }
    const uint8_t *end = &tail[i];
    uint64_t end_at = size - tail.size() + i;
    size_t entries = le16(end + 10);
    uint64_t bytes = le32(end + 12);
    directory_at_ = le32(end + 16);
    if (le16(end + 4) != 0 || le16(end + 6) != 0 || le16(end + 8) != entries) return refuse("a zip in several parts");
    if (entries == 0 || entries > kMaxEntries || bytes > kMaxDirectory || directory_at_ + bytes > end_at)
        return refuse("a zip of another kind");
    std::string data(bytes, 0);
    if (!at(directory_at_, &data[0], bytes)) return refuse("not readable");
    return directory(data, entries);
}

bool Zip::directory(const std::string &data, size_t entries) {
    auto *p = reinterpret_cast<const uint8_t *>(data.data());
    size_t left = data.size();
    for (size_t i = 0; i < entries; i++) {
        if (left < kLine || le32(p) != 0x02014b50) return refuse("a damaged directory");
        size_t name = le16(p + 28), all = kLine + name + le16(p + 30) + le16(p + 32);
        if (left < all) return refuse("a damaged directory");
        Entry entry;
        entry.name.assign(reinterpret_cast<const char *>(p + kLine), name);
        entry.method = le16(p + 10);
        entry.packed = le32(p + 20);
        entry.size = le32(p + 24);
        entry.header = le32(p + 42);
        if (le16(p + 8) & 1 || (entry.method != 0 && entry.method != 8)) return refuse("an entry of another kind");
        // 0xffffffff: the real number is in a zip64 field
        if (entry.packed == 0xffffffff || entry.size == 0xffffffff || entry.header >= directory_at_)
            return refuse("an entry of another kind");
        size_t slash = entry.name.find('/');
        if (slash == std::string::npos || slash == 0 || entry.name.find('\0') != std::string::npos)
            return refuse("an entry that is not in the release's folder");
        if (i == 0) top_ = entry.name.substr(0, slash + 1);
        if (entry.name.compare(0, top_.size(), top_) != 0) return refuse("more than one folder");
        if (!entries_.emplace(entry.name, entry).second) return refuse("two entries of one name");
        p += all;
        left -= all;
    }
    return left == 0 || refuse("a damaged directory");
}

const Zip::Entry *Zip::find(const std::string &name) const {
    auto found = entries_.find(top_ + name);
    return found == entries_.end() ? nullptr : &found->second;
}

bool Zip::read(const Entry &entry, size_t block, const Sink &sink) {
    problem_.clear();
    uint8_t head[kHead];
    if (!at(entry.header, head, kHead) || le32(head) != 0x04034b50) return refuse("a damaged entry");
    std::string name(le16(head + 26), 0);
    if (!at(entry.header + kHead, &name[0], name.size()) || name != entry.name) return refuse("a damaged entry");
    uint64_t from = entry.header + kHead + name.size() + le16(head + 28);
    if (from + entry.packed > directory_at_) return refuse("a damaged entry");

    std::vector<uint8_t> in(kInput), out(block);
    uint64_t left = entry.packed, made = 0;
    if (entry.method == 0) {
        if (entry.packed != entry.size) return refuse("a damaged entry");
        for (; left > 0; left -= std::min<uint64_t>(left, block)) {
            size_t n = std::min<uint64_t>(left, block);
            if (!at(from + made, out.data(), n)) return refuse("not readable");
            if (!sink(out.data(), n)) return false;
            made += n;
        }
        return true;
    }

    z_stream z;
    memset(&z, 0, sizeof(z));
    if (inflateInit2(&z, -MAX_WBITS) != Z_OK) return refuse("no memory");
    struct End {
        z_stream *z;
        ~End() { inflateEnd(z); }
    } end{&z};
    z.next_out = out.data();
    z.avail_out = block;
    int state = Z_OK;
    while (state != Z_STREAM_END) {
        if (z.avail_in == 0 && left > 0) {
            size_t n = std::min<uint64_t>(left, in.size());
            if (!at(from, in.data(), n)) return refuse("not readable");
            from += n;
            left -= n;
            z.next_in = in.data();
            z.avail_in = n;
        }
        state = inflate(&z, Z_NO_FLUSH);
        // Z_BUF_ERROR here: nothing more to read and the data does not end
        if (state != Z_OK && state != Z_STREAM_END) return refuse("damaged data");
        size_t n = block - z.avail_out;
        if (made + n > entry.size) return refuse("damaged data");
        if (n > 0 && (z.avail_out == 0 || state == Z_STREAM_END)) {
            if (!sink(out.data(), n)) return false;
            made += n;
            z.next_out = out.data();
            z.avail_out = block;
        }
    }
    return (made == entry.size && left == 0 && z.avail_in == 0) || refuse("damaged data");
}
