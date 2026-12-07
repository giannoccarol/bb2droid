/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */
/*
 * Boot-loop failsafe of the autostart hook: decides whether this start of BB10 may start the root boot chain.
 * README.md ("Boot-loop failsafe") describes the design; failsafe.c the file handling.
 */
#ifndef BB2DROID_AUTOSTART_FAILSAFE_H
#define BB2DROID_AUTOSTART_FAILSAFE_H

#include <stddef.h>
#include <sys/types.h>

/* The start count. Raised by the hook before it starts the chain, deleted (only deleted) by the boot chooser once a
 * start was healthy: bb10/boot-chooser/boot-chooser.sh, HOOKC. */
#define FAILSAFE_COUNT "/var/rootdata/bb2droid-autostart-hook.count"
/* Starts in a row without a healthy one, after which the hook does nothing. */
#define FAILSAFE_LIMIT 3u
/* Seconds the hook waits before it starts the chain; the skip key is read once a second meanwhile. */
#define FAILSAFE_WINDOW_S 15u
/* The skip key: Volume Down, the boot chooser's default skip key, in the stock button object. */
#define FAILSAFE_KEYS "/pps/system/buttons/status"
#define FAILSAFE_KEY "bid_minus::b_down"

enum failsafe_verdict {
    FAILSAFE_START,  /* the count was raised and is on disk: start the chain */
    FAILSAFE_OFF,    /* the limit is reached: do nothing until a healthy start deletes the count */
    FAILSAFE_SKIP,   /* the skip key was held: do nothing this time, the count is unchanged */
    FAILSAFE_BROKEN, /* the count could not be read or written safely: do nothing */
};

struct failsafe {
    const char *count_path;
    unsigned limit;
    unsigned window_s;
    uid_t uid;                  /* the owner the count file must have: the hook's own user */
    int (*key_down)(void *ctx); /* 1 held, 0 not held, -1 cannot tell */
    void (*wait_1s)(void *ctx);
    void *ctx;
};

/* One start: read the count, wait the window watching the key, raise the count. `count` gets the count after the
 * decision, `why` one line for the hook's log. */
enum failsafe_verdict failsafe_start(const struct failsafe *f, unsigned *count, char *why, size_t why_len);

/* 0 and the count (0 when there is no file), or -1 when the file is not a plain file of `uid` with one link
 * holding a count. */
int failsafe_read(const char *path, uid_t uid, unsigned *count, char *why, size_t why_len);

/* Write the count through `<path>.new` and a rename, flushed to disk. 0, or -1. */
int failsafe_write(const char *path, uid_t uid, unsigned count, char *why, size_t why_len);

/* 1 when one line of a PPS object (`len` bytes, not terminated) is exactly `line`. */
int failsafe_key_in(const char *object, size_t len, const char *line);

#endif
