/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */
/* boot-chooser-app host test: ui.c + gfx.c + chan.c + generated font_data.c, no device.
 *   uitest SHOTDIR     runs the scenarios, prints "  PASS ..." / "  FAIL ..." lines and writes SHOTDIR/<name>.ppm
 * Coordinates of buttons come from ui_find() (the last drawn screen), so the test taps what the user would see. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include "../chan.h"
#include "../gfx.h"
#include "../ui.h"

static int P, F;
static const char *shots;
static uint32_t fb[720 * 720];
static long now_s = 1765000000, now_ms = 100000;

#define CHECK(c, ...) do { if (c) { P++; printf("  PASS "); } else { F++; printf("  FAIL "); } printf(__VA_ARGS__); printf("\n"); } while (0)

static void draw(void) { ui_draw(fb, 720); }
static void tick(int ms) { now_ms += ms; now_s = 1765000000 + (now_ms - 100000) / 1000; ui_time(now_s, now_ms); }
static void shot(const char *name)
{
    char path[512];
    tick(4000);   /* let earlier banners expire so the picture shows the screen itself */
    draw();
    snprintf(path, sizeof path, "%s/%s.ppm", shots, name);
    FILE *f = fopen(path, "wb");
    if (!f) { F++; printf("  FAIL cannot write %s\n", path); return; }
    fprintf(f, "P6\n720 720\n255\n");
    for (int i = 0; i < 720 * 720; i++) {
        unsigned char px[3] = {(unsigned char)(fb[i] >> 16), (unsigned char)(fb[i] >> 8), (unsigned char)fb[i]};
        fwrite(px, 1, 3, f);
    }
    fclose(f);
}
static int tap(const char *label)
{
    int x, y, en;
    draw();
    if (!ui_find(label, &x, &y, &en)) { printf("    (no button \"%s\" on %s)\n", label, ui_test_state()); return 0; }
    ui_touch(x, y, 0);
    ui_touch(x, y, 2);
    return 1;
}
static void drain(void) { char v[16], a[48]; while (ui_take_request(v, sizeof v, a, sizeof a)) {} }
static int next_req(char *v, char *a) { return ui_take_request(v, 16, a, 48); }
static int has_state(const char *needle) { return strstr(ui_test_state(), needle) != NULL; }

static char text[8192];
#define BASE "@status\nstate::idle\nt::1765000000\n"
static const char *CFG_R = "cfg::default=bbos;auto=0;countdown=10;skip=bid_minus;boot=1;armed=0;confirm=app\n";
static const char *CFG_A = "cfg::default=android;auto=1;countdown=10;skip=bid_minus;boot=1;armed=1;confirm=app\n";
static const char *INFO_OK = "info::fails=0;maxf=2;card=ok;bundle=present;tools=present;folder=ok;lock=unlocked;batt=80;ready=1\nreadywhy::\n"
                             "last::12-07 00:11 rehearsal-ok bundle=8f3a51e2\n";
static const char *INFO_NOCARD = "info::fails=1;maxf=2;card=missing;bundle=present;tools=present;folder=ok;lock=unlocked;batt=80;ready=0\n"
                                 "readywhy::The Android SD card was not found. Insert it.\nlast::12-07 00:20 aborted: SD card not found\n";
static void status(const char *extra1, const char *extra2, const char *extra3)
{
    snprintf(text, sizeof text, BASE "%s%s%s", extra1 ? extra1 : "", extra2 ? extra2 : "", extra3 ? extra3 : "");
    ui_status(text, SVC_OK);
}

static const char *FLOW_WAIT =
    "flow::switch\nfseq::4242.1765000100\nstep::wait\nleft::312\nresult::\nwhy::\ntodo::\n"
    "steps::check:done:1765000100:9:003105,reserve:done:1765000109:2:003114,verify:done:1765000111:6:003116,"
    "wait:run:1765000117:0:003122,export:pend:0:0:0,dry:pend:0:0:0,wake:pend:0:0:0,handover:pend:0:0:0\n"
    "log::00:31:14 Memory reserved: bb2droid_trace at 0xbfefb000, bb2droid_park at 0xbff7b000 | 00:31:22 Bundle re-verified (sha256), loader check passed | "
    "00:31:22 Waiting for the TrustZone watchdog pet (about 312 s)\n";
static const char *FLOW_FAIL =
    "flow::done\nfseq::4242.1765000100\nstep::dry\nleft::\nresult::fail\nwhy::A handoff self-test failed.\ntodo::BB10 stays on. Details are in boot.log.\n"
    "steps::check:done:1765000100:9:003105,reserve:done:1765000109:2:003114,verify:done:1765000111:6:003116,"
    "wait:done:1765000117:300:003122,export:done:1765000417:1:003622,dry:fail:1765000418:31:003623,wake:pend:0:0:0,handover:pend:0:0:0\n"
    "log::00:36:22 Watchdog state exported (468 s left in the window) | 00:36:54 Stopped: self-test failed rc=5 HANDOFF-ABORTED\n";
static const char *FLOW_OK =
    "flow::done\nfseq::4243.1765000900\nstep::handover\nleft::\nresult::ok\nwhy::Rehearsal finished: every step passed.\ntodo::Nothing was handed over. BB10 stays on.\n"
    "steps::check:done:1765000900:8:004505,reserve:done:1765000908:2:004513,verify:done:1765000910:5:004515,"
    "wait:done:1765000915:212:004520,export:done:1765001127:1:004852,dry:done:1765001128:12:004853,wake:done:1765001140:4:004905,"
    "handover:done:1765001144:0:004909\nlog::00:49:05 Screen on, watchdog paused, SD card reading | 00:49:09 Rehearsal: stopped before the handover\n";

static void test_chan(const char *dir)
{
    printf("== chan: PPS delta merge, request format\n");
    static struct chan_obj o;
    static char out[16384];
    chan_clear(&o);
    chan_apply(&o, "@status\nstate::idle\nack::\n[n]t:n:17\ncfg::default=bbos;auto=0\n");
    chan_text(&o, out, sizeof out);
    CHECK(strstr(out, "state::idle\n") && strstr(out, "t::17\n") && strstr(out, "cfg::default=bbos;auto=0\n"), "full object read: %d attributes", o.n);
    chan_apply(&o, "@status\nstate::busy\nack::12301.1765000000\n");
    chan_text(&o, out, sizeof out);
    CHECK(strstr(out, "state::busy\n") && strstr(out, "ack::12301.1765000000\n") && strstr(out, "cfg::default=bbos") && o.n == 4,
          "delta changes two attributes and keeps the rest");
    chan_apply(&o, "@status\n-cfg\n");
    chan_text(&o, out, sizeof out);
    CHECK(!strstr(out, "cfg::") && o.n == 3, "\"-cfg\" deletes the attribute");
    CHECK(chan_apply(&o, "-@status\n") == 1 && o.n == 0, "\"-@status\" (object deleted) clears and reports it");
    chan_apply(&o, "@status\nlog::00:31:05 a: b::c | d\n");
    chan_text(&o, out, sizeof out);
    CHECK(strstr(out, "log::00:31:05 a: b::c | d\n") != NULL, "values may contain colons");

    char nonce[48], path[512], got[512];
    snprintf(path, sizeof path, "%s/request", dir);
    FILE *f = fopen(path, "w"); fclose(f);
    CHECK(chan_send(dir, "set", "default=android", nonce, sizeof nonce) == 0, "chan_send to a writable object");
    f = fopen(path, "r");
    size_t n = fread(got, 1, sizeof got - 1, f); got[n] = 0; fclose(f);
    char expect[256];
    snprintf(expect, sizeof expect, "req::set\nn::%s\narg::default=android\n", nonce);
    CHECK(!strcmp(got, expect), "request is req/n/arg in one write");
    CHECK(strspn(nonce, "0123456789") > 0 && strchr(nonce, '.') && strspn(strchr(nonce, '.') + 1, "0123456789") == strlen(strchr(nonce, '.') + 1),
          "nonce is <digits>.<epoch> (%s)", nonce);
    chmod(path, 0400);
    CHECK(chan_send(dir, "hello", "", nonce, sizeof nonce) == -1 || getuid() == 0, "no write permission -> -1");
    snprintf(path, sizeof path, "%s/status", dir);
    f = fopen(path, "w"); fputs("@status\nstate::idle\n", f); fclose(f);
    CHECK(chan_read(dir, got, sizeof got) > 0 && strstr(got, "state::idle"), "chan_read reads the whole object");
}

int main(int argc, char **argv)
{
    char v[16], a[48];
    if (argc != 3) { fprintf(stderr, "usage: uitest SHOTDIR TMPDIR\n"); return 2; }
    shots = argv[1];
    test_chan(argv[2]);

    printf("== screens and input\n");
    ui_init(720, 720);
    tick(0);
    ui_status("", SVC_WAIT);
    shot("01-connect");
    CHECK(has_state("screen=connect"), "starts on Connecting");
    ui_status("", SVC_NONE);
    shot("02-noservice");
    CHECK(has_state("screen=noservice"), "no boot chooser -> \"still starting\" screen");
    tap("Retry");
    CHECK(next_req(v, a) && !strcmp(v, "hello"), "Retry asks hello");

    status(CFG_R, INFO_OK, NULL);
    CHECK(has_state("screen=home"), "boot chooser answered -> Home");
    shot("03-home-rehearsal");
    drain();
    { int x, y, en; draw(); CHECK(ui_find("Rehearse", &x, &y, &en) && en, "not armed: the big button says Rehearse"); }
    status(CFG_A, INFO_OK, NULL);
    shot("04-home-armed");
    { int x, y, en; draw(); CHECK(ui_find("Start Android", &x, &y, &en) && en, "armed: the big button says Start Android"); }

    /* confirm overlay: the safe button has the focus; Enter cancels */
    tap("Start Android");
    shot("05-confirm");
    CHECK(has_state("confirm=1") && has_state("focus=Cancel"), "Start Android -> confirm overlay, focus on Cancel (%s)", ui_test_state());
    CHECK(!next_req(v, a), "no request before the confirmation");
    ui_key(UK_SELECT);
    CHECK(has_state("confirm=0") && !next_req(v, a), "Enter on the default button closes it without a request");
    tap("Start Android");
    tap("Start Android");   /* the overlay's button with the same label */
    CHECK(next_req(v, a) && !strcmp(v, "go") && !a[0], "confirm -> request go (the boot chooser checks lock, battery, sha256, card)");
    CHECK(has_state("confirm=0"), "overlay closed after confirming");

    /* progress appears on its own when the boot chooser starts a flow */
    status(CFG_A, INFO_OK, FLOW_WAIT);
    CHECK(has_state("screen=progress"), "a new flow (fseq) switches to Progress");
    tick(5000);
    shot("06-progress-wait");
    tap("Cancel");
    CHECK(next_req(v, a) && !strcmp(v, "cancel"), "Cancel -> request cancel");
    tap("Back");
    CHECK(has_state("screen=home"), "Back -> Home while it keeps running");
    drain();
    { int x, y, en; draw(); CHECK(ui_find("Show progress", &x, &y, &en), "Home shows \"Show progress\" while a flow runs"); }
    shot("07-home-running");
    status(CFG_A, INFO_OK, FLOW_FAIL);
    ui_goto("progress");
    shot("08-progress-fail");
    { int x, y, en; draw(); CHECK(ui_find("Done", &x, &y, &en) && !ui_find("Cancel", &x, &y, &en), "finished flow: Done, no Cancel"); }
    status(CFG_R, INFO_OK, FLOW_OK);
    CHECK(has_state("screen=progress"), "the next flow (new fseq) opens Progress again");
    shot("09-progress-rehearsal-ok");
    tap("Done");
    CHECK(has_state("screen=home"), "Done -> Home");
    drain();

    /* not ready: Start explains instead of asking */
    status(CFG_A, INFO_NOCARD, FLOW_OK);
    shot("10-home-not-ready");
    tap("Start Android");
    CHECK(has_state("confirm=0") && has_state("banner=The Android SD card was not found"), "not ready -> reason banner, no overlay");
    CHECK(!next_req(v, a), "not ready -> no request");

    /* settings */
    status(CFG_R, INFO_OK, FLOW_OK);
    tap("Settings");
    CHECK(has_state("screen=settings"), "Settings screen");
    CHECK(next_req(v, a) && !strcmp(v, "refresh"), "opening Settings refreshes the state");
    shot("11-settings");
    tap("Android");
    CHECK(next_req(v, a) && !strcmp(v, "set") && !strcmp(a, "default=android"), "Default Android -> set default=android");
    tap("Start automatically");
    CHECK(next_req(v, a) && !strcmp(a, "auto=1"), "toggle -> set auto=1 (%s)", a);
    tap("20 s");
    CHECK(next_req(v, a) && !strcmp(a, "countdown=20"), "20 s -> set countdown=20");
    tap("None");
    CHECK(next_req(v, a) && !strcmp(a, "skip_key=none"), "None -> set skip_key=none");
    tap("Chooser at boot");
    CHECK(next_req(v, a) && !strcmp(a, "boot_dialog=0"), "chooser toggle -> set boot_dialog=0");
    status("cfg::default=bbos;auto=0;countdown=10;skip=bid_minus;boot=0;armed=0;confirm=app\n", INFO_OK, FLOW_OK);
    CHECK(has_state("banner=Saved."), "the boot chooser's cfg confirms the last change -> Saved.");
    tick(5000);
    tap("Reset");
    CHECK(!next_req(v, a), "Reset is disabled with 0 attempts");
    ui_key(UK_BACK);
    CHECK(has_state("screen=home"), "Back key -> Home");
    drain();

    /* details, how it works */
    status(CFG_A, INFO_NOCARD, FLOW_OK);
    tap("Details");
    shot("12-details");
    CHECK(has_state("screen=details"), "Details screen");
    tap("Back");
    tap("How it works");
    shot("13-how");
    CHECK(has_state("screen=how"), "How it works screen");
    tap("Back");
    drain();

    /* boot choice published by the boot chooser */
    status(CFG_A, INFO_OK, "choose::1\nchseq::777.1765000000\nchleft::8\nchdef::android\nchauto::1\nchwhy::\n");
    CHECK(has_state("screen=choose"), "boot choice -> Choose screen");
    shot("14-choose");
    tap("Stay on BB10");
    CHECK(next_req(v, a) && !strcmp(v, "choose") && !strcmp(a, "bbos"), "Stay on BB10 -> choose bbos");
    status(CFG_A, INFO_OK, "choose::0\n");
    CHECK(has_state("screen=home"), "choice over -> Home");

    /* notices from the boot chooser */
    status(CFG_A, INFO_OK, "notice::Attempts reset.\nnseq::1.1.1765000000\n");
    status(CFG_A, INFO_OK, "notice::A switch is already in progress.\nnseq::1.2.1765000001\n");
    CHECK(has_state("banner=A switch is already in progress."), "a new notice shows as a banner");

    /* keyboard / trackpad focus */
    ui_goto("home");
    draw();
    ui_key(UK_DOWN);
    draw();
    CHECK(!has_state("focus=-"), "arrow keys move a visible focus (%s)", ui_test_state());
    ui_key('s');
    CHECK(has_state("screen=settings"), "letter key s -> Settings");

    printf("== speed (host, informational)\n");
    ui_goto("progress");
    status(CFG_A, INFO_OK, FLOW_WAIT);
    ui_goto("progress");
    clock_t c0 = clock();
    for (int i = 0; i < 50; i++) draw();
    double ms = (double)(clock() - c0) * 1000.0 / CLOCKS_PER_SEC / 50;
    printf("  progress screen: %.2f ms per full redraw on this host\n", ms);
    printf("ui-test PASS=%d FAIL=%d\n", P, F);
    return F ? 1 : 0;
}
