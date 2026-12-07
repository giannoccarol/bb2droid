// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
/*
 * bt-hci: talk HCI (H4) to the BCM4334 Bluetooth core of the BlackBerry
 * Classic (Q20) over /dev/ttyHSL1 without hciattach, btattach or a kernel
 * Bluetooth stack.  For the busybox shell of the test kernel configuration.
 * Static build: build.sh.  Host test against a fake controller:
 * fake-bcm.py, host-test.sh.
 *
 *   bt-hci [-d tty] [-p file.hcd] [-b dl_baud] [-B baud] [-i secs] [-n] [-k] [-v]
 *
 *   -d tty    UART (default /dev/ttyHSL1)
 *   -p hcd    download this patch (Broadcom patchram) after the first reset
 *   -b baud   baud rate for the download (default 115200; BB10 uses 3686400)
 *   -B baud   baud rate to move to at the end, checked with 20 Read_Local_
 *             Version round trips (default: stay at 115200)
 *   -i secs   classic inquiry for this long (1-30), count the answers
 *   -n        do not touch rfkill (the chip is already powered)
 *   -k        keep the chip powered at exit (default: rfkill blocked again)
 *   -v        print every packet
 *
 * Order (the Broadcom patchram sequence, as in AOSP hardware/broadcom/libbt):
 *   rfkill "bcm4334" blocked -> unblocked (kernel: BT_EN low >= 50 ms, high,
 *   waits for CTS); host 115200 8N1 RTS/CTS; HCI_Reset (1 s, 10 tries);
 *   Read_Local_Version, Read_Local_Name, Read_BD_ADDR (shown masked);
 *   with -p: [Update_UART_Baud_Rate 0xFC18 to dl_baud] Download_Minidriver
 *   0xFC2E, 100 ms, every record of the .hcd as an HCI command (0xFC4C
 *   Write_RAM ..., last 0xFC4E Launch_RAM), host back to 115200, 200 ms,
 *   HCI_Reset, Read_Local_Version and Read_Local_Name again;
 *   with -B: 0xFC18 to baud, host to baud, 20 Read_Local_Version.
 *
 * Never printed: the Bluetooth device address or any address of a remote
 * device.  Read_BD_ADDR is shown only as "zero", "BCM default pattern" or
 * "set" (bytes hidden).  Inquiry answers are counted, with their RSSI only.
 *
 * Exit status: 0 all asked stages passed; 2 usage; 3 tty; 4 no reset answer;
 * 5 patch download; 6 after the patch; 7 baud change; 8 inquiry.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <dirent.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <asm/termbits.h>	/* struct termios2, BOTHER; not <termios.h> */

static const char *tty_path = "/dev/ttyHSL1";
static const char *hcd_path;
static unsigned int dl_baud = 115200, end_baud;
static int inq_secs, no_rfkill, keep_on, verbose;
static int fd = -1;
static char rfkill_state[96];
static struct timespec t_start;

static long now_ms(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return (t.tv_sec - t_start.tv_sec) * 1000 +
	       (t.tv_nsec - t_start.tv_nsec) / 1000000;
}

static void say(const char *fmt, ...)
{
	va_list ap;

	printf("bt-hci %6ld ms: ", now_ms());
	va_start(ap, fmt);
	vprintf(fmt, ap);
	va_end(ap);
	putchar('\n');
	fflush(stdout);
}

static void sleep_ms(int ms)
{
	struct timespec t = { ms / 1000, (ms % 1000) * 1000000L };

	while (nanosleep(&t, &t) && errno == EINTR)
		;
}

/* ---- rfkill ---------------------------------------------------------- */

static int find_rfkill(void)
{
	DIR *d = opendir("/sys/class/rfkill");
	struct dirent *e;
	char p[160], buf[64];
	int f, n, found = 0;

	if (!d)
		return 0;
	while ((e = readdir(d)) != NULL) {
		if (strncmp(e->d_name, "rfkill", 6))
			continue;
		snprintf(p, sizeof(p), "/sys/class/rfkill/%s/name", e->d_name);
		f = open(p, O_RDONLY);
		if (f < 0)
			continue;
		n = read(f, buf, sizeof(buf) - 1);
		close(f);
		if (n <= 0)
			continue;
		buf[n] = 0;
		if (!strncmp(buf, "bcm4334", 7)) {
			snprintf(rfkill_state, sizeof(rfkill_state),
				 "/sys/class/rfkill/%s/state", e->d_name);
			found = 1;
			break;
		}
	}
	closedir(d);
	return found;
}

static int set_rfkill(int on)
{
	int f = open(rfkill_state, O_WRONLY);
	int rc;

	if (f < 0)
		return -1;
	rc = write(f, on ? "1" : "0", 1) == 1 ? 0 : -1;
	close(f);
	return rc;
}

/* ---- tty -------------------------------------------------------------- */

static int set_baud(unsigned int baud)
{
	struct termios2 t;

	if (ioctl(fd, TCGETS2, &t))
		return -1;
	t.c_iflag = 0;
	t.c_oflag = 0;
	t.c_lflag = 0;
	t.c_cflag = CS8 | CREAD | CLOCAL | CRTSCTS | BOTHER;
	t.c_ispeed = t.c_ospeed = baud;
	t.c_cc[VMIN] = 0;
	t.c_cc[VTIME] = 0;
	if (ioctl(fd, TCSETS2, &t))
		return -1;
	if (ioctl(fd, TCGETS2, &t))
		return -1;
	if (t.c_ospeed != baud) {
		say("tty: asked %u baud, driver set %u", baud, t.c_ospeed);
		return -1;
	}
	return 0;
}

static void flush_in(void)
{
	ioctl(fd, TCFLSH, TCIFLUSH);
}

static int write_all(const uint8_t *b, size_t n)
{
	while (n) {
		ssize_t w = write(fd, b, n);

		if (w < 0) {
			if (errno == EINTR || errno == EAGAIN) {
				sleep_ms(1);
				continue;
			}
			return -1;
		}
		b += w;
		n -= w;
	}
	return 0;
}

/* Read exactly n bytes, or fail when nothing arrives for timeout_ms. */
static int read_n(uint8_t *b, size_t n, int timeout_ms)
{
	while (n) {
		struct pollfd p = { fd, POLLIN, 0 };
		ssize_t r;
		int pr = poll(&p, 1, timeout_ms);

		if (pr < 0 && errno == EINTR)
			continue;
		if (pr <= 0)
			return -1;
		r = read(fd, b, n);
		if (r < 0 && (errno == EINTR || errno == EAGAIN))
			continue;
		if (r <= 0)
			return -1;
		b += r;
		n -= r;
	}
	return 0;
}

static void dump(const char *dir, const uint8_t *b, size_t n)
{
	size_t i;

	if (!verbose)
		return;
	printf("bt-hci %6ld ms: %s", now_ms(), dir);
	for (i = 0; i < n && i < 48; i++)
		printf(" %02x", b[i]);
	if (n > 48)
		printf(" ... (%zu bytes)", n);
	putchar('\n');
}

/* ---- HCI -------------------------------------------------------------- */

#define OP(ogf, ocf)	((uint16_t)(((ogf) << 10) | (ocf)))
#define HCI_RESET		OP(0x03, 0x0003)
#define HCI_READ_LOCAL_NAME	OP(0x03, 0x0014)
#define HCI_READ_LOCAL_VERSION	OP(0x04, 0x0001)
#define HCI_READ_BD_ADDR	OP(0x04, 0x0009)
#define HCI_INQUIRY		OP(0x01, 0x0001)
#define HCI_WRITE_INQUIRY_MODE	OP(0x03, 0x0045)
#define BRCM_UPDATE_BAUD	0xFC18
#define BRCM_DOWNLOAD_MINI	0xFC2E
#define BRCM_WRITE_RAM		0xFC4C
#define BRCM_LAUNCH_RAM		0xFC4E

static int send_cmd(uint16_t op, const uint8_t *par, uint8_t plen)
{
	uint8_t b[260];

	b[0] = 0x01;
	b[1] = op & 0xff;
	b[2] = op >> 8;
	b[3] = plen;
	if (plen)
		memcpy(b + 4, par, plen);
	dump("->", b, 4 + plen);
	return write_all(b, 4 + plen);
}

static int inq_results, inq_done;
static int inq_rssi[32], inq_nrssi;

/*
 * Read packets until the Command Complete (or a failing Command Status) of
 * op.  Returns the status byte, or -1 on timeout.  ret/ret_len: the return
 * parameters after the status.
 */
static int wait_cc(uint16_t op, int timeout_ms, uint8_t *ret, int *ret_len)
{
	long end = now_ms() + timeout_ms;

	for (;;) {
		uint8_t h[4], p[260];
		int left = (int)(end - now_ms());
		int plen;

		if (left <= 0)
			return -1;
		if (read_n(h, 1, left))
			return -1;
		if (h[0] == 0x04) {			/* event */
			if (read_n(h + 1, 2, 200))
				return -1;
			plen = h[2];
			if (read_n(p, plen, 200))
				return -1;
			memmove(p + 2, p, plen);
			p[0] = h[1];
			p[1] = h[2];
			dump("<-", p, plen + 2);
			switch (p[0]) {
			case 0x0e:	/* Command Complete: ncmd, opcode, status, ... */
				if (plen >= 4 && (p[3] | p[4] << 8) == op) {
					if (ret_len)
						*ret_len = plen - 4;
					if (ret && plen > 4)
						memcpy(ret, p + 6, plen - 4);
					return plen >= 4 ? p[5] : 0;
				}
				break;
			case 0x0f:	/* Command Status: status, ncmd, opcode */
				if (plen >= 4 && (p[4] | p[5] << 8) == op &&
				    p[2] != 0)
					return p[2];
				if (plen >= 4 && (p[4] | p[5] << 8) == op &&
				    op == HCI_INQUIRY)
					return 0;
				break;
			case 0x02:	/* Inquiry Result: num, then fields per answer */
				inq_results += plen ? p[2] : 0;
				break;
			case 0x22:	/* Inquiry Result with RSSI: 14 bytes each, RSSI last */
				if (plen >= 15) {
					int i, n = p[2];

					for (i = 0; i < n && 1 + 14 * (i + 1) <= plen; i++)
						if (inq_nrssi < 32)
							inq_rssi[inq_nrssi++] =
								(int8_t)p[2 + 1 + 14 * i + 13];
					inq_results += n;
				}
				break;
			case 0x2f:	/* Extended Inquiry Result: RSSI at byte 14 */
				inq_results++;
				if (plen >= 15 && inq_nrssi < 32)
					inq_rssi[inq_nrssi++] = (int8_t)p[2 + 14];
				break;
			case 0x01:	/* Inquiry Complete */
				inq_done = 1;
				if (op == 0)
					return plen ? p[2] : 0;
				break;
			default:
				say("event 0x%02x (%d bytes) ignored", p[0], plen);
			}
		} else if (h[0] == 0x02) {		/* ACL: handle(2), len(2) */
			if (read_n(h, 4, 200))
				return -1;
			for (plen = h[2] | h[3] << 8; plen > 0; plen -= 256)
				if (read_n(p, plen > 256 ? 256 : plen, 200))
					return -1;
			say("ACL packet ignored");
		} else {
			say("byte 0x%02x outside H4 framing", h[0]);
		}
	}
}

static int cmd(uint16_t op, const uint8_t *par, uint8_t plen, int timeout_ms,
	       uint8_t *ret, int *ret_len)
{
	if (send_cmd(op, par, plen))
		return -1;
	return wait_cc(op, timeout_ms, ret, ret_len);
}

static int hci_reset(int tries)
{
	int i, st;

	for (i = 1; i <= tries; i++) {
		flush_in();
		st = cmd(HCI_RESET, NULL, 0, 1000, NULL, NULL);
		if (st == 0) {
			say("HCI_Reset: ok (try %d)", i);
			return 0;
		}
		say("HCI_Reset: %s (try %d)", st < 0 ? "no answer in 1 s" : "error", i);
	}
	return -1;
}

static void local_info(const char *when)
{
	uint8_t r[256];
	int n = 0, st;

	st = cmd(HCI_READ_LOCAL_VERSION, NULL, 0, 1000, r, &n);
	if (st == 0 && n >= 8)
		say("%s: HCI version %u rev 0x%04x, LMP version %u subversion 0x%04x, manufacturer %u",
		    when, r[0], r[1] | r[2] << 8, r[3], r[6] | r[7] << 8,
		    r[4] | r[5] << 8);
	else
		say("%s: Read_Local_Version failed (%d)", when, st);
	st = cmd(HCI_READ_LOCAL_NAME, NULL, 0, 1000, r, &n);
	if (st == 0 && n > 0) {
		r[n < 248 ? n : 247] = 0;
		say("%s: local name \"%s\"", when, (char *)r);
	} else {
		say("%s: Read_Local_Name failed (%d)", when, st);
	}
	st = cmd(HCI_READ_BD_ADDR, NULL, 0, 1000, r, &n);
	if (st == 0 && n >= 6) {
		static const uint8_t zero[6];
		const char *kind = "set (bytes not shown)";

		if (!memcmp(r, zero, 6))
			kind = "zero";
		/* Broadcom ROM defaults put the chip number in the address, 43:34 here. */
		else if ((r[5] == 0x43 && r[4] == 0x34) || (r[2] == 0x43 && r[1] == 0x34))
			kind = "BCM default pattern (43:34)";
		say("%s: BD_ADDR %s", when, kind);
	} else {
		say("%s: Read_BD_ADDR failed (%d)", when, st);
	}
}

static int update_baud(unsigned int baud)
{
	uint8_t par[6] = { 0, 0, baud & 0xff, (baud >> 8) & 0xff,
			   (baud >> 16) & 0xff, (baud >> 24) & 0xff };
	int st = cmd(BRCM_UPDATE_BAUD, par, 6, 1000, NULL, NULL);

	if (st) {
		say("Update_UART_Baud_Rate %u: %s", baud, st < 0 ? "no answer" : "error");
		return -1;
	}
	if (set_baud(baud)) {
		say("tty: %u baud refused: %s", baud, strerror(errno));
		return -1;
	}
	sleep_ms(10);
	say("chip and host at %u baud", baud);
	return 0;
}

/* ---- patchram --------------------------------------------------------- */

static int download(const char *path)
{
	static uint8_t img[256 * 1024];
	struct stat st;
	size_t off, n;
	int f, recs = 0, s;
	uint16_t op = 0;
	long t0;

	f = open(path, O_RDONLY);
	if (f < 0 || fstat(f, &st) || st.st_size <= 0 ||
	    (size_t)st.st_size > sizeof(img)) {
		say("patch %s: cannot read", path);
		if (f >= 0)
			close(f);
		return -1;
	}
	n = read(f, img, st.st_size);
	close(f);
	if (n != (size_t)st.st_size)
		return -1;
	/* Check the framing first: opcode(2) length(1) data, to the end. */
	for (off = 0; off + 3 <= n; off += 3 + img[off + 2]) {
		op = img[off] | img[off + 1] << 8;
		recs++;
	}
	if (off != n || op != BRCM_LAUNCH_RAM) {
		say("patch %s: %zu bytes do not end in Launch_RAM records (last 0x%04x)",
		    path, n, op);
		return -1;
	}
	say("patch %s: %zu bytes, %d records", path, n, recs);
	if (dl_baud != 115200 && update_baud(dl_baud))
		return -1;
	s = cmd(BRCM_DOWNLOAD_MINI, NULL, 0, 1000, NULL, NULL);
	if (s) {
		say("Download_Minidriver: %s", s < 0 ? "no answer" : "error");
		return -1;
	}
	sleep_ms(100);
	t0 = now_ms();
	for (off = 0, recs = 0; off < n; off += 3 + img[off + 2], recs++) {
		op = img[off] | img[off + 1] << 8;
		s = cmd(op, img + off + 3, img[off + 2], 5000, NULL, NULL);
		if (s < 0 && op == BRCM_LAUNCH_RAM) {
			say("Launch_RAM: no Command Complete in 5 s, going on");
			s = 0;
		}
		if (s) {
			say("record %d (0x%04x, %u bytes): %s", recs, op, img[off + 2],
			    s < 0 ? "no answer in 5 s" : "error");
			return -1;
		}
	}
	say("patch: %d records in %ld ms at %u baud", recs, now_ms() - t0, dl_baud);
	/* Launch_RAM: the chip restarts at 115200. */
	if (set_baud(115200))
		return -1;
	sleep_ms(200);
	return 0;
}

/* ---- inquiry ---------------------------------------------------------- */

static int inquiry(int secs)
{
	uint8_t mode = 1;	/* results with RSSI */
	uint8_t par[5] = { 0x33, 0x8b, 0x9e, 0, 0 };	/* GIAC */
	int i, len = (secs * 100 + 127) / 128, st;

	if (len < 1)
		len = 1;
	if (len > 0x30)
		len = 0x30;
	par[3] = len;
	cmd(HCI_WRITE_INQUIRY_MODE, &mode, 1, 1000, NULL, NULL);
	inq_results = inq_done = inq_nrssi = 0;
	st = cmd(HCI_INQUIRY, par, 5, 1000, NULL, NULL);
	if (st) {
		say("Inquiry: %s", st < 0 ? "no Command Status" : "error");
		return -1;
	}
	st = wait_cc(0, len * 1280 + 3000, NULL, NULL);
	if (!inq_done) {
		say("Inquiry: no Inquiry Complete");
		return -1;
	}
	printf("bt-hci %6ld ms: inquiry %.2f s: %d answers, RSSI", now_ms(),
	       len * 1.28, inq_results);
	for (i = 0; i < inq_nrssi; i++)
		printf(" %d", inq_rssi[i]);
	printf(" (addresses not shown)\n");
	return st ? -1 : 0;
}

/* ---- main ------------------------------------------------------------- */

static void usage(void)
{
	fprintf(stderr, "usage: bt-hci [-d tty] [-p file.hcd] [-b dl_baud] [-B baud] [-i secs] [-n] [-k] [-v]\n");
	exit(2);
}

static int finish(int rc)
{
	if (fd >= 0)
		close(fd);
	if (!no_rfkill && !keep_on && rfkill_state[0]) {
		set_rfkill(0);
		say("rfkill blocked (BT_EN low)");
	}
	say("RESULT %s (exit %d)", rc ? "FAIL" : "ok", rc);
	return rc;
}

int main(int argc, char **argv)
{
	int c, i, ok;

	clock_gettime(CLOCK_MONOTONIC, &t_start);
	while ((c = getopt(argc, argv, "d:p:b:B:i:nkv")) != -1) {
		switch (c) {
		case 'd': tty_path = optarg; break;
		case 'p': hcd_path = optarg; break;
		case 'b': dl_baud = strtoul(optarg, NULL, 10); break;
		case 'B': end_baud = strtoul(optarg, NULL, 10); break;
		case 'i': inq_secs = atoi(optarg); break;
		case 'n': no_rfkill = 1; break;
		case 'k': keep_on = 1; break;
		case 'v': verbose = 1; break;
		default: usage();
		}
	}
	if (optind != argc || dl_baud < 115200 || dl_baud > 4000000 ||
	    (end_baud && (end_baud < 115200 || end_baud > 4000000)) ||
	    inq_secs < 0 || inq_secs > 30)
		usage();

	if (!no_rfkill) {
		if (!find_rfkill()) {
			say("no rfkill named bcm4334 (q20_bt=on? CONFIG_RFKILL?)");
			return finish(3);
		}
		set_rfkill(0);
		sleep_ms(60);
		if (set_rfkill(1)) {
			say("%s: cannot unblock: %s", rfkill_state, strerror(errno));
			return finish(3);
		}
		say("rfkill %s: power cycled (BT_EN low, high)", rfkill_state);
	}
	fd = open(tty_path, O_RDWR | O_NOCTTY | O_NONBLOCK);
	if (fd < 0) {
		say("%s: %s", tty_path, strerror(errno));
		return finish(3);
	}
	if (set_baud(115200)) {
		say("%s: 115200 8N1 RTS/CTS refused: %s", tty_path, strerror(errno));
		return finish(3);
	}
	flush_in();
	say("%s: 115200 8N1 RTS/CTS", tty_path);

	if (hci_reset(10))
		return finish(4);
	local_info("ROM");

	if (hcd_path) {
		if (download(hcd_path))
			return finish(5);
		if (hci_reset(5))
			return finish(6);
		local_info("patched");
	}
	if (end_baud && end_baud != 115200) {
		uint8_t r[16];
		int n;

		if (update_baud(end_baud))
			return finish(7);
		for (i = 0, ok = 0; i < 20; i++)
			if (cmd(HCI_READ_LOCAL_VERSION, NULL, 0, 500, r, &n) == 0)
				ok++;
		say("%u baud: %d of 20 Read_Local_Version answered", end_baud, ok);
		if (ok != 20)
			return finish(7);
	}
	if (inq_secs && inquiry(inq_secs))
		return finish(8);
	return finish(0);
}
