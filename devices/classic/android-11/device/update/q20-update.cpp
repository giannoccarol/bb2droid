// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
//
// q20-update: an update of Android, prepared from within Android (fork; docs/update-from-android.md).
//
//   q20-update serve      does what the updater app asks for in app/request, one line "<number> <what>":
//                           prepare <SHA-256 of this system's platform certificate>
//                                      compares the release zip app/package.zip with the running system and puts what
//                                      changes into the stage. Nothing outside this folder is touched
//                           install    asks BB10 for the update: the plan into marker.img, then the request
//                           clear      gives up whatever is there
//   q20-update boot       at every start of Android: what became of an update BB10 was asked for
//   q20-update confirm    this start went fine: the way back is not needed any more
//
// Android cannot replace the system it runs from. BB10 can, and every start of the phone goes through it. The two share
// no file system, but Android's /data is one file of BB10's, userdata.img, and Linux can say where in it a file of /data
// lies (FIEMAP). So the stage is one file of /data that holds the parts of the new images that differ from the old ones,
// the same parts of the old images, for the way back, and the small files BB10 needs; the plan says where all that lies
// in userdata.img and what goes where, with a SHA-256 of every part. bb10/emmc-update describes the plan and reads it.
//
// The folder (platform::folder(), made by init.classic.rc) belongs to root; only app/ in it belongs to the app:
//   status      what the app shows, "<word> <value>" a line; written here only
//   stage.img   the stage          plan      the plan for BB10          lock
//   app/        package.zip, request, stop (the app does not want to go on)
// status: state none      nothing is there
//               working   being prepared: step compare|check <MiB done> <MiB in all>
//               ready     prepared. note refused: BB10 was asked and did not put it in place
//               asked     the next start of BB10 puts it in place
//               installed in place, this start is the first one or not confirmed yet
//               done      in place and started fine
//               undone    BB10 put the old release back
//               failed    why <word>
//         from, to, flavour, request <the number of the last request taken>, need <MiB> (why space)
// why: package (not a release Android can install), device, flavour, cert, same (it is installed already), size (images
//   of another size), damaged, space, read, write, scattered (/data has no room in one piece), stopped, have (BB10 did not
//   say which release is installed), old (the installed release's BB10 side cannot do it), trial (the last update is not
//   confirmed yet), nothing (install without a prepared update), moved, marker
#include <errno.h>
#include <fcntl.h>
#include <openssl/sha.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include <algorithm>
#include <memory>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include "platform.h"
#include "zip.h"

static_assert(sizeof(off_t) == 8, "build with _FILE_OFFSET_BITS=64: the devices are larger than 2 GiB");

namespace {

constexpr size_t kPage = 4096;       // the unit of the comparison and of the stage
constexpr size_t kChunk = 1 << 20;   // the longest run of a plan
constexpr size_t kSector = 512;
// what bb10/emmc-update takes
constexpr size_t kMaxRuns = 4096, kMaxPieces = 4096, kMaxFiles = 32, kMaxName = 47;
constexpr uint64_t kMaxFile = 16 << 20;
// marker.img: BB10's line about the installed release, and the plan
constexpr size_t kMarker = 1 << 20, kHaveAt = 3 * kSector, kPlanAt = 64 * kSector, kMaxPlan = kMarker - kPlanAt;
constexpr size_t kUndoSpace = 1 << 20;     // kept in the stage for the plan of the way back
constexpr size_t kGap = 8 * kPage;         // a shorter unchanged stretch between two changes goes along with them
constexpr uint64_t kSpare = 128 << 20;     // stays free for Android
constexpr uint64_t kMiB = 1 << 20;
const char *const kImage[2] = {"system", "vendor"};
const char kList[] = "android-update.txt", kUndo[] = "undo.plan";

std::string format(const char *how, ...) __attribute__((format(printf, 1, 2)));
std::string format(const char *how, ...) {
    char line[512];
    va_list args;
    va_start(args, how);
    vsnprintf(line, sizeof(line), how, args);
    va_end(args);
    return line;
}

class Sha {
  public:
    Sha() { SHA256_Init(&state_); }
    void add(const void *data, size_t size) { SHA256_Update(&state_, data, size); }
    std::string hex() {
        unsigned char sum[SHA256_DIGEST_LENGTH];
        SHA256_Final(sum, &state_);
        std::string text;
        for (unsigned char c : sum) text += format("%02x", c);
        return text;
    }
    static std::string of(const std::string &data) {
        Sha sha;
        sha.add(data.data(), data.size());
        return sha.hex();
    }

  private:
    SHA256_CTX state_;
};

class Fd {
  public:
    explicit Fd(int fd = -1) : fd_(fd) {}
    ~Fd() { reset(-1); }
    Fd(const Fd &) = delete;
    Fd &operator=(const Fd &) = delete;
    void reset(int fd) {
        if (fd_ >= 0) close(fd_);
        fd_ = fd;
    }
    int get() const { return fd_; }
    bool ok() const { return fd_ >= 0; }

  private:
    int fd_;
};

bool read_at(int fd, void *data, size_t size, uint64_t at) {
    auto *p = static_cast<uint8_t *>(data);
    while (size > 0) {
        ssize_t got = pread(fd, p, size, static_cast<off_t>(at));
        if (got < 0 && errno == EINTR) continue;
        if (got <= 0) return false;
        p += got;
        at += got;
        size -= got;
    }
    return true;
}

bool write_at(int fd, const void *data, size_t size, uint64_t at) {
    auto *p = static_cast<const uint8_t *>(data);
    while (size > 0) {
        ssize_t put = pwrite(fd, p, size, static_cast<off_t>(at));
        if (put < 0 && errno == EINTR) continue;
        if (put <= 0) return false;
        p += put;
        at += put;
        size -= put;
    }
    return true;
}

std::string path_of(const char *name) { return platform::folder() + "/" + name; }

bool read_file(const std::string &path, size_t most, std::string *text) {
    Fd file(open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW));
    struct stat info;
    if (!file.ok() || fstat(file.get(), &info) != 0 || !S_ISREG(info.st_mode) ||
        static_cast<uint64_t>(info.st_size) > most)
        return false;
    text->resize(info.st_size);
    return read_at(file.get(), &(*text)[0], text->size(), 0);
}

void sync_folder() {
    Fd folder(open(platform::folder().c_str(), O_RDONLY | O_CLOEXEC | O_DIRECTORY));
    if (folder.ok()) fsync(folder.get());
}

// A file of root's in the folder, whole or not at all. durable: it is there after a power loss
bool write_file(const char *name, const std::string &text, mode_t mode, bool durable) {
    std::string path = path_of(name), fresh = path + ".new";
    unlink(fresh.c_str());
    Fd file(open(fresh.c_str(), O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600));
    if (!file.ok() || !write_at(file.get(), text.data(), text.size(), 0) || fchmod(file.get(), mode) != 0 ||
        (durable && fsync(file.get()) != 0) || rename(fresh.c_str(), path.c_str()) != 0) {
        platform::log(format("%s: %s", name, strerror(errno)));
        return false;
    }
    if (durable) sync_folder();
    return true;
}

std::vector<std::string> split(const std::string &text, char by) {
    std::vector<std::string> parts;
    size_t from = 0;
    for (size_t to; (to = text.find(by, from)) != std::string::npos; from = to + 1)
        parts.push_back(text.substr(from, to - from));
    parts.push_back(text.substr(from));
    return parts;
}

// Decimal, no sign, no leading zero, below 10 TB
bool number(const std::string &word, uint64_t *value) {
    if (word.empty() || word.size() > 13 || (word[0] == '0' && word.size() > 1) ||
        word.find_first_not_of("0123456789") != std::string::npos)
        return false;
    *value = strtoull(word.c_str(), nullptr, 10);
    return true;
}

bool is_sum(const std::string &word) {
    return word.size() == 64 && word.find_first_not_of("0123456789abcdef") == std::string::npos;
}

// A word that can stand in a plan as a name or a release: never a path
bool is_name(const std::string &word) {
    return !word.empty() && word.size() <= kMaxName && word[0] != '.' &&
           word.find_first_not_of("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-") == std::string::npos;
}

// ---- what the app sees ----

struct Status {
    std::string state = "none", from, to, flavour, why, step, note, request;
    uint64_t done = 0, total = 0, need = 0;
};
Status now;

bool save_status(bool durable = true) {
    std::string text = "state " + now.state + "\n";
    auto line = [&text](const char *word, const std::string &value) {
        if (!value.empty()) text += std::string(word) + " " + value + "\n";
    };
    line("from", now.from);
    line("to", now.to);
    line("flavour", now.flavour);
    line("why", now.why);
    line("note", now.note);
    line("request", now.request);
    if (!now.step.empty())
        line("step", format("%s %llu %llu", now.step.c_str(), static_cast<unsigned long long>(now.done / kMiB),
                            static_cast<unsigned long long>(now.total / kMiB)));
    if (now.need) line("need", std::to_string(now.need));
    return write_file("status", text, 0644, durable);
}

void load_status() {
    now = Status();
    std::string text;
    if (!read_file(path_of("status"), 4096, &text)) return;
    for (const std::string &line : split(text, '\n')) {
        size_t blank = line.find(' ');
        if (blank == std::string::npos) continue;
        std::string word = line.substr(0, blank), value = line.substr(blank + 1);
        if (word == "state") now.state = value;
        if (word == "from") now.from = value;
        if (word == "to") now.to = value;
        if (word == "flavour") now.flavour = value;
        if (word == "why") now.why = value;
        if (word == "note") now.note = value;
        if (word == "request") now.request = value;
    }
}

bool fail(const char *why, const std::string &detail = "") {
    now.why = why;
    platform::log(std::string("failed: ") + why + (detail.empty() ? "" : ", " + detail));
    return false;
}

// One step further. The file is written now and then only: the app looks at it twice a second
bool advance(uint64_t bytes) {
    static time_t last;
    now.done += bytes;
    if (access(path_of("app/stop").c_str(), F_OK) == 0) return fail("stopped");
    time_t second = time(nullptr);
    if (second != last) {
        last = second;
        save_status(false);
    }
    return true;
}

void begin(const char *step, uint64_t total) {
    now.step = step;
    now.done = 0;
    now.total = total;
    save_status(false);
}

// ---- the installed release: sector 3 of marker.img, written by BB10 (installer/phone/emmc.sh, marker have) ----

struct Have {
    std::string release, flavour, last;
    bool update = false;
};

bool have(Have *here) {
    Fd marker(platform::open_block("marker", false, false));
    char sector[kSector + 1] = {};
    if (!marker.ok() || !read_at(marker.get(), sector, kSector, kHaveAt)) return false;
    std::vector<std::string> words = split(std::string(sector).substr(0, strcspn(sector, "\n")), ' ');
    if (words.size() < 2 || words[0] != "b2dhave" || words[1] != "v1") return false;
    for (const std::string &word : words) {
        size_t is = word.find('=');
        if (is == std::string::npos) continue;
        std::string name = word.substr(0, is), value = word.substr(is + 1);
        if (name == "release") here->release = value;
        if (name == "flavour") here->flavour = value;
        if (name == "last") here->last = value;
        if (name == "update") here->update = value == "1";
    }
    return is_name(here->release) && is_name(here->flavour);
}

// ---- the package ----

struct Listed {
    std::string name, path, sum;
    uint64_t size = 0;
};
struct Package {
    std::string release, flavour, cert;
    std::vector<Listed> images, files;
};

// android-update.txt (tools/release/package.py, update_list()): what the zip holds for Android
bool read_list(Zip &zip, Package *package) {
    const Zip::Entry *entry = zip.find(kList);
    if (!entry || entry->size > 1 << 16) return fail("package", std::string("no ") + kList);
    std::string text;
    if (!zip.read(*entry, 1 << 16, [&text](const uint8_t *data, size_t size) {
            text.append(reinterpret_cast<const char *>(data), size);
            return true;
        }))
        return fail("damaged", zip.problem());
    std::vector<std::string> lines = split(text, '\n');
    auto bad = [](size_t i) { return fail("package", format("line %zu of %s", i + 1, kList)); };
    if (lines.size() < 6 || !lines.back().empty()) return bad(0);
    lines.pop_back();
    if (lines[0] != "BB2DROID-PACKAGE 1") return bad(0);
    std::string device;
    for (size_t i = 1; i + 1 < lines.size(); i++) {
        std::vector<std::string> word = split(lines[i], ' ');
        Listed one;
        if (word[0] == "release" && word.size() == 3 && is_name(word[1]) && is_name(word[2])) {
            package->release = word[1];
            package->flavour = word[2];
        } else if (word[0] == "device" && word.size() == 2) {
            device = word[1];
        } else if (word[0] == "cert" && word.size() == 2 && is_sum(word[1])) {
            package->cert = word[1];
        } else if ((word[0] == "image" || word[0] == "file") && word.size() == 5 && is_name(word[1]) &&
                   number(word[3], &one.size) && one.size > 0 && is_sum(word[4])) {
            one.name = word[1];
            one.path = word[2];
            one.sum = word[4];
            const Zip::Entry *in = zip.find(one.path);
            if (!in || in->size != one.size) return bad(i);
            if (word[0] == "image") {
                if (package->images.size() == 2 || one.name != kImage[package->images.size()] || one.size % kPage)
                    return bad(i);
                package->images.push_back(one);
            } else {
                // one place is kept for the plan of the way back
                if (one.size > kMaxFile || package->files.size() + 1 == kMaxFiles || one.name == kUndo) return bad(i);
                for (const Listed &other : package->files)
                    if (other.name == one.name) return bad(i);
                package->files.push_back(one);
            }
        } else {
            return bad(i);
        }
    }
    if (lines.back() != format("end %zu", lines.size() - 1) || package->release.empty() || package->cert.empty() ||
        package->images.size() != 2 || package->files.empty())
        return bad(lines.size() - 1);
    if (device != "classic") return fail("device", device);
    return true;
}

// ---- the stage ----

struct Run {
    int image;
    uint64_t at, stage;
    size_t size;
    std::string sum;
};
struct Small {
    std::string name, sum;
    uint64_t size, stage;
};

class Stage {
  public:
    bool create() {
        unlink(path_of("stage.img").c_str());
        file_.reset(open(path_of("stage.img").c_str(), O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600));
        if (!file_.ok()) return fail("write", strerror(errno));
        uint64_t space = platform::space(platform::folder());
        room_ = space > kSpare ? space - kSpare : 0;
        return true;
    }

    // At the next page. Without room for it the stage is given up, and from then on only counted: the comparison goes on,
    // so that the app can say how much is needed
    bool put(const void *data, size_t size, uint64_t *where) {
        static const uint8_t zero[kPage] = {};
        size_t rest = (kPage - size % kPage) % kPage;
        *where = end_;
        if (!full_ && end_ + size + rest > room_) {
            full_ = true;
            if (ftruncate(file_.get(), 0) != 0) return fail("write", strerror(errno));
        }
        if (!full_) {
            if (!write_at(file_.get(), data, size, end_) || !write_at(file_.get(), zero, rest, end_ + size))
                return fail("write", strerror(errno));
            // not everything at the end: the progress would stand still
            if (end_ - synced_ > 32 * kMiB) {
                if (fdatasync(file_.get()) != 0) return fail("write", strerror(errno));
                synced_ = end_;
            }
        }
        end_ += size + rest;
        return true;
    }

    bool full() const { return full_; }
    uint64_t missing() const { return end_ > room_ ? end_ - room_ : 0; }
    uint64_t size() const { return end_; }
    bool put_again(const std::string &text, uint64_t where) {
        return write_at(file_.get(), text.data(), text.size(), where) || fail("write", strerror(errno));
    }

    // Everything on the storage, and where it lies
    bool settle(std::vector<Piece> *pieces) {
        std::string problem;
        if (fsync(file_.get()) != 0) return fail("write", strerror(errno));
        if (!platform::pieces_of(file_.get(), end_, pieces, &problem)) return fail("scattered", problem);
        if (pieces->size() > kMaxPieces) return fail("scattered", format("%zu pieces", pieces->size()));
        return true;
    }

  private:
    Fd file_;
    uint64_t end_ = 0, synced_ = 0, room_ = 0;
    bool full_ = false;
};

std::string piece_lines(const std::vector<Piece> &pieces) {
    std::string text;
    for (const Piece &piece : pieces)
        text += format("piece %llu %llu %llu\n", static_cast<unsigned long long>(piece.stage),
                       static_cast<unsigned long long>(piece.at), static_cast<unsigned long long>(piece.size));
    return text;
}

struct Side {
    std::string release, flavour, sums[2];
    std::vector<Run> runs;
};

std::string plan_text(const std::string &from, const Side &side, const Package &package, uint64_t stage,
                      const std::vector<Piece> &pieces, const std::vector<Small> &files) {
    std::string text = "BB2DROID-UPDATE 1\nfrom " + from + "\nto " + side.release + " " + side.flavour +
                       format("\nstage %llu\n", static_cast<unsigned long long>(stage)) + piece_lines(pieces);
    for (int i = 0; i < 2; i++)
        text += format("image %s %llu %s\n", kImage[i], static_cast<unsigned long long>(package.images[i].size),
                       side.sums[i].c_str());
    for (const Run &run : side.runs)
        text += format("run %s %llu %zu %llu %s\n", kImage[run.image], static_cast<unsigned long long>(run.at), run.size,
                       static_cast<unsigned long long>(run.stage), run.sum.c_str());
    for (const Small &file : files)
        text += format("file %s %llu %llu %s\n", file.name.c_str(), static_cast<unsigned long long>(file.size),
                       static_cast<unsigned long long>(file.stage), file.sum.c_str());
    return text + format("end %zu\n", static_cast<size_t>(std::count(text.begin(), text.end(), '\n')));
}

// The parts of a chunk that differ, as [from, to) in bytes: whole pages, joined over short gaps, and no more than `most`
// of them (the shortest gaps are given up first)
std::vector<std::pair<size_t, size_t>> changes(const uint8_t *fresh, const uint8_t *old, size_t size, size_t most) {
    std::vector<std::pair<size_t, size_t>> parts;
    if (memcmp(fresh, old, size) == 0) return parts;
    for (size_t at = 0; at < size; at += kPage) {
        if (memcmp(fresh + at, old + at, kPage) == 0) continue;
        if (!parts.empty() && at - parts.back().second <= kGap)
            parts.back().second = at + kPage;
        else
            parts.emplace_back(at, at + kPage);
    }
    while (parts.size() > most) {
        size_t best = 1;
        for (size_t i = 2; i < parts.size(); i++)
            if (parts[i].first - parts[i - 1].second < parts[best].first - parts[best - 1].second) best = i;
        parts[best - 1].second = parts[best].second;
        parts.erase(parts.begin() + best);
    }
    return parts;
}

// Reads an image device from its start, a chunk ahead of whoever asks for them, and sums it. The phone has two cores: this
// is the work of one, the other unpacks and sums the new image meanwhile
class Ahead {
  public:
    Ahead(int fd, uint64_t size) : fd_(fd), size_(size) { start(); }
    ~Ahead() {
        if (reader_.joinable()) reader_.join();
    }
    // The next chunk, good until the next call; nullptr when it cannot be read
    const uint8_t *next() {
        reader_.join();
        if (!read_) return nullptr;
        const uint8_t *data = buffer_[turn_].data();
        turn_ = 1 - turn_;
        start();
        return data;
    }
    // Once every chunk has been asked for
    std::string sum() {
        reader_.join();
        return sum_.hex();
    }

  private:
    void start() {
        size_t size = std::min<uint64_t>(kChunk, size_ - at_);
        reader_ = std::thread([this, size] {
            read_ = read_at(fd_, buffer_[turn_].data(), size, at_);
            if (read_) sum_.add(buffer_[turn_].data(), size);
            at_ += size;
        });
    }

    int fd_;
    uint64_t size_, at_ = 0;
    std::vector<uint8_t> buffer_[2] = {std::vector<uint8_t>(kChunk), std::vector<uint8_t>(kChunk)};
    int turn_ = 0;
    bool read_ = false;
    Sha sum_;
    std::thread reader_;
};

// Both images: every chunk of the new one, unpacked from the zip, against the running system's. The parts that differ go
// into the stage, the new one and then the old one
bool compare_images(Zip &zip, const Package &package, Stage *stage, Side *fresh_side, Side *old_side) {
    size_t chunks = 0;
    uint64_t total = 0;
    for (const Listed &image : package.images) {
        chunks += (image.size + kChunk - 1) / kChunk;
        total += image.size;
    }
    size_t most = std::max<size_t>(1, kMaxRuns / chunks);
    if (chunks > kMaxRuns) return fail("size");
    begin("compare", total);
    for (int i = 0; i < 2; i++) {
        const Listed &image = package.images[i];
        Fd device(platform::open_block(kImage[i], false, false));
        if (!device.ok()) return fail("read", kImage[i]);
        // BB10 writes into the file as it is: it can get no longer
        if (platform::block_size(device.get()) != image.size) return fail("size", kImage[i]);
        Sha fresh_sum;
        Ahead running(device.get(), image.size);
        uint64_t at = 0;
        bool done = zip.read(*zip.find(image.path), kChunk, [&](const uint8_t *fresh, size_t size) {
            fresh_sum.add(fresh, size);
            const uint8_t *old = running.next();
            if (!old) return fail("read", kImage[i]);
            for (const auto &part : changes(fresh, old, size, most)) {
                const uint8_t *data[2] = {fresh + part.first, old + part.first};
                Side *side[2] = {fresh_side, old_side};
                for (int k = 0; k < 2; k++) {
                    Run run{i, at + part.first, 0, part.second - part.first, ""};
                    Sha sum;
                    sum.add(data[k], run.size);
                    run.sum = sum.hex();
                    if (!stage->put(data[k], run.size, &run.stage)) return false;
                    side[k]->runs.push_back(run);
                }
            }
            at += size;
            return advance(size);
        });
        if (!done) return zip.problem().empty() ? false : fail("damaged", zip.problem());
        fresh_side->sums[i] = fresh_sum.hex();
        old_side->sums[i] = running.sum();
        if (fresh_side->sums[i] != image.sum) return fail("damaged", image.path);
    }
    return true;
}

bool add_files(Zip &zip, const Package &package, Stage *stage, std::vector<Small> *files) {
    for (const Listed &file : package.files) {
        std::string data;
        if (!zip.read(*zip.find(file.path), 1 << 16, [&data](const uint8_t *part, size_t size) {
                data.append(reinterpret_cast<const char *>(part), size);
                return true;
            }))
            return fail("damaged", zip.problem());
        Small small{file.name, Sha::of(data), data.size(), 0};
        if (small.sum != file.sum) return fail("damaged", file.path);
        if (!stage->put(data.data(), data.size(), &small.stage)) return false;
        files->push_back(small);
    }
    return true;
}

// Every part once more, read as BB10 will read it: from the device of /data, past the page cache, at the places the plan
// names
bool check_stage(const std::vector<Piece> &pieces, uint64_t stage, const Side &fresh, const Side &old,
                 const std::vector<Small> &files) {
    struct Part {
        uint64_t stage, size;
        const std::string *sum;
    };
    std::vector<Part> parts;
    for (const Side *side : {&fresh, &old})
        for (const Run &run : side->runs) parts.push_back({run.stage, run.size, &run.sum});
    for (const Small &file : files) parts.push_back({file.stage, file.size, &file.sum});
    std::sort(parts.begin(), parts.end(), [](const Part &a, const Part &b) { return a.stage < b.stage; });

    Fd device(platform::open_block("userdata", false, true));
    void *memory = nullptr;
    if (!device.ok() || posix_memalign(&memory, kPage, kChunk) != 0) return fail("read", "userdata");
    std::unique_ptr<void, decltype(&free)> buffer(memory, free);
    begin("check", stage);
    auto piece = pieces.begin();
    for (const Part &part : parts) {
        Sha sum;
        for (uint64_t at = part.stage, left = part.size; left > 0;) {
            while (at >= piece->stage + piece->size) ++piece;
            // whole pages, as the device wants them: what follows a file up to the next page is zero
            uint64_t size = std::min<uint64_t>({kChunk, piece->stage + piece->size - at, (left + kPage - 1) / kPage * kPage});
            if (!read_at(device.get(), memory, size, piece->at + (at - piece->stage))) return fail("read", "userdata");
            uint64_t use = std::min(size, left);
            sum.add(memory, use);
            at += size;
            left -= use;
            if (!advance(size)) return false;
        }
        if (sum.hex() != *part.sum) return fail("read", format("the stage at %llu", (unsigned long long)part.stage));
    }
    return true;
}

// ---- the requests ----

void drop_stage() {
    unlink(path_of("stage.img").c_str());
    unlink(path_of("plan").c_str());
    sync_folder();
}

void drop_package() { unlink(path_of("app/package.zip").c_str()); }

// It failed because of the package itself: the same file cannot do better another time
bool useless_package() {
    for (const char *why : {"package", "device", "flavour", "cert", "same", "size", "damaged"})
        if (now.why == why) return true;
    return false;
}

bool prepare(const std::string &cert) {
    Have here;
    if (!have(&here)) return fail("have");
    if (!here.update) return fail("old");
    now.from = here.release;
    Zip zip;
    Package package;
    if (!zip.open(path_of("app/package.zip"))) return fail("package", zip.problem());
    if (!read_list(zip, &package)) return false;
    now.to = package.release;
    now.flavour = package.flavour;
    platform::log("Android " + here.release + " -> " + package.release + " " + package.flavour);
    if (package.flavour != here.flavour) return fail("flavour");
    // signed with other keys, Android would not take its own user data any more
    if (package.cert != cert) return fail("cert");
    if (package.release == here.release) return fail("same");

    Stage stage;
    Side fresh{package.release, package.flavour, {}, {}}, old{here.release, here.flavour, {}, {}};
    std::vector<Small> files;
    if (!stage.create() || !compare_images(zip, package, &stage, &fresh, &old) || !add_files(zip, package, &stage, &files))
        return false;
    // The plan of the way back lies in the stage as well, and names the stage's pieces: its place is taken before they are
    // known, and filled afterwards, which moves nothing
    uint64_t undo_at;
    if (!stage.put(std::string(kUndoSpace, 0).data(), kUndoSpace, &undo_at)) return false;
    if (stage.full()) {
        now.need = stage.missing() / kMiB + 1;
        return fail("space", format("%llu MiB more", (unsigned long long)now.need));
    }
    std::vector<Piece> pieces, again;
    if (!stage.settle(&pieces)) return false;
    std::string undo = plan_text(fresh.release, old, package, stage.size(), pieces, {});
    if (undo.size() >= kUndoSpace) return fail("scattered", "the plan is too long");
    if (!stage.put_again(undo, undo_at) || !stage.settle(&again)) return false;
    if (piece_lines(pieces) != piece_lines(again)) return fail("moved");
    files.push_back({kUndo, Sha::of(undo), undo.size(), undo_at});
    std::string plan = plan_text(old.release, fresh, package, stage.size(), pieces, files);
    if (plan.size() > kMaxPlan) return fail("scattered", "the plan is too long");
    if (!check_stage(pieces, stage.size(), fresh, old, files)) return false;
    if (!write_file("plan", plan, 0600, true)) return fail("write", "plan");
    platform::log(format("prepared: %zu parts, %zu pieces, %llu MiB", fresh.runs.size(), pieces.size(),
                         (unsigned long long)(stage.size() / kMiB)));
    return true;
}

// The stage lies where the plan says
bool in_place(const std::string &plan) {
    Fd stage(open(path_of("stage.img").c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW));
    struct stat info;
    std::vector<Piece> pieces;
    std::string problem;
    if (!stage.ok() || fstat(stage.get(), &info) != 0 || fsync(stage.get()) != 0 ||
        !platform::pieces_of(stage.get(), info.st_size, &pieces, &problem))
        return false;
    return plan.find(format("\nstage %llu\n", (unsigned long long)info.st_size) + piece_lines(pieces) + "image ") !=
           std::string::npos;
}

bool install() {
    Have here;
    std::string plan;
    if (now.state != "ready") return fail("nothing", now.state);
    if (!have(&here) || here.release != now.from) return fail("have");
    if (!read_file(path_of("plan"), kMaxPlan, &plan) || plan.empty()) return fail("nothing", "no plan");
    if (!in_place(plan)) return fail("moved");
    std::string padded = plan, read_back;
    padded.resize((plan.size() + kSector - 1) / kSector * kSector);
    read_back.resize(padded.size());
    Fd marker(platform::open_block("marker", true, false));
    if (!marker.ok() || !write_at(marker.get(), padded.data(), padded.size(), kPlanAt) || fsync(marker.get()) != 0 ||
        posix_fadvise(marker.get(), kPlanAt, padded.size(), POSIX_FADV_DONTNEED) != 0 ||
        !read_at(marker.get(), &read_back[0], read_back.size(), kPlanAt) || read_back != padded)
        return fail("marker", "the plan");
    if (!platform::ask_bb10(Sha::of(plan), plan.size())) return fail("marker", "the request");
    platform::log("BB10 is asked for Android " + now.to);
    return true;
}

bool serve() {
    std::string line, request = path_of("app/request");
    // without a request nothing happens: anyone can set the property that starts this program
    if (!read_file(request, 200, &line)) return false;
    unlink(request.c_str());
    std::vector<std::string> word = split(line.substr(0, line.find('\n')), ' ');
    uint64_t id;
    if (word.size() < 2 || !number(word[0], &id)) return false;
    load_status();
    std::string state = now.state;
    platform::log("request " + word[0] + " " + word[1] + ", state " + state);
    now.request = word[0];
    now.why.clear();
    now.note.clear();
    if (word[1] == "install" && word.size() == 2) {
        // whatever goes wrong here, the prepared update is still there
        if (install()) now.state = "asked";
        return save_status() && now.why.empty();
    }
    if ((state == "installed" && word[1] != "install") || (word[1] != "clear" && word[1] != "prepare")) {
        // BB10 may still need the stage: the way back
        fail("trial");
        save_status();
        return false;
    }
    if (state == "asked") platform::unask_bb10();
    now = Status();
    now.request = word[0];
    drop_stage();
    if (word[1] == "clear") {
        drop_package();
        return save_status();
    }
    now.state = "working";
    save_status();
    bool ready = word.size() == 3 && is_sum(word[2]) ? prepare(word[2]) : fail("cert");
    now.state = ready ? "ready" : "failed";
    now.step.clear();
    if (!ready) {
        drop_stage();
        if (useless_package()) drop_package();
    }
    return save_status() && ready;
}

bool boot() {
    load_status();
    Have here;
    std::string plan;
    if (now.state == "working") {
        // Android went down in the middle of it
        fail("stopped");
        now.state = "failed";
        drop_stage();
    } else if (now.state == "asked" || now.state == "installed") {
        bool known = have(&here);
        if (known && here.release == now.to && here.last == "ok") {
            now.state = "installed";
        } else if (known && here.release == now.from && here.last == "undone") {
            now.state = "undone";
            drop_stage();
            drop_package();
        } else if (known && here.release == now.from && read_file(path_of("plan"), kMaxPlan, &plan) && in_place(plan)) {
            now.state = "ready";
            now.note = "refused";
        } else {
            // the computer's installer was here meanwhile
            now = Status();
            drop_stage();
            drop_package();
        }
    } else {
        // a package whose preparation failed was kept for another try, but not for ever
        if (now.state == "failed") drop_package();
        return true;
    }
    now.step.clear();
    platform::log("start of Android: " + now.state);
    return save_status();
}

bool confirm() {
    load_status();
    if (now.state != "installed") return true;
    now.state = "done";
    drop_stage();
    drop_package();
    platform::log("Android " + now.to + " has started fine");
    return save_status();
}

}  // namespace

int main(int argc, char **argv) {
    std::string what = argc == 2 ? argv[1] : "";
    if (what != "serve" && what != "boot" && what != "confirm") {
        fprintf(stderr, "usage: q20-update serve|boot|confirm\n");
        return 64;
    }
    umask(077);
    Fd lock(open(path_of("lock").c_str(), O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0600));
    if (!lock.ok()) return 1;
    // serve is started by init, one at a time; the other two wait for its end, but not for a whole preparation
    for (int i = 0; flock(lock.get(), LOCK_EX | LOCK_NB) != 0; i++) {
        if (what == "serve" || i == 20) return 1;
        usleep(500 * 1000);
    }
    return (what == "serve" ? serve() : what == "boot" ? boot() : confirm()) ? 0 : 1;
}
