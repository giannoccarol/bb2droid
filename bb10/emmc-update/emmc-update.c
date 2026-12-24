/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */
/*
 * emmc-update: an update that Android has left in its own user data, put in place under BB10.
 * A BB10 (QNX armle-v7) command-line tool for the installation on the internal storage
 * (docs/update-from-android.md).
 *
 *   emmc-update [-l logfile] plan <bytes> <sum> <file>
 *                                                    the plan Android left in marker.img -> a new
 *                                                    file in the stage folder, if it has this sum
 *   emmc-update [-l logfile] show <plan>             read the plan and say what it holds
 *   emmc-update [-l logfile] check <plan>            read everything the plan needs and compare
 *                                                    its SHA-256; writes nothing
 *   emmc-update [-l logfile] extract <plan> <name> <file>
 *                                                    one of the plan's small files -> a new file
 *                                                    in the stage folder
 *   emmc-update [-l logfile] apply <plan>            the runs -> system.img and vendor.img, in
 *                                                    place; then both are read back as a whole
 *   emmc-update [-l logfile] verify <plan>           only that last comparison
 *   emmc-update [-l logfile] fill <bundle> <map> <file>
 *                                                    a boot bundle with this phone's eMMC map in
 *                                                    its empty slot -> a new file
 *
 * Android and BB10 share no file system: Linux cannot write QNX6, BB10 cannot read ext4. But
 * Android's /data is one file of BB10's, userdata.img, and where a file of /data lies in it is
 * known to Android (FIEMAP). So Android puts the changed pieces of the new system into one file,
 * the stage, and says in the plan where its bytes lie in userdata.img. This tool reads them there.
 * The plan itself is in marker.img from sector 64 on, and its sum in the marker of sector 2, which
 * the boot chooser checks with the marker key.
 *
 * What it writes to: system.img and vendor.img of /var/bb2droid/emmc (constant names, regular
 * files, in the file system's in-place mode, so that they stay on the sectors the kernel's map
 * names), and new files in /var/addons/bb2droid/stage. userdata.img and marker.img are only ever
 * read. No device node is opened. build.sh checks the imports and call sites of the linked image.
 *
 * The plan is text. Numbers are decimal bytes, sums are SHA-256 in lower case:
 *   BB2DROID-UPDATE 1
 *   from <release>
 *   to <release> <flavour>
 *   stage <bytes>
 *   piece <offset in the stage> <offset in userdata.img> <bytes>       in order, without a gap
 *   image system|vendor <bytes> <sum of the whole image afterwards>    both, in this order
 *   run system|vendor <offset in the image> <bytes> <offset in the stage> <sum>
 *   file <name> <bytes> <offset in the stage> <sum>
 *   end <number of lines above>
 */
#include <devctl.h>
#include <sys/dcmd_blk.h>
#include <sys/fs_qnx6.h>
#include <sys/stat.h>

#include "../common/sha256.h"
#include "../common/toolio.h"

#ifndef EMMC_DIR /* the host test gives its own two folders */
#define EMMC_DIR "/var/bb2droid/emmc"
#define STAGE_DIR "/var/addons/bb2droid/stage"
#endif

#define SECTOR 512u
#define CHUNK (1024u * 1024u) /* a run is at most this long: it is checked in memory before it is written */
#define PLAN_MAX (1024u * 1024u)
#define MAX_PIECES 4096
#define MAX_RUNS 4096
#define MAX_SMALL 32
#define SMALL_MAX (16u * 1024u * 1024u)
#define NAME_LEN 48
#define N_IMAGES 2
/* O_LARGEFILE: without it QNX refuses files and offsets past 2 GiB (EFBIG; seen on the phone). */
#define RD_FLAGS (O_RDONLY | O_LARGEFILE)
#define WR_FLAGS (O_WRONLY | O_LARGEFILE)
#define NEW_FLAGS (O_WRONLY | O_CREAT | O_EXCL | O_LARGEFILE)

static const char *const image_name[N_IMAGES] = {"system", "vendor"};
static const char *const image_path[N_IMAGES] = {EMMC_DIR "/system.img", EMMC_DIR "/vendor.img"};
#define USERDATA EMMC_DIR "/userdata.img"
#define MARKER EMMC_DIR "/marker.img"
#define PLAN_AT (64u * SECTOR) /* where the plan starts in marker.img; the markers are in the first sectors */

struct piece {
    uint64_t stage, at, len;
};

struct run {
    uint64_t to, stage;
    uint32_t len;
    uint8_t image;
    uint8_t sum[32];
};

struct small {
    char name[NAME_LEN];
    uint64_t len, stage;
    uint8_t sum[32];
};

static char text[PLAN_MAX + 1];
static struct piece pieces[MAX_PIECES];
static struct run runs[MAX_RUNS];
static struct small small[MAX_SMALL];
static int n_pieces, n_runs, n_small;
static uint64_t stage_bytes, image_bytes[N_IMAGES];
static uint8_t image_sum[N_IMAGES][32];
static int image_seen[N_IMAGES];
static char from_id[NAME_LEN], to_id[NAME_LEN], to_flavour[NAME_LEN];
static uint8_t buffer[CHUNK], present[CHUNK];

/* ---- the plan ---- */

static int refuse(int line, const char *what)
{
    out("EMMCUPDATE refused: plan line %d: %s\n", line, what);
    return 6;
}

/* Digits only, no sign, no leading zero, at most 13 of them (below 10 TB, far from any overflow). */
static int number(const char *word, uint64_t *value)
{
    size_t i;

    *value = 0;
    if (!word || !word[0] || (word[0] == '0' && word[1]))
        return -1;
    for (i = 0; word[i]; i++) {
        if (word[i] < '0' || word[i] > '9' || i >= 13)
            return -1;
        *value = *value * 10 + (uint64_t)(word[i] - '0');
    }
    return 0;
}

static int sum_of_hex(const char *word, uint8_t sum[32])
{
    int i;

    if (!word || strlen(word) != 64)
        return -1;
    for (i = 0; i < 64; i++) {
        char c = word[i];
        int nibble = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1;

        if (nibble < 0)
            return -1;
        sum[i / 2] = (uint8_t)(i % 2 ? sum[i / 2] | nibble : nibble << 4);
    }
    return 0;
}

/* Letters, digits, '.', '_' and '-', the first one no dot: never a path. */
static int plain_name(const char *word, char *name)
{
    size_t i;

    if (!word || !word[0] || word[0] == '.' || strlen(word) >= NAME_LEN)
        return -1;
    for (i = 0; word[i]; i++) {
        char c = word[i];

        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '.' || c == '_' ||
              c == '-'))
            return -1;
        name[i] = c;
    }
    name[i] = 0;
    return 0;
}

static int image_index(const char *word)
{
    int i;

    for (i = 0; word && i < N_IMAGES; i++)
        if (strcmp(word, image_name[i]) == 0)
            return i;
    return -1;
}

/* One line, cut at its single spaces. 0, or the reason it is refused. */
static const char *plan_line(char **word, int words)
{
    uint64_t a, b, c;
    int i;

    if (strcmp(word[0], "from") == 0) {
        if (words != 2 || from_id[0] || plain_name(word[1], from_id))
            return "from <release>, once";
    } else if (strcmp(word[0], "to") == 0) {
        if (words != 3 || !from_id[0] || to_id[0] || plain_name(word[1], to_id) || plain_name(word[2], to_flavour))
            return "to <release> <flavour>, once, after from";
    } else if (strcmp(word[0], "stage") == 0) {
        if (words != 2 || !to_id[0] || stage_bytes || number(word[1], &a) || a == 0 || a % SECTOR)
            return "stage <bytes>, once, after to, a multiple of 512";
        stage_bytes = a;
    } else if (strcmp(word[0], "piece") == 0) {
        uint64_t next = n_pieces ? pieces[n_pieces - 1].stage + pieces[n_pieces - 1].len : 0;

        if (words != 4 || !stage_bytes || image_seen[0] || number(word[1], &a) || number(word[2], &b) ||
            number(word[3], &c))
            return "piece <offset in the stage> <offset in userdata.img> <bytes>";
        if (n_pieces == MAX_PIECES)
            return "too many pieces";
        if (a != next || b % SECTOR || c == 0 || c % SECTOR || c > stage_bytes - a)
            return "a piece out of order, beyond the stage or not whole sectors";
        pieces[n_pieces].stage = a;
        pieces[n_pieces].at = b;
        pieces[n_pieces].len = c;
        n_pieces++;
    } else if (strcmp(word[0], "image") == 0) {
        i = words == 4 ? image_index(word[1]) : -1;
        if (i < 0 || image_seen[i] || (i && !image_seen[i - 1]) || n_runs || !n_pieces || number(word[2], &a) ||
            a == 0 || a % SECTOR || sum_of_hex(word[3], image_sum[i]))
            return "image system|vendor <bytes> <sum>, each once, after the pieces and before the runs";
        if (pieces[n_pieces - 1].stage + pieces[n_pieces - 1].len != stage_bytes)
            return "the pieces do not cover the stage";
        image_bytes[i] = a;
        image_seen[i] = 1;
    } else if (strcmp(word[0], "run") == 0) {
        struct run *run = &runs[n_runs];

        i = words == 6 ? image_index(word[1]) : -1;
        if (i < 0 || !image_seen[N_IMAGES - 1] || n_small || number(word[2], &a) || number(word[3], &b) ||
            number(word[4], &c) || (n_runs < MAX_RUNS && sum_of_hex(word[5], run->sum)))
            return "run system|vendor <offset> <bytes> <offset in the stage> <sum>, after the images";
        if (n_runs == MAX_RUNS)
            return "too many runs";
        if (a % SECTOR || b == 0 || b % SECTOR || b > CHUNK || a > image_bytes[i] || b > image_bytes[i] - a ||
            c > stage_bytes || b > stage_bytes - c)
            return "a run beyond its image or the stage, longer than 1 MiB or not whole sectors";
        if (n_runs && (runs[n_runs - 1].image > i ||
                       (runs[n_runs - 1].image == i && runs[n_runs - 1].to + runs[n_runs - 1].len > a)))
            return "a run out of order or over the one before it";
        run->image = (uint8_t)i;
        run->to = a;
        run->len = (uint32_t)b;
        run->stage = c;
        n_runs++;
    } else if (strcmp(word[0], "file") == 0) {
        struct small *one = &small[n_small];

        if (n_small == MAX_SMALL)
            return "too many files";
        if (words != 5 || !image_seen[N_IMAGES - 1] || plain_name(word[1], one->name) || number(word[2], &a) ||
            number(word[3], &b) || sum_of_hex(word[4], one->sum))
            return "file <name> <bytes> <offset in the stage> <sum>, after the runs";
        if (a == 0 || a > SMALL_MAX || b > stage_bytes || a > stage_bytes - b)
            return "a file beyond the stage or longer than 16 MiB";
        for (i = 0; i < n_small; i++)
            if (strcmp(small[i].name, one->name) == 0)
                return "two files of one name";
        one->len = a;
        one->stage = b;
        n_small++;
    } else {
        return "not a line of a plan";
    }
    return NULL;
}

static int read_plan(const char *path)
{
    char *line, *next;
    size_t size = 0;
    int fd, number_of = 0, ended = 0;

    fd = open(path, RD_FLAGS);
    if (fd < 0) {
        out("EMMCUPDATE open %s failed errno=%d(%s)\n", path, errno, strerror(errno));
        return 2;
    }
    for (;;) {
        ssize_t got = read(fd, text + size, PLAN_MAX - size);

        if (got < 0) {
            out("EMMCUPDATE read %s failed errno=%d(%s)\n", path, errno, strerror(errno));
            close(fd);
            return 2;
        }
        if (got == 0)
            break;
        size += (size_t)got;
        if (size == PLAN_MAX) {
            close(fd);
            return refuse(0, "longer than 1 MiB");
        }
    }
    close(fd);
    text[size] = 0;
    if (strlen(text) != size)
        return refuse(0, "a zero byte in the text");
    for (line = text; *line; line = next) {
        char *word[8];
        const char *why;
        int words = 1;
        char *p;

        next = strchr(line, '\n');
        if (!next)
            return refuse(number_of + 1, "no newline at its end");
        *next++ = 0;
        number_of++;
        if (ended)
            return refuse(number_of, "a line after the last one");
        if (number_of == 1) {
            if (strcmp(line, "BB2DROID-UPDATE 1") != 0)
                return refuse(1, "not a plan, or one of another version");
            continue;
        }
        word[0] = line;
        for (p = line; *p; p++) {
            if (*p != ' ')
                continue;
            if (words == 8)
                return refuse(number_of, "too many words");
            *p = 0;
            word[words++] = p + 1;
        }
        if (strcmp(word[0], "end") == 0) {
            uint64_t lines;

            if (words != 2 || number(word[1], &lines) || lines != (uint64_t)(number_of - 1))
                return refuse(number_of, "end <number of lines above> does not count");
            ended = 1;
            continue;
        }
        why = plan_line(word, words);
        if (why)
            return refuse(number_of, why);
    }
    /* Neither a run nor a file is needed: the images of two releases can be the same, and the way back names no files. */
    if (!ended || !image_seen[N_IMAGES - 1])
        return refuse(number_of, "the plan is not complete");
    return 0;
}

static void print_plan(void)
{
    uint64_t bytes[N_IMAGES] = {0, 0};
    int i;

    for (i = 0; i < n_runs; i++)
        bytes[runs[i].image] += runs[i].len;
    out("EMMCUPDATE plan from=%s to=%s flavour=%s stage=%llu pieces=%d runs=%d files=%d\n", from_id, to_id, to_flavour,
        (unsigned long long)stage_bytes, n_pieces, n_runs, n_small);
    for (i = 0; i < N_IMAGES; i++)
        out("EMMCUPDATE image %s bytes=%llu changed=%llu\n", image_name[i], (unsigned long long)image_bytes[i],
            (unsigned long long)bytes[i]);
    for (i = 0; i < n_small; i++)
        out("EMMCUPDATE file %s bytes=%llu\n", small[i].name, (unsigned long long)small[i].len);
}

/* ---- reading ---- */

/* A regular file (no link, no device node), opened for reading; its size. -1 on any failure. */
static int open_regular(const char *path, uint64_t *size)
{
    struct stat64 before, after;
    int fd;

    if (lstat64(path, &before) != 0 || !S_ISREG(before.st_mode)) {
        out("EMMCUPDATE refused: %s is not a regular file\n", path);
        return -1;
    }
    fd = open(path, RD_FLAGS);
    if (fd < 0) {
        out("EMMCUPDATE open %s failed errno=%d(%s)\n", path, errno, strerror(errno));
        return -1;
    }
    if (fstat64(fd, &after) != 0 || !S_ISREG(after.st_mode) || after.st_ino != before.st_ino ||
        after.st_dev != before.st_dev) {
        out("EMMCUPDATE refused: %s changed while it was opened\n", path);
        close(fd);
        return -1;
    }
    *size = (uint64_t)after.st_size;
    return fd;
}

static int read_full(int fd, uint8_t *to, size_t size, uint64_t at)
{
    while (size) {
        ssize_t got = pread64(fd, to, size, (off64_t)at);

        if (got <= 0) {
            out("EMMCUPDATE read at %llu failed errno=%d(%s)\n", (unsigned long long)at, got < 0 ? errno : 0,
                got < 0 ? strerror(errno) : "end of file");
            return -1;
        }
        to += got;
        at += (uint64_t)got;
        size -= (size_t)got;
    }
    return 0;
}

/* <size> bytes of the stage from <at>, gathered from where its pieces lie in userdata.img. */
static int read_stage(int fd, uint8_t *to, size_t size, uint64_t at)
{
    static int near;

    while (size) {
        const struct piece *p;
        uint64_t inside, take;

        if (near >= n_pieces || pieces[near].stage > at)
            near = 0;
        while (near < n_pieces && at >= pieces[near].stage + pieces[near].len)
            near++;
        if (near >= n_pieces)
            return -1; /* read_plan made sure that every run and file lies inside the pieces */
        p = &pieces[near];
        inside = at - p->stage;
        take = p->len - inside < size ? p->len - inside : size;
        if (read_full(fd, to, (size_t)take, p->at + inside))
            return -1;
        to += take;
        at += take;
        size -= (size_t)take;
    }
    return 0;
}

static int open_stage(void)
{
    uint64_t size;
    int fd = open_regular(USERDATA, &size), i;

    for (i = 0; fd >= 0 && i < n_pieces; i++)
        if (pieces[i].at > size || pieces[i].len > size - pieces[i].at) {
            out("EMMCUPDATE refused: piece %d lies beyond userdata.img\n", i);
            close(fd);
            return -1;
        }
    return fd;
}

static int same_sum(const uint8_t *data, size_t size, const uint8_t want[32])
{
    sha256_t state;
    uint8_t sum[32];

    sha256_init(&state);
    sha256_update(&state, data, size);
    sha256_final(&state, sum);
    return memcmp(sum, want, 32) == 0;
}

/* One line for every 16 MiB, in MiB: the boot chooser shows the last one. */
static void progress(const char *what, uint64_t done, uint64_t total, uint64_t *said)
{
    uint64_t whole = (total + CHUNK - 1) / CHUNK;

    if (done != total && done - *said < 16u * CHUNK)
        return;
    *said = done;
    out("EMMCUPDATE progress %s %llu %llu\n", what, (unsigned long long)(done == total ? whole : done / CHUNK),
        (unsigned long long)whole);
}

/* Is the file in in-place mode (no copy-on-write)? The only devctl of the program; it asks, it sets nothing. */
__attribute__((noinline)) static int in_place(int fd)
{
    uint32_t emode = 0;

    return devctl(fd, DCMD_FSYS_EMODE_GET, &emode, sizeof(emode), NULL) == EOK && (emode & QNX6FS_EMODE_INPLACE);
}

/* The images as the plan expects them: regular files of the plan's size, in in-place mode. */
static int check_targets(void)
{
    int i;

    for (i = 0; i < N_IMAGES; i++) {
        uint64_t size;
        int fd = open_regular(image_path[i], &size), stays;

        if (fd < 0)
            return 6;
        stays = in_place(fd);
        close(fd);
        if (size != image_bytes[i]) {
            out("EMMCUPDATE refused: %s has %llu bytes, the plan says %llu\n", image_path[i], (unsigned long long)size,
                (unsigned long long)image_bytes[i]);
            return 6;
        }
        if (!stays) {
            out("EMMCUPDATE refused: %s is not in in-place mode, writing would move it\n", image_path[i]);
            return 6;
        }
    }
    return 0;
}

/* Everything the plan takes from the stage has the sum the plan gives. */
static int check_stage(void)
{
    uint64_t total = 0, done = 0, said = 0;
    int fd = open_stage(), i;

    if (fd < 0)
        return 6;
    for (i = 0; i < n_runs; i++)
        total += runs[i].len;
    for (i = 0; i < n_small; i++)
        total += small[i].len;
    for (i = 0; i < n_runs; i++) {
        if (read_stage(fd, buffer, runs[i].len, runs[i].stage)) {
            close(fd);
            return 2;
        }
        if (!same_sum(buffer, runs[i].len, runs[i].sum)) {
            out("EMMCUPDATE differs: run %d (%s at %llu)\n", i, image_name[runs[i].image],
                (unsigned long long)runs[i].to);
            close(fd);
            return 3;
        }
        done += runs[i].len;
        progress("check", done, total, &said);
    }
    for (i = 0; i < n_small; i++) {
        uint64_t at = 0;
        uint8_t sum[32];
        sha256_t state;

        sha256_init(&state);
        while (at < small[i].len) {
            size_t take = small[i].len - at < CHUNK ? (size_t)(small[i].len - at) : CHUNK;

            if (read_stage(fd, buffer, take, small[i].stage + at)) {
                close(fd);
                return 2;
            }
            sha256_update(&state, buffer, take);
            at += take;
        }
        sha256_final(&state, sum);
        if (memcmp(sum, small[i].sum, 32) != 0) {
            out("EMMCUPDATE differs: file %s\n", small[i].name);
            close(fd);
            return 3;
        }
        done += small[i].len;
        progress("check", done, total, &said);
    }
    close(fd);
    return 0;
}

/* Both images, whole, against the plan. */
static int verify_images(void)
{
    uint64_t total = image_bytes[0] + image_bytes[1], done = 0, said = 0;
    int i, rc = 0;

    for (i = 0; i < N_IMAGES; i++) {
        uint64_t size, at = 0;
        uint8_t sum[32];
        sha256_t state;
        int fd = open_regular(image_path[i], &size);

        if (fd < 0)
            return 6;
        if (size != image_bytes[i]) {
            out("EMMCUPDATE differs: %s has %llu bytes\n", image_name[i], (unsigned long long)size);
            close(fd);
            return 3;
        }
        sha256_init(&state);
        while (at < size) {
            size_t take = size - at < CHUNK ? (size_t)(size - at) : CHUNK;

            if (read_full(fd, buffer, take, at)) {
                close(fd);
                return 2;
            }
            sha256_update(&state, buffer, take);
            at += take;
            done += take;
            progress("verify", done, total, &said);
        }
        close(fd);
        sha256_final(&state, sum);
        if (memcmp(sum, image_sum[i], 32) != 0) {
            out("EMMCUPDATE differs: %s is not what the plan says\n", image_name[i]);
            rc = 3;
        } else {
            out("EMMCUPDATE image %s ok\n", image_name[i]);
        }
    }
    return rc;
}

/* ---- writing ---- */

/* One run into its image. The only pwrite64 of the program. */
__attribute__((noinline)) static int write_run(int fd, const uint8_t *from, size_t size, uint64_t at)
{
    while (size) {
        ssize_t put = pwrite64(fd, from, size, (off64_t)at);

        if (put <= 0) {
            out("EMMCUPDATE write at %llu failed errno=%d(%s)\n", (unsigned long long)at, put < 0 ? errno : 0,
                put < 0 ? strerror(errno) : "nothing written");
            return -1;
        }
        from += put;
        at += (uint64_t)put;
        size -= (size_t)put;
    }
    return 0;
}

/* system.img or vendor.img for writing: it exists, it is a regular file, nothing is created or cut. */
__attribute__((noinline)) static int open_image(int image)
{
    struct stat64 before, after;
    int fd;

    if (lstat64(image_path[image], &before) != 0 || !S_ISREG(before.st_mode)) {
        out("EMMCUPDATE refused: %s is not a regular file\n", image_path[image]);
        return -1;
    }
    fd = open(image_path[image], WR_FLAGS);
    if (fd < 0) {
        out("EMMCUPDATE open %s failed errno=%d(%s)\n", image_path[image], errno, strerror(errno));
        return -1;
    }
    if (fstat64(fd, &after) != 0 || !S_ISREG(after.st_mode) || after.st_ino != before.st_ino ||
        after.st_dev != before.st_dev || (uint64_t)after.st_size != image_bytes[image]) {
        out("EMMCUPDATE refused: %s changed while it was opened\n", image_path[image]);
        close(fd);
        return -1;
    }
    return fd;
}

/* Every run: read from the stage, compared with its sum, and written where the image does not hold it yet. So an update
 * that was cut short (an empty battery) is simply applied again, and a stage that went bad stops before it does harm. */
static int apply_runs(void)
{
    uint64_t total = 0, done = 0, said = 0, written = 0;
    int stage = open_stage(), image = -1, rd = -1, wr = -1, i, rc = 0;

    if (stage < 0)
        return 6;
    for (i = 0; i < n_runs; i++)
        total += runs[i].len;
    for (i = 0; i < n_runs && rc == 0; i++) {
        const struct run *run = &runs[i];

        if (run->image != image) {
            uint64_t size;

            if (wr >= 0 && fsync(wr) != 0) {
                out("EMMCUPDATE fsync %s failed errno=%d(%s)\n", image_name[image], errno, strerror(errno));
                rc = 2;
                break;
            }
            if (wr >= 0)
                close(wr);
            if (rd >= 0)
                close(rd);
            image = run->image;
            rd = open_regular(image_path[image], &size);
            wr = open_image(image);
            if (rd < 0 || wr < 0) {
                rc = 6;
                break;
            }
        }
        if (read_stage(stage, buffer, run->len, run->stage) || read_full(rd, present, run->len, run->to)) {
            rc = 2;
        } else if (!same_sum(buffer, run->len, run->sum)) {
            out("EMMCUPDATE differs: run %d (%s at %llu), not written\n", i, image_name[image],
                (unsigned long long)run->to);
            rc = 3;
        } else if (memcmp(buffer, present, run->len) != 0) {
            if (write_run(wr, buffer, run->len, run->to))
                rc = 2;
            written += run->len;
        }
        done += run->len;
        progress("write", done, total, &said);
    }
    if (rc == 0 && wr >= 0 && fsync(wr) != 0) {
        out("EMMCUPDATE fsync %s failed errno=%d(%s)\n", image_name[image], errno, strerror(errno));
        rc = 2;
    }
    if (wr >= 0)
        close(wr);
    if (rd >= 0)
        close(rd);
    close(stage);
    out("EMMCUPDATE written %llu of %llu bytes, the rest was there already\n", (unsigned long long)written,
        (unsigned long long)total);
    return rc;
}

/* A new file in the stage folder (0700 root): its name after the folder has no further slash. */
__attribute__((noinline)) static int create_new(const char *path)
{
    static const char folder[] = STAGE_DIR "/";
    char name[NAME_LEN];
    int fd;

    if (strncmp(path, folder, sizeof(folder) - 1) != 0 || plain_name(path + sizeof(folder) - 1, name)) {
        out("EMMCUPDATE refused: %s is not a new file in " STAGE_DIR "\n", path);
        return -1;
    }
    fd = open(path, NEW_FLAGS, 0600);
    if (fd < 0)
        out("EMMCUPDATE create %s failed errno=%d(%s)\n", path, errno, strerror(errno));
    return fd;
}

/* What create_new made, when it could not be finished. */
__attribute__((noinline)) static int drop_new(int fd, const char *path, int rc)
{
    close(fd);
    unlink(path);
    return rc;
}

__attribute__((noinline)) static int write_new(int fd, const uint8_t *from, size_t size)
{
    while (size) {
        ssize_t put = write(fd, from, size);

        if (put <= 0) {
            out("EMMCUPDATE write failed errno=%d(%s)\n", put < 0 ? errno : 0, put < 0 ? strerror(errno) : "");
            return -1;
        }
        from += put;
        size -= (size_t)put;
    }
    return 0;
}

/* The plan out of marker.img. Its form is not looked at here: every command that uses it reads it anew. */
static int cmd_plan(const char *bytes, const char *hex, const char *path)
{
    uint64_t size, length;
    uint8_t sum[32];
    int fd;

    if (number(bytes, &length) || length == 0 || length >= PLAN_MAX || sum_of_hex(hex, sum)) {
        out("EMMCUPDATE refused: plan <bytes> <sum> <file>\n");
        return 6;
    }
    fd = open_regular(MARKER, &size);
    if (fd < 0)
        return 6;
    if (size < PLAN_AT || length > size - PLAN_AT) {
        out("EMMCUPDATE refused: marker.img is too short for a plan of %llu bytes\n", (unsigned long long)length);
        close(fd);
        return 6;
    }
    if (read_full(fd, (uint8_t *)text, (size_t)length, PLAN_AT)) {
        close(fd);
        return 2;
    }
    close(fd);
    if (!same_sum((const uint8_t *)text, (size_t)length, sum)) {
        out("EMMCUPDATE differs: the plan in marker.img\n");
        return 3;
    }
    fd = create_new(path);
    if (fd < 0)
        return 6;
    if (write_new(fd, (const uint8_t *)text, (size_t)length) || fsync(fd) != 0)
        return drop_new(fd, path, 2);
    close(fd);
    return 0;
}

static int cmd_extract(const char *name, const char *path)
{
    const struct small *one = NULL;
    sha256_t state;
    uint8_t sum[32];
    uint64_t at = 0;
    int stage, fd, i;

    for (i = 0; i < n_small; i++)
        if (strcmp(small[i].name, name) == 0)
            one = &small[i];
    if (!one) {
        out("EMMCUPDATE refused: the plan has no file %.60s\n", name);
        return 6;
    }
    stage = open_stage();
    if (stage < 0)
        return 6;
    fd = create_new(path);
    if (fd < 0) {
        close(stage);
        return 6;
    }
    sha256_init(&state);
    while (at < one->len) {
        size_t take = one->len - at < CHUNK ? (size_t)(one->len - at) : CHUNK;

        if (read_stage(stage, buffer, take, one->stage + at) || write_new(fd, buffer, take)) {
            close(stage);
            return drop_new(fd, path, 2);
        }
        sha256_update(&state, buffer, take);
        at += take;
    }
    close(stage);
    sha256_final(&state, sum);
    if (memcmp(sum, one->sum, 32) != 0) {
        out("EMMCUPDATE differs: file %s\n", name);
        return drop_new(fd, path, 3);
    }
    if (fsync(fd) != 0) {
        out("EMMCUPDATE fsync %s failed errno=%d(%s)\n", path, errno, strerror(errno));
        return drop_new(fd, path, 2);
    }
    close(fd);
    return 0;
}

/* ---- the boot bundle: bb10/loader/pack-bundle.py describes it, installer/lib/emmc.py fill_slot() does the same ---- */

#define B_HDR 0x200u
#define B_MAGIC0 0x48443242u
#define B_MAGIC1 0x424F4C42u
#define B_MAX_SEG 8u
#define B_MAX (12u * 1024u * 1024u)
#define SLOT_LINE "BB2DROID-EMMC-MAP-SLOT 1\n"
#define SLOT_BYTES 16384u
#define MAP_HEADER "BB2DROID-EMMC-MAP 1\n"
#define CPIO_BEFORE 120u /* newc header (110) + "emmc.map" and its zero byte, padded to 4 */

static uint32_t get32(const uint8_t *data, size_t at)
{
    return (uint32_t)data[at] | (uint32_t)data[at + 1] << 8 | (uint32_t)data[at + 2] << 16 |
           (uint32_t)data[at + 3] << 24;
}

static void put32(uint8_t *data, size_t at, uint32_t value)
{
    data[at] = (uint8_t)value;
    data[at + 1] = (uint8_t)(value >> 8);
    data[at + 2] = (uint8_t)(value >> 16);
    data[at + 3] = (uint8_t)(value >> 24);
}

static uint32_t rol1(uint32_t value)
{
    return value << 1 | value >> 31;
}

static uint32_t blob_sum(const uint8_t *blob, uint32_t size)
{
    uint32_t sum = 0, at;

    for (at = 0; at < size; at += 4)
        if (at < 0x180 || at >= B_HDR)
            sum = rol1(sum) + (at == 0x01C ? 0 : get32(blob, at));
    return sum;
}

/* A segment is counted in whole words; bytes past its end count as zero. */
static uint32_t segment_sum(const uint8_t *data, uint32_t size)
{
    uint32_t sum = 0, at, i;

    for (at = 0; at < size; at += 4) {
        uint32_t word = 0;

        for (i = 0; i < 4 && at + i < size; i++)
            word |= (uint32_t)data[at + i] << (8 * i);
        sum = rol1(sum) + word;
    }
    return sum;
}

static const char *fill_slot(uint8_t *bundle, uint32_t size, const uint8_t *map, uint32_t map_size)
{
    static const char line[] = SLOT_LINE;
    uint32_t at = 0, found = 0, i, head, blob, count, offset;

    for (i = 0; i + sizeof(line) - 1 <= size; i++)
        if (bundle[i] == line[0] && memcmp(bundle + i, line, sizeof(line) - 1) == 0) {
            at = i;
            found++;
        }
    if (found != 1 || size - at < SLOT_BYTES)
        return "the boot bundle has no map slot, or more than one";
    for (i = sizeof(line) - 1; i < SLOT_BYTES; i++)
        if (bundle[at + i])
            return "the map slot of the boot bundle is not empty";
    if (at < CPIO_BEFORE)
        return "the map slot is not in a cpio archive";
    head = at - CPIO_BEFORE;
    if (memcmp(bundle + head, "070701", 6) != 0 || memcmp(bundle + head + 54, "00004000", 8) != 0 ||
        memcmp(bundle + head + 110, "emmc.map", 9) != 0)
        return "the map slot is not the file emmc.map of a cpio archive";
    if (map_size >= SLOT_BYTES || map_size < sizeof(MAP_HEADER) || memcmp(map, MAP_HEADER, sizeof(MAP_HEADER) - 1) != 0)
        return "not a map that fits the slot";
    for (i = 0; i < map_size; i++)
        if (!map[i])
            return "a zero byte in the map";
    if (size < B_HDR + 4 || get32(bundle, 0x004) != B_MAGIC0 || get32(bundle, 0x008) != B_MAGIC1)
        return "not a boot bundle";
    blob = get32(bundle, 0x014);
    if (blob < B_HDR + 4 || blob > size || blob % 4 || blob_sum(bundle, blob) != get32(bundle, 0x01C))
        return "the header of the boot bundle does not check";
    count = get32(bundle, 0x084);
    if (count > B_MAX_SEG)
        return "the boot bundle lists too many segments";
    offset = blob;
    for (i = 0; i < count; i++) {
        uint32_t entry = 0x0C0 + 16 * i, to = get32(bundle, entry), length = get32(bundle, entry + 4);

        if (offset > size || length > size - offset || segment_sum(bundle + offset, length) != get32(bundle, entry + 8))
            return "a segment of the boot bundle does not check";
        if (offset <= head && at + SLOT_BYTES <= offset + length) {
            if (to == get32(bundle, 0x074) || to == get32(bundle, 0x080))
                return "the map slot is not in the ramdisk segment";
            memset(bundle + at, 0, SLOT_BYTES);
            memcpy(bundle + at, map, map_size);
            put32(bundle, entry + 8, segment_sum(bundle + offset, length));
            put32(bundle, 0x01C, blob_sum(bundle, blob));
            return NULL;
        }
        offset += (length + 3) & ~3u;
    }
    return "the map slot lies in no segment of the boot bundle";
}

static int cmd_fill(const char *bundle_path, const char *map_path, const char *path)
{
    static uint8_t map[SLOT_BYTES];
    uint64_t bundle_size, map_size;
    uint8_t *bundle;
    const char *why;
    int fd = open_regular(bundle_path, &bundle_size), rc = 0;

    if (fd < 0)
        return 6;
    if (bundle_size < SLOT_BYTES || bundle_size > B_MAX) {
        out("EMMCUPDATE refused: %s has the size of no boot bundle\n", bundle_path);
        close(fd);
        return 6;
    }
    bundle = malloc((size_t)bundle_size);
    if (!bundle)
        out("EMMCUPDATE out of memory\n");
    if (!bundle || read_full(fd, bundle, (size_t)bundle_size, 0)) {
        close(fd);
        free(bundle);
        return 2;
    }
    close(fd);
    fd = open_regular(map_path, &map_size);
    if (fd < 0 || map_size == 0 || map_size >= sizeof(map)) {
        out("EMMCUPDATE refused: %s has the size of no map\n", map_path);
        if (fd >= 0)
            close(fd);
        free(bundle);
        return 6;
    }
    rc = read_full(fd, map, (size_t)map_size, 0) ? 2 : 0;
    close(fd);
    why = rc ? NULL : fill_slot(bundle, (uint32_t)bundle_size, map, (uint32_t)map_size);
    if (why) {
        out("EMMCUPDATE refused: %s\n", why);
        rc = 6;
    }
    if (rc == 0) {
        fd = create_new(path);
        if (fd < 0)
            rc = 6;
        else if (write_new(fd, bundle, (size_t)bundle_size) || fsync(fd) != 0)
            rc = drop_new(fd, path, 2);
        else
            close(fd);
    }
    free(bundle);
    return rc;
}

/* ---- */

int main(int argc, char **argv)
{
    const char *cmd;
    int index, rc, i;

    /* toolio opens the -l log for appending: it must be a regular file or not exist yet, never
     * a device node (stat follows a symbolic link to its target) */
    for (i = 1; i + 1 < argc; i++) {
        struct stat64 st;

        if (strcmp(argv[i], "-l") != 0)
            continue;
        if (strncmp(argv[i + 1], "/dev/", 5) == 0 || (stat64(argv[i + 1], &st) == 0 && !S_ISREG(st.st_mode))) {
            out("EMMCUPDATE refused: the log %s is not a regular file\n", argv[i + 1]);
            return 6;
        }
    }
    index = tio_begin("EMMCUPDATE", argc, argv);
    cmd = index < argc ? argv[index++] : "";
    if (strcmp(cmd, "plan") == 0 && argc - index == 3) {
        rc = cmd_plan(argv[index], argv[index + 1], argv[index + 2]);
        return tio_end(rc, rc ? "no plan" : "plan extracted");
    }
    if (strcmp(cmd, "fill") == 0 && argc - index == 3) {
        rc = cmd_fill(argv[index], argv[index + 1], argv[index + 2]);
        return tio_end(rc, rc ? "not filled" : "filled");
    }
    if ((strcmp(cmd, "extract") == 0 && argc - index == 3) ||
        ((strcmp(cmd, "show") == 0 || strcmp(cmd, "check") == 0 || strcmp(cmd, "apply") == 0 ||
          strcmp(cmd, "verify") == 0) &&
         argc - index == 1)) {
        rc = read_plan(argv[index]);
        if (rc)
            return tio_end(rc, rc == 6 ? "plan refused" : "plan not read");
        if (strcmp(cmd, "show") == 0) {
            print_plan();
            return tio_end(0, "plan read");
        }
        if (strcmp(cmd, "extract") == 0) {
            rc = cmd_extract(argv[index + 1], argv[index + 2]);
            return tio_end(rc, rc ? "not extracted" : "extracted");
        }
        rc = check_targets();
        if (rc)
            return tio_end(rc, "the image files are not as the plan needs them");
        if (strcmp(cmd, "check") == 0) {
            rc = check_stage();
            return tio_end(rc, rc ? "the stage is not what the plan says" : "stage checked");
        }
        if (strcmp(cmd, "apply") == 0) {
            rc = apply_runs();
            if (rc)
                return tio_end(rc, "not applied");
        }
        rc = verify_images();
        return tio_end(rc, rc ? "the images are not what the plan says" : "images verified");
    }
    return tio_end(1, "usage: emmc-update [-l log] plan <bytes> <sum> <file> | show|check|apply|verify <plan> | "
                      "extract <plan> <name> <file> | fill <bundle> <map> <file>");
}
