// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

/*
 * Host test of the lights HAL without its binder part (../q20_lights.c). run.sh builds it for the computer with
 * the stand-in <log/log.h> of stub/ and with Q20_LEDS_DIR, the HAL's /sys/class/leds, pointed into a scratch
 * folder of plain files:
 *   <root>/lcd-backlight/brightness
 *   <root>/{red,green,blue}/brightness
 *   <root>/red/device/{lock,blink,grpfreq,grppwm}
 * A write of the HAL replaces the start of a file, as it would in sysfs, so the test reads the first line.
 * Every case runs in a child process of its own (the HAL keeps its state in globals) with a fresh folder.
 *
 *   test_lights [case ...]     all cases when none is named; exit status 0 when every case passed
 */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#include "q20_lights.h"

#ifndef Q20_LEDS_DIR
#error Q20_LEDS_DIR must name the scratch folder (run.sh sets it)
#endif

int q20_test_errors;
char q20_test_last_error[256];

static int g_failed;

#define CHECK(cond, ...)                                    \
    do {                                                    \
        if (!(cond)) {                                      \
            g_failed++;                                     \
            printf("    FAILED line %d: ", __LINE__);       \
            printf(__VA_ARGS__);                            \
            printf("\n");                                   \
        }                                                   \
    } while (0)

static const char *const k_led_files[] = {
    "red/brightness", "green/brightness", "blue/brightness",
    "red/device/lock", "red/device/blink", "red/device/grpfreq", "red/device/grppwm",
};
#define LED_FILES ((int)(sizeof(k_led_files) / sizeof(k_led_files[0])))

static void put(const char *name, const char *text)
{
    char path[512];
    FILE *f;

    snprintf(path, sizeof(path), "%s/%s", Q20_LEDS_DIR, name);
    f = fopen(path, "w");
    if (!f) {
        perror(path);
        exit(2);
    }
    fputs(text, f);
    fclose(f);
}

/* The first line of a node as a number; -1 for the starting text "none", -2 when the file is missing. */
static int get(const char *name)
{
    char path[512], line[32];
    FILE *f;

    snprintf(path, sizeof(path), "%s/%s", Q20_LEDS_DIR, name);
    f = fopen(path, "r");
    if (!f)
        return -2;
    if (!fgets(line, sizeof(line), f))
        line[0] = 0;
    fclose(f);
    return strncmp(line, "none", 4) == 0 ? -1 : atoi(line);
}

static void folder(const char *name)
{
    char path[512];

    snprintf(path, sizeof(path), "%s/%s", Q20_LEDS_DIR, name);
    if (mkdir(path, 0700) != 0 && errno != EEXIST) {
        perror(path);
        exit(2);
    }
}

static void make_backlight(void)
{
    folder("lcd-backlight");
    put("lcd-backlight/brightness", "none\n");
}

static void make_led(void)
{
    int i;

    folder("red");
    folder("green");
    folder("blue");
    folder("red/device");
    for (i = 0; i < LED_FILES; i++)
        put(k_led_files[i], "none\n");
}

static int set(int type, uint32_t color, int flash, int on_ms, int off_ms)
{
    struct q20_light_state state = {color, flash, on_ms, off_ms};

    return q20_lights_set(type, &state);
}

/* The LED files against red, green, blue, blink, grpfreq, grppwm (-1: never written). */
static void expect_led(int line, int red, int green, int blue, int blink, int freq, int pwm)
{
    int want[] = {red, green, blue, 0, blink, freq, pwm};
    int i;

    for (i = 0; i < LED_FILES; i++) {
        int got = get(k_led_files[i]);

        if (got != want[i]) {
            g_failed++;
            printf("    FAILED line %d: %s is %d, expected %d\n", line, k_led_files[i], got, want[i]);
        }
    }
}
#define LED(...) expect_led(__LINE__, __VA_ARGS__)

static void case_backlight(void)
{
    make_backlight();
    make_led();
    CHECK(set(Q20_LIGHT_BACKLIGHT, 0xff808080, 0, 0, 0) == 0, "grey");
    CHECK(get("lcd-backlight/brightness") == 128, "grey 128 gives %d", get("lcd-backlight/brightness"));
    CHECK(set(Q20_LIGHT_BACKLIGHT, 0xffffffff, 0, 0, 0) == 0, "white");
    CHECK(get("lcd-backlight/brightness") == 255, "white gives %d", get("lcd-backlight/brightness"));
    CHECK(set(Q20_LIGHT_BACKLIGHT, 0xffff0000, 0, 0, 0) == 0, "red");
    CHECK(get("lcd-backlight/brightness") == 76, "red gives %d", get("lcd-backlight/brightness"));
    CHECK(set(Q20_LIGHT_BACKLIGHT, 0xff000000, 0, 0, 0) == 0, "black");
    CHECK(get("lcd-backlight/brightness") == 0, "black gives %d", get("lcd-backlight/brightness"));
    CHECK(get("red/brightness") == -1 && get("red/device/lock") == -1, "the backlight touched the LED");
    CHECK(q20_test_errors == 0, "%d error lines", q20_test_errors);
}

static void case_steady(void)
{
    make_led();
    CHECK(set(Q20_LIGHT_NOTIFICATIONS, 0xff10ff20, Q20_FLASH_NONE, 0, 0) == 0, "set");
    LED(16, 255, 32, 0, -1, -1);
    /* One of the two times 0, a period below 50 ms and the framework's hardware flash are steady lights too. */
    CHECK(set(Q20_LIGHT_NOTIFICATIONS, 0xff000001, Q20_FLASH_TIMED, 500, 0) == 0, "set");
    LED(0, 0, 1, 0, -1, -1);
    CHECK(set(Q20_LIGHT_NOTIFICATIONS, 0xff000002, Q20_FLASH_TIMED, 20, 20) == 0, "set");
    LED(0, 0, 2, 0, -1, -1);
    CHECK(set(Q20_LIGHT_ATTENTION, 0xff000000, Q20_FLASH_NONE, 0, 0) == 0, "set");
    CHECK(set(Q20_LIGHT_NOTIFICATIONS, 0xff000003, Q20_FLASH_HARDWARE, 1000, 1000) == 0, "set");
    LED(0, 0, 3, 0, -1, -1);
    CHECK(set(Q20_LIGHT_NOTIFICATIONS, 0, Q20_FLASH_NONE, 0, 0) == 0, "off");
    LED(0, 0, 0, 0, -1, -1);
    /* Only the colour counts: an alpha byte alone is dark. */
    CHECK(set(Q20_LIGHT_NOTIFICATIONS, 0xff000000, Q20_FLASH_TIMED, 500, 2000) == 0, "set");
    LED(0, 0, 0, 0, -1, -1);
    CHECK(q20_test_errors == 0, "%d error lines", q20_test_errors);
}

static void case_blink(void)
{
    make_led();
    CHECK(set(Q20_LIGHT_NOTIFICATIONS, 0xffffffff, Q20_FLASH_TIMED, 500, 2000) == 0, "set");
    LED(255, 255, 255, 1, 50, 51);
    CHECK(set(Q20_LIGHT_NOTIFICATIONS, 0xffff0000, Q20_FLASH_TIMED, 1000, 1000) == 0, "set");
    LED(255, 0, 0, 1, 40, 127);
    /* The lit part is never 0, and the period never above the driver's 60 s. */
    CHECK(set(Q20_LIGHT_NOTIFICATIONS, 0xffff0000, Q20_FLASH_TIMED, 1, 10000) == 0, "set");
    LED(255, 0, 0, 1, 200, 1);
    CHECK(set(Q20_LIGHT_NOTIFICATIONS, 0xffff0000, Q20_FLASH_TIMED, 100000, 100000) == 0, "set");
    LED(255, 0, 0, 1, 1200, 127);
    CHECK(set(Q20_LIGHT_NOTIFICATIONS, 0xffff0000, Q20_FLASH_TIMED, 0x7fffffff, 0x7fffffff) == 0, "set");
    LED(255, 0, 0, 1, 1200, 127);
    /* Steady again: blink goes to 0, the period files keep their last values. */
    CHECK(set(Q20_LIGHT_NOTIFICATIONS, 0xffff0000, Q20_FLASH_NONE, 0, 0) == 0, "set");
    LED(255, 0, 0, 0, 1200, 127);
    CHECK(q20_test_errors == 0, "%d error lines", q20_test_errors);
}

static void case_priority(void)
{
    make_led();
    CHECK(set(Q20_LIGHT_BATTERY, 0xffff0000, Q20_FLASH_NONE, 0, 0) == 0, "battery");
    LED(255, 0, 0, 0, -1, -1);
    CHECK(set(Q20_LIGHT_ATTENTION, 0xff00ff00, Q20_FLASH_NONE, 0, 0) == 0, "attention");
    LED(0, 255, 0, 0, -1, -1);
    CHECK(set(Q20_LIGHT_NOTIFICATIONS, 0xff0000ff, Q20_FLASH_TIMED, 500, 2000) == 0, "notification");
    LED(0, 0, 255, 1, 50, 51);
    CHECK(set(Q20_LIGHT_INDICATOR, 0xffff00ff, Q20_FLASH_NONE, 0, 0) == 0, "indicator");
    LED(255, 0, 255, 0, 50, 51);
    /* Lights below the one shown change without a write: a file changed by hand stays as it is. */
    put("green/brightness", "77\n");
    CHECK(set(Q20_LIGHT_NOTIFICATIONS, 0xffffffff, Q20_FLASH_TIMED, 1000, 1000) == 0, "notification");
    CHECK(set(Q20_LIGHT_BATTERY, 0xff00ff00, Q20_FLASH_NONE, 0, 0) == 0, "battery");
    CHECK(set(Q20_LIGHT_ATTENTION, 0, Q20_FLASH_NONE, 0, 0) == 0, "attention off");
    LED(255, 77, 255, 0, 50, 51);
    /* The same request again writes nothing either. */
    CHECK(set(Q20_LIGHT_INDICATOR, 0xffff00ff, Q20_FLASH_NONE, 0, 0) == 0, "indicator");
    LED(255, 77, 255, 0, 50, 51);
    /* The indicator goes dark: the notification returns as it was last asked for, then the battery. */
    CHECK(set(Q20_LIGHT_INDICATOR, 0, Q20_FLASH_NONE, 0, 0) == 0, "indicator off");
    LED(255, 255, 255, 1, 40, 127);
    CHECK(set(Q20_LIGHT_NOTIFICATIONS, 0, Q20_FLASH_NONE, 0, 0) == 0, "notification off");
    LED(0, 255, 0, 0, 40, 127);
    CHECK(set(Q20_LIGHT_BATTERY, 0, Q20_FLASH_NONE, 0, 0) == 0, "battery off");
    LED(0, 0, 0, 0, 40, 127);
    CHECK(q20_test_errors == 0, "%d error lines", q20_test_errors);
}

static void case_unknown(void)
{
    static const int k_types[] = {-1, 1, 2, 6, 7, 9, 10001};
    unsigned i;

    make_backlight();
    make_led();
    for (i = 0; i < sizeof(k_types) / sizeof(k_types[0]); i++)
        CHECK(set(k_types[i], 0xffffffff, Q20_FLASH_NONE, 0, 0) == -EINVAL, "type %d", k_types[i]);
    CHECK(q20_lights_set(Q20_LIGHT_NOTIFICATIONS, NULL) == -EINVAL, "no state");
    for (i = 0; i < (unsigned)LED_FILES; i++)
        CHECK(get(k_led_files[i]) == -1, "%s written", k_led_files[i]);
    CHECK(get("lcd-backlight/brightness") == -1, "backlight written");
    CHECK(q20_lights_count == 5, "%d lights", q20_lights_count);
    CHECK(q20_lights_types[0] == 0 && q20_lights_types[1] == 3 && q20_lights_types[2] == 4 &&
          q20_lights_types[3] == 5 && q20_lights_types[4] == 8, "the list of lights");
}

static void case_missing(void)
{
    /* A kernel without q20_led=on and q20_bl=on: every write fails, each node is logged once. */
    CHECK(set(Q20_LIGHT_BACKLIGHT, 0xff808080, 0, 0, 0) == -ENOENT, "backlight");
    CHECK(q20_test_errors == 1, "%d error lines", q20_test_errors);
    CHECK(strstr(q20_test_last_error, "lcd-backlight/brightness") != NULL, "line: %s", q20_test_last_error);
    CHECK(set(Q20_LIGHT_BACKLIGHT, 0xff808080, 0, 0, 0) == -ENOENT, "backlight");
    CHECK(q20_test_errors == 1, "%d error lines", q20_test_errors);
    CHECK(set(Q20_LIGHT_NOTIFICATIONS, 0xffff0000, Q20_FLASH_NONE, 0, 0) == -ENOENT, "notification");
    CHECK(q20_test_errors == 6, "%d error lines", q20_test_errors); /* lock, three colours, blink */
    CHECK(set(Q20_LIGHT_NOTIFICATIONS, 0xffff0000, Q20_FLASH_NONE, 0, 0) == -ENOENT, "notification");
    CHECK(q20_test_errors == 6, "%d error lines", q20_test_errors);
    /* The nodes appear: the request that failed is written in full with the next one, changed or not. */
    make_backlight();
    make_led();
    CHECK(set(Q20_LIGHT_NOTIFICATIONS, 0xffff0000, Q20_FLASH_NONE, 0, 0) == 0, "notification");
    LED(255, 0, 0, 0, -1, -1);
    CHECK(set(Q20_LIGHT_BACKLIGHT, 0xff404040, 0, 0, 0) == 0, "backlight");
    CHECK(get("lcd-backlight/brightness") == 64, "backlight gives %d", get("lcd-backlight/brightness"));
    CHECK(q20_test_errors == 6, "%d error lines", q20_test_errors);
}

static const struct {
    const char *name;
    void (*run)(void);
} k_cases[] = {
    {"backlight", case_backlight}, {"steady", case_steady},   {"blink", case_blink},
    {"priority", case_priority},   {"unknown", case_unknown}, {"missing", case_missing},
};
#define CASES ((int)(sizeof(k_cases) / sizeof(k_cases[0])))

int main(int argc, char **argv)
{
    int pass = 0, fail = 0, i, k;
    char command[600];

    for (i = 0; i < CASES; i++) {
        int wanted = argc < 2, status = 0;
        pid_t pid;

        for (k = 1; k < argc; k++)
            wanted |= strcmp(argv[k], k_cases[i].name) == 0;
        if (!wanted)
            continue;
        snprintf(command, sizeof(command), "rm -rf '%s' && mkdir -p '%s'", Q20_LEDS_DIR, Q20_LEDS_DIR);
        if (system(command) != 0)
            return 2;
        fflush(stdout);
        pid = fork();
        if (pid == 0) {
            k_cases[i].run();
            fflush(stdout);
            _exit(g_failed ? 1 : 0);
        }
        if (pid < 0 || waitpid(pid, &status, 0) != pid)
            return 2;
        if (WIFEXITED(status) && WEXITSTATUS(status) == 0) {
            pass++;
            printf("ok    %s\n", k_cases[i].name);
        } else {
            fail++;
            printf("FAIL  %s\n", k_cases[i].name);
        }
    }
    printf("LIGHTS-HOSTTEST pass=%d fail=%d\n", pass, fail);
    return fail || !pass ? 1 : 0;
}
