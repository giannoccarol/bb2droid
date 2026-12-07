/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */
/*
 * Boot-loop failsafe of the autostart hook (README.md, "Boot-loop failsafe").
 *
 * The count file holds the number of starts in a row in which the hook started the root boot chain and that were not
 * followed by a healthy start. The hook raises it, flushed to disk, before it starts the chain; the boot chooser,
 * running as root, deletes it once a start was healthy. At the limit the hook does nothing, so a phone whose boot chain
 * keeps it from staying up ends, after a few starts, as a rooted phone without the hook: BB10 without the chain.
 *
 * The hook runs as the stock app's user, so the count cannot live in a root-only folder. It lives in /var/rootdata,
 * which every app may write to; the installer sets the sticky bit there, after which only the hook's user and root can
 * delete or replace the file. On top of that the hook takes the file only when it is a plain file of its own user
 * with one link, and replaces it by renaming a new file over it, never by writing through a name that another app
 * could have pointed somewhere else. Anything it cannot read or write in that way means "do not start": every doubt
 * ends in BB10 without the boot chain.
 *
 * Only POSIX calls: the host test (hosttest/) builds this file for the computer.
 */
#include "failsafe.h"

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#ifndef PATH_MAX
#define PATH_MAX 1024
#endif
/* A count above this is not one the hook wrote. */
#define COUNT_MAX 999u

static void explain(char *why, size_t len, const char *fmt, ...)
{
    va_list ap;
    if (!why || !len) return;
    va_start(ap, fmt);
    vsnprintf(why, len, fmt, ap);
    va_end(ap);
}

int failsafe_read(const char *path, uid_t uid, unsigned *count, char *why, size_t len)
{
    struct stat seen, opened;
    char text[16];
    ssize_t n = -1;
    unsigned value = 0;
    int fd;

    *count = 0;
    if (lstat(path, &seen) != 0) {
        if (errno == ENOENT) return 0;
        explain(why, len, "the start count cannot be looked at (errno %d)", errno);
        return -1;
    }
    if (!S_ISREG(seen.st_mode) || seen.st_uid != uid || seen.st_nlink != 1) {
        explain(why, len, "the start count is not a plain file of the hook's own user");
        return -1;
    }
    fd = open(path, O_RDONLY | O_NOFOLLOW);
    if (fd < 0) {
        explain(why, len, "the start count cannot be opened (errno %d)", errno);
        return -1;
    }
    /* the file opened must be the one looked at, not one put in its place meanwhile */
    if (fstat(fd, &opened) == 0 && opened.st_dev == seen.st_dev && opened.st_ino == seen.st_ino)
        n = read(fd, text, sizeof(text));
    close(fd);
    /* one to three digits, then a newline or the end */
    if (n < 1 || n > 4) {
        explain(why, len, "the start count file holds no count");
        return -1;
    }
    for (ssize_t i = 0; i < n; i++) {
        if (text[i] >= '0' && text[i] <= '9' && i < 3) {
            value = value * 10 + (unsigned)(text[i] - '0');
        } else if (text[i] == '\n' && i == n - 1 && i > 0) {
            break;
        } else {
            explain(why, len, "the start count file holds no count");
            return -1;
        }
    }
    if (value > COUNT_MAX) {
        explain(why, len, "the start count file holds no count");
        return -1;
    }
    *count = value;
    return 0;
}

/* After a rename the folder holds the change: flush it, or everything when a folder cannot be flushed. */
static void flush_folder(const char *path)
{
    char folder[PATH_MAX];
    const char *slash = strrchr(path, '/');
    size_t n = slash ? (size_t)(slash - path) : 0;
    int fd;

    if (n == 0 || n >= sizeof(folder)) {
        sync();
        return;
    }
    memcpy(folder, path, n);
    folder[n] = 0;
    fd = open(folder, O_RDONLY);
    if (fd < 0) {
        sync();
        return;
    }
    if (fsync(fd) != 0) sync();
    close(fd);
}

int failsafe_write(const char *path, uid_t uid, unsigned count, char *why, size_t len)
{
    char temporary[PATH_MAX], text[16];
    struct stat made;
    int fd, n, ok, error;

    if (snprintf(temporary, sizeof(temporary), "%s.new", path) >= (int)sizeof(temporary) || count > COUNT_MAX) {
        explain(why, len, "the start count cannot be written (name or value)");
        return -1;
    }
    /* a leftover of an interrupted write; under the sticky bit only one of this user (or a link) can be removed */
    if (unlink(temporary) != 0 && errno != ENOENT) {
        explain(why, len, "the start count cannot be written: %s.new is in the way (errno %d)", path, errno);
        return -1;
    }
    fd = open(temporary, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
    if (fd < 0) {
        explain(why, len, "the start count cannot be created (errno %d)", errno);
        return -1;
    }
    n = snprintf(text, sizeof(text), "%u\n", count);
    if (fstat(fd, &made) != 0 || made.st_uid != uid) {
        close(fd);
        unlink(temporary);
        explain(why, len, "the start count cannot be written: the new file is not of the hook's own user");
        return -1;
    }
    ok = write(fd, text, (size_t)n) == n && fsync(fd) == 0;
    error = errno;
    if (close(fd) != 0 && ok) {
        ok = 0;
        error = errno;
    }
    /* rename replaces the name itself, never a file a link points to; under the sticky bit it cannot replace a
     * name another user made */
    if (ok && rename(temporary, path) != 0) {
        ok = 0;
        error = errno;
    }
    if (!ok) {
        unlink(temporary);
        explain(why, len, "the start count cannot be written (errno %d)", error);
        return -1;
    }
    flush_folder(path);
    return 0;
}

int failsafe_key_in(const char *object, size_t len, const char *line)
{
    size_t want = strlen(line), start = 0;

    if (!object || !want) return 0;
    while (start < len) {
        const char *end = memchr(object + start, '\n', len - start);
        size_t size = end ? (size_t)(end - (object + start)) : len - start;
        if (size == want && memcmp(object + start, line, want) == 0) return 1;
        start += size + 1;
    }
    return 0;
}

enum failsafe_verdict failsafe_start(const struct failsafe *f, unsigned *count, char *why, size_t len)
{
    unsigned now = 0;
    int unreadable = 0;

    *count = 0;
    explain(why, len, "%s", "");
    if (failsafe_read(f->count_path, f->uid, &now, why, len) != 0) return FAILSAFE_BROKEN;
    *count = now;
    if (now >= f->limit) {
        explain(why, len, "off: %u starts in a row were not followed by a healthy start (limit %u)", now, f->limit);
        return FAILSAFE_OFF;
    }
    for (unsigned second = 0; second <= f->window_s; second++) {
        int key;
        if (second > 0) f->wait_1s(f->ctx);
        key = f->key_down ? f->key_down(f->ctx) : -1;
        if (key == 1) {
            explain(why, len, "skipped: the skip key was held (start count stays %u)", now);
            return FAILSAFE_SKIP;
        }
        if (key < 0) unreadable = 1;
    }
    if (failsafe_write(f->count_path, f->uid, now + 1, why, len) != 0) return FAILSAFE_BROKEN;
    *count = now + 1;
    explain(why, len, "start %u of %u without a healthy start in between%s", now + 1, f->limit,
         unreadable ? "; the skip key could not be read" : "");
    return FAILSAFE_START;
}
