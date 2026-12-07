/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */
/*
 * Host test of the autostart hook's failsafe (failsafe.c), built for the computer by hosttest/run.sh.
 *
 *   failsafe-test selftest              every case below in a new temporary folder; last line
 *                                       "failsafe-test PASS=<n> FAIL=<m>", exit status 0 when FAIL=0
 *   failsafe-test start <count> [held|free|unreadable]
 *                                       one start of the hook against that count file, as the hook decides it on a
 *                                       phone but without waiting; prints "FAILSAFE verdict=<start|off|skip|broken>
 *                                       count=<n>". The installer's host test uses it to make the count on its fake
 *                                       phone.
 *
 * Nothing waits and nothing depends on the clock: the one-second wait of the hook is a counter here, and the skip key
 * is a script of answers. What a computer cannot show: the phone's file system (QNX6), whether the stock app's user may
 * create the file in /var/rootdata and read the button object, and whether the count reaches the disk before a reset.
 */
#include "../failsafe.h"

#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static int pass, fail;

static void check(int cond, const char *what)
{
    if (cond) {
        pass++;
        printf("  PASS %s\n", what);
    } else {
        fail++;
        printf("  FAIL %s\n", what);
    }
}

/* The skip key as a script: answers[i] is the answer to the i-th reading; past the end the last one repeats. */
struct script {
    const int *answers;
    unsigned n, reads, waits;
};

static int scripted_key(void *ctx)
{
    struct script *s = ctx;
    unsigned i = s->reads++;
    if (!s->n) return 0;
    return s->answers[i < s->n ? i : s->n - 1];
}

static void counted_wait(void *ctx)
{
    ((struct script *)ctx)->waits++;
}

static char folder[512], count_path[600], new_path[600];

static enum failsafe_verdict start_with(struct script *s, uid_t uid, unsigned *count)
{
    struct failsafe f = {
        .count_path = count_path, .limit = FAILSAFE_LIMIT, .window_s = FAILSAFE_WINDOW_S, .uid = uid,
        .key_down = scripted_key, .wait_1s = counted_wait, .ctx = s,
    };
    char why[160];
    enum failsafe_verdict v = failsafe_start(&f, count, why, sizeof(why));
    printf("    (%s)\n", why);
    return v;
}

static enum failsafe_verdict start_free(unsigned *count)
{
    static const int never[] = {0};
    struct script s = {never, 1, 0, 0};
    return start_with(&s, getuid(), count);
}

static void put(const char *path, const char *text)
{
    FILE *f = fopen(path, "w");
    if (!f) {
        perror(path);
        exit(2);
    }
    fputs(text, f);
    fclose(f);
}

static int file_is(const char *path, const char *text)
{
    char buf[64] = "";
    FILE *f = fopen(path, "r");
    size_t n;
    if (!f) return 0;
    n = fread(buf, 1, sizeof(buf) - 1, f);
    fclose(f);
    buf[n] = 0;
    return strcmp(buf, text) == 0;
}

static int absent(const char *path)
{
    struct stat st;
    return lstat(path, &st) != 0 && errno == ENOENT;
}

static void clean(void)
{
    char path[700];
    const char *names[] = {"bb2droid-autostart-hook.count", "bb2droid-autostart-hook.count.new", "target", "other",
                           "sub"};
    for (size_t i = 0; i < sizeof(names) / sizeof(names[0]); i++) {
        snprintf(path, sizeof(path), "%s/%s", folder, names[i]);
        unlink(path);
        rmdir(path);
    }
    chmod(folder, 0700);
}

static void selftest(void)
{
    unsigned count;
    enum failsafe_verdict v;
    char target[700], other[700];
    struct stat st;

    snprintf(target, sizeof(target), "%s/target", folder);
    snprintf(other, sizeof(other), "%s/other", folder);

    puts("== no count file: the first start starts, and the count is 1 on disk");
    clean();
    v = start_free(&count);
    check(v == FAILSAFE_START && count == 1, "verdict start, count 1");
    check(file_is(count_path, "1\n"), "the file holds 1");
    check(lstat(count_path, &st) == 0 && (st.st_mode & 0777) == 0600 && st.st_uid == getuid(),
          "a plain file, mode 0600, of the hook's own user");
    check(absent(new_path), "no temporary file left");

    puts("== three starts in a row without a healthy start: the fourth and later starts start nothing");
    v = start_free(&count);
    check(v == FAILSAFE_START && count == 2, "second start: start, count 2");
    v = start_free(&count);
    check(v == FAILSAFE_START && count == 3, "third start: start, count 3");
    v = start_free(&count);
    check(v == FAILSAFE_OFF && count == 3, "fourth start: off");
    check(file_is(count_path, "3\n"), "the count stays 3 (an off start is not counted)");
    v = start_free(&count);
    check(v == FAILSAFE_OFF && file_is(count_path, "3\n"), "fifth start: still off, count unchanged");

    puts("== a healthy start deletes the count (the boot chooser does: rm -f): the hook starts again");
    unlink(count_path);
    v = start_free(&count);
    check(v == FAILSAFE_START && count == 1 && file_is(count_path, "1\n"), "start again, count 1");

    puts("== the off state needs only the count: a count written by an earlier start at the limit is off");
    put(count_path, "3\n");
    chmod(count_path, 0600);
    v = start_free(&count);
    check(v == FAILSAFE_OFF, "3 -> off");
    put(count_path, "7\n");
    v = start_free(&count);
    check(v == FAILSAFE_OFF, "above the limit -> off");
    put(count_path, "2\n");
    v = start_free(&count);
    check(v == FAILSAFE_START && file_is(count_path, "3\n"), "2 -> start, then 3");
    put(count_path, "2");
    v = start_free(&count);
    check(v == FAILSAFE_START && count == 3, "a count without a newline is read too");

    puts("== the skip key");
    {
        static const int first[] = {1};
        struct script s = {first, 1, 0, 0};
        clean();
        v = start_with(&s, getuid(), &count);
        check(v == FAILSAFE_SKIP && count == 0, "held at the first reading: skip");
        check(absent(count_path), "no count file made for a skipped start");
        check(s.waits == 0, "nothing more waited for");
    }
    {
        static const int late[] = {0, 0, 0, 0, 0, 0, 0, 1};
        struct script s = {late, 8, 0, 0};
        put(count_path, "1\n");
        v = start_with(&s, getuid(), &count);
        check(v == FAILSAFE_SKIP && file_is(count_path, "1\n"), "held at the eighth reading: skip, count stays 1");
        check(s.reads == 8 && s.waits == 7, "stopped at that reading");
    }
    {
        int last[FAILSAFE_WINDOW_S + 1] = {0};
        struct script s = {last, FAILSAFE_WINDOW_S + 1, 0, 0};
        last[FAILSAFE_WINDOW_S] = 1;
        v = start_with(&s, getuid(), &count);
        check(v == FAILSAFE_SKIP && file_is(count_path, "1\n"), "held only at the last reading of the window: skip");
    }
    {
        static const int never[] = {0};
        struct script s = {never, 1, 0, 0};
        v = start_with(&s, getuid(), &count);
        check(v == FAILSAFE_START && count == 2, "not held: start");
        check(s.reads == FAILSAFE_WINDOW_S + 1 && s.waits == FAILSAFE_WINDOW_S,
              "the key is read once a second over the whole window (15 waits, 16 readings)");
    }
    {
        static const int cannot[] = {-1};
        struct script s = {cannot, 1, 0, 0};
        v = start_with(&s, getuid(), &count);
        check(v == FAILSAFE_START && count == 3, "a key that cannot be read does not stop a start");
    }
    {
        static const int off[] = {1};
        struct script s = {off, 1, 0, 0};
        v = start_with(&s, getuid(), &count);
        check(v == FAILSAFE_OFF && s.reads == 0, "at the limit the key is not even read");
    }

    puts("== a count file that is not the hook's own plain file: nothing is started, nothing is written through it");
    clean();
    put(target, "1\n");
    if (symlink(target, count_path) != 0) perror("symlink");
    v = start_free(&count);
    check(v == FAILSAFE_BROKEN, "a link: broken");
    check(file_is(target, "1\n"), "the file it points to is unchanged");
    clean();
    put(count_path, "1\n");
    if (link(count_path, other) != 0) perror("link");
    v = start_free(&count);
    check(v == FAILSAFE_BROKEN && file_is(other, "1\n"), "a second link to it: broken, unchanged");
    clean();
    if (mkdir(count_path, 0700) != 0) perror("mkdir");
    v = start_free(&count);
    check(v == FAILSAFE_BROKEN, "a folder: broken");
    clean();
    put(count_path, "1\n");
    {
        static const int never[] = {0};
        struct script s = {never, 1, 0, 0};
        v = start_with(&s, getuid() + 1, &count);
        check(v == FAILSAFE_BROKEN && file_is(count_path, "1\n"), "owned by another user: broken, unchanged");
    }
    clean();
    {
        static const int never[] = {0};
        struct script s = {never, 1, 0, 0};
        v = start_with(&s, getuid() + 1, &count);
        check(v == FAILSAFE_BROKEN && absent(count_path) && absent(new_path),
              "a new file that does not come out as the expected user: broken, nothing left");
    }
    {
        const char *bad[] = {"", "\n", "x\n", "1x\n", "1234\n", "3\n\n", "-1\n", " 1\n", "12345678901234567890"};
        for (size_t i = 0; i < sizeof(bad) / sizeof(bad[0]); i++) {
            char what[80], shown[40] = "";
            for (const char *c = bad[i]; *c && strlen(shown) < sizeof(shown) - 3; c++)
                strncat(shown, *c == '\n' ? "\\n" : (char[]){*c, 0}, sizeof(shown) - strlen(shown) - 1);
            clean();
            put(count_path, bad[i]);
            v = start_free(&count);
            snprintf(what, sizeof(what), "content \"%s\": broken", shown);
            check(v == FAILSAFE_BROKEN && file_is(count_path, bad[i]), what);
        }
    }

    puts("== leftovers of an interrupted write");
    clean();
    put(new_path, "9\n");
    v = start_free(&count);
    check(v == FAILSAFE_START && count == 1 && absent(new_path), "an old temporary file is replaced");
    clean();
    put(target, "keep\n");
    if (symlink(target, new_path) != 0) perror("symlink");
    v = start_free(&count);
    check(v == FAILSAFE_START && file_is(target, "keep\n") && absent(new_path),
          "a link as the temporary name is removed, not written through");

    if (geteuid() != 0) {
        puts("== a folder the hook cannot write to: nothing is started");
        clean();
        chmod(folder, 0500);
        v = start_free(&count);
        chmod(folder, 0700);
        check(v == FAILSAFE_BROKEN && absent(count_path), "broken, no count");
    } else {
        puts("== (as root a folder cannot be made unwritable: that case is left out)");
    }

    puts("== the skip key in the button object");
    {
        const char *held = "@status\nbid_minus::b_down\nbid_plus::b_up\n";
        const char *up = "@status\nbid_minus::b_up\nbid_plus::b_up\n";
        const char *other_key = "@status\nbid_minus::b_up\nbid_plus::b_down\n";
        const char *last_line = "@status\nbid_plus::b_up\nbid_minus::b_down";
        const char *longer = "@status\nbid_minus::b_downx\nxbid_minus::b_down\n";
        check(failsafe_key_in(held, strlen(held), FAILSAFE_KEY) == 1, "held");
        check(failsafe_key_in(up, strlen(up), FAILSAFE_KEY) == 0, "not held");
        check(failsafe_key_in(other_key, strlen(other_key), FAILSAFE_KEY) == 0, "another key held");
        check(failsafe_key_in(last_line, strlen(last_line), FAILSAFE_KEY) == 1, "held, last line without a newline");
        check(failsafe_key_in(longer, strlen(longer), FAILSAFE_KEY) == 0, "only a whole line counts");
        check(failsafe_key_in(held, 12, FAILSAFE_KEY) == 0, "only the bytes read count");
        check(failsafe_key_in("", 0, FAILSAFE_KEY) == 0, "empty object");
    }
    clean();
}

int main(int argc, char **argv)
{
    if (argc >= 3 && strcmp(argv[1], "start") == 0) {
        static const int held[] = {1}, free_key[] = {0}, unreadable[] = {-1};
        struct script s = {free_key, 1, 0, 0};
        const char *names[] = {"start", "off", "skip", "broken"};
        unsigned count = 0;
        if (argc >= 4 && strcmp(argv[3], "held") == 0) s.answers = held;
        if (argc >= 4 && strcmp(argv[3], "unreadable") == 0) s.answers = unreadable;
        snprintf(count_path, sizeof(count_path), "%s", argv[2]);
        enum failsafe_verdict v = start_with(&s, getuid(), &count);
        printf("FAILSAFE verdict=%s count=%u\n", names[v], count);
        return 0;
    }
    if (argc != 2 || strcmp(argv[1], "selftest") != 0) {
        fprintf(stderr, "usage: failsafe-test selftest | start <count file> [held|free|unreadable]\n");
        return 2;
    }
    const char *tmp = getenv("TMPDIR");
    snprintf(folder, sizeof(folder), "%s/failsafe-test.XXXXXX", tmp && *tmp ? tmp : "/tmp");
    if (!mkdtemp(folder)) {
        perror("mkdtemp");
        return 2;
    }
    if (snprintf(count_path, sizeof(count_path), "%s/bb2droid-autostart-hook.count", folder) >= (int)sizeof(count_path) ||
        snprintf(new_path, sizeof(new_path), "%s.new", count_path) >= (int)sizeof(new_path)) {
        fprintf(stderr, "temporary path too long\n");
        return 2;
    }
    selftest();
    rmdir(folder);
    printf("failsafe-test PASS=%d FAIL=%d\n", pass, fail);
    return fail == 0 ? 0 : 1;
}
