// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

/*
 * BlackBerry Classic (Q20) — q20-entropy
 *
 *   q20-entropy load    early in boot, once /data is mounted: give the kernel the seed the last boot left
 *   q20-entropy save    once boot has completed and at shutdown: leave a new seed for the next boot
 *
 * Why: this board has no hardware random number generator the kernel uses (no /dev/hw_random), and the 3.4 kernel
 * counts one bit per CPU for every second, or every 1024 interrupts, until its "nonblocking" pool has 129 of them
 * (drivers/char/random.c, add_interrupt_randomness and credit_entropy_bits). Until then getrandom() without
 * GRND_NONBLOCK sleeps (the kernel of this project has the system call, backported), and so does every program that
 * waits for /dev/random to become readable before it reads /dev/urandom. One boot spent 47.9 seconds there, in
 * init.rc's "vdc keymaster earlyBootEnded": keystore2 and KeyMint ask for random bytes, and init waits for them.
 *
 * The seed: /data/vendor/q20-entropy/seed, 512 bytes from /dev/urandom, root, mode 0600. The folder is made by
 * init (init.classic.rc, post-fs-data); this tool only replaces the file in it.
 *
 * load, in this order:
 *   1. read the seed. It is used only when it is a regular file of exactly 512 bytes, owned by root, mode 0600.
 *      Without such a file nothing is done: that boot waits for the kernel as before.
 *   2. write() it to /dev/urandom. That mixes it into the pools /dev/urandom reads from and counts nothing.
 *   3. read 512 new bytes from /dev/urandom, which now depend on the old seed and on what this boot has gathered,
 *      and put them in the seed's place: temporary file, fsync, rename, fsync of the folder.
 *   4. only when 3 succeeded: RNDADDENTROPY with the old seed and a count of 512 bits, then one read from
 *      /dev/urandom, which makes the kernel move the counted bits into the nonblocking pool and declare it
 *      initialised.
 * The seed is replaced before it is counted, so the same seed is never counted in two boots: when the power goes
 * between 3 and 4 the next boot counts the new one, once. When the new seed cannot be written (card read-only or
 * full) the old one stays mixed in from step 2 and nothing is counted.
 *
 * Security weakening: the kernel is told that the seed is secret, and the seed is a file on the card. /data is not
 * encrypted in the plain configuration, so whoever reads the card in another device while the phone is off reads
 * the seed the next boot will count. The pool of that boot then starts from a value they know plus the little the
 * boot has gathered by then (the interrupt timings of some ten seconds), instead of waiting until the kernel has
 * counted enough of its own; keys made early in that boot (the per-boot keys of keystore2) are that much easier to
 * guess for them. They gain nothing about earlier boots or about what the phone gathers afterwards, and with the
 * card in hand they already have all of /data. Someone who cannot read the card gains nothing.
 *
 * Every action writes one line to the kernel log, prefix "q20-entropy:". No byte of a seed is ever logged.
 * Exit status: 0 also when there was nothing to do; 1 when an action that should have worked failed; 2 usage.
 */
#include <errno.h>
#include <fcntl.h>
#include <linux/random.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/types.h>
#include <unistd.h>
#ifdef __BIONIC__
#include <sys/system_properties.h>
#endif

/* The folder can be changed when the file is compiled for a test on a computer (-DSEED_DIR=...). */
#ifndef SEED_DIR
#define SEED_DIR "/data/vendor/q20-entropy"
#endif
#define SEED_FILE SEED_DIR "/seed"
#define SEED_TMP SEED_DIR "/seed.tmp"
#define SEED_BYTES 512

/*
 * What the kernel is told the seed is worth: one bit per byte, 512 bits.
 * - It is an eighth of what the seed nominally holds. The seed is 512 bytes of the kernel's own generator, taken
 *   after the old seed was mixed in (load) or after the pool was initialised (save refuses before that), so it is
 *   as hard to guess as that generator's state. systemd-random-seed and SeedRNG count eight bits per byte.
 * - It cannot be much less and still help. The count goes to the input pool; a read from /dev/urandom then moves
 *   what is there, less a reserve of 128 bits, to the nonblocking pool, which is initialised once it has received
 *   more than 128 bits (random.c: xfer_secondary_pool, account, credit_entropy_bits). 256 bits would move exactly
 *   128 and depend on what the interrupts had added; 512 move 384.
 */
#define CREDIT_BITS 512
/* The read that makes the kernel move them: more bits than the nonblocking pool can hold credit for before it
 * is initialised, and no more than the 128 bytes one transfer carries. */
#define KICK_BYTES 64

#ifndef GRND_NONBLOCK
#define GRND_NONBLOCK 0x0001
#endif

static void say(const char *format, ...)
{
	char line[256];
	va_list ap;
	int fd, n;

	n = snprintf(line, sizeof(line), "q20-entropy: ");
	va_start(ap, format);
	vsnprintf(line + n, sizeof(line) - n - 1, format, ap);
	va_end(ap);
	strcat(line, "\n");
	/* One write per line: the kernel log takes each write as one record. */
	fd = open("/dev/kmsg", O_WRONLY | O_CLOEXEC);
	if (fd < 0 || write(fd, line, strlen(line)) < 0)
		fputs(line, stderr);
	if (fd >= 0)
		close(fd);
}

/* Buffers that held a seed are cleared before the tool ends; volatile keeps the compiler from dropping it. */
static void wipe(void *p, size_t n)
{
	volatile unsigned char *b = p;

	while (n--)
		*b++ = 0;
}

static int read_all(int fd, unsigned char *buf, size_t n)
{
	while (n) {
		ssize_t r = read(fd, buf, n);

		if (r < 0 && errno == EINTR)
			continue;
		if (r <= 0)
			return -1;
		buf += r;
		n -= r;
	}
	return 0;
}

static int write_all(int fd, const unsigned char *buf, size_t n)
{
	while (n) {
		ssize_t w = write(fd, buf, n);

		if (w < 0 && errno == EINTR)
			continue;
		if (w <= 0)
			return -1;
		buf += w;
		n -= w;
	}
	return 0;
}

/*
 * Is /data the card? "q20-boot.sh data-check" has just said so in vendor.q20.data_state (init.classic.rc runs it
 * right before this tool, and setprop returns only when init has stored the value): sd = the card's partition,
 * sd-encrypted = the dm-crypt device over it. Every other value, and none, means a tmpfs or no /data at all, where
 * a seed is neither read nor kept. The reason is returned for the log.
 */
static int data_is_card(char *state, size_t n)
{
#ifdef __BIONIC__
	char value[PROP_VALUE_MAX] = "";

	__system_property_get("vendor.q20.data_state", value);
	snprintf(state, n, "%s", value[0] ? value : "unset");
	return !strcmp(value, "sd") || !strcmp(value, "sd-encrypted");
#else
	/* A test on a computer has no properties; SEED_DIR points into its own folder. */
	snprintf(state, n, "test");
	return 1;
#endif
}

/*
 * Has the kernel initialised the nonblocking pool? 1 yes, 0 no, -1 it cannot be asked (a kernel without
 * getrandom(), or a filter that refuses it). The byte that is read is thrown away.
 */
static int pool_ready(void)
{
#ifdef SYS_getrandom
	unsigned char byte;
	long r = syscall(SYS_getrandom, &byte, 1, GRND_NONBLOCK);

	if (r == 1)
		return 1;
	if (r < 0 && errno == EAGAIN)
		return 0;
#endif
	return -1;
}

static const char *ready_word(int ready)
{
	return ready > 0 ? "initialised" : ready == 0 ? "NOT initialised" : "state unknown (no getrandom)";
}

/*
 * Put SEED_BYTES new bytes from /dev/urandom (random_fd) in the seed's place. The old file is gone and the new
 * one is on the card when this returns 0; on -1 the seed file is as it was (a temporary file may be left, which
 * the next attempt removes).
 */
static int write_new_seed(int random_fd)
{
	unsigned char fresh[SEED_BYTES];
	int fd, dir, ok;

	if (read_all(random_fd, fresh, sizeof(fresh)))
		return -1;
	/* Never write through something left under the temporary name: remove it and insist on making the file. */
	if (unlink(SEED_TMP) && errno != ENOENT) {
		wipe(fresh, sizeof(fresh));
		return -1;
	}
	fd = open(SEED_TMP, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
	if (fd < 0) {
		wipe(fresh, sizeof(fresh));
		return -1;
	}
	/* fchmod: the mode must not depend on the umask init hands down. */
	ok = !fchmod(fd, 0600) && !write_all(fd, fresh, sizeof(fresh)) && !fsync(fd);
	wipe(fresh, sizeof(fresh));
	if (close(fd))
		ok = 0;
	if (ok && rename(SEED_TMP, SEED_FILE))
		ok = 0;
	if (!ok) {
		int saved = errno;

		unlink(SEED_TMP);
		errno = saved;
		return -1;
	}
	/* The rename is on the card only when the folder is. Without this a power cut could bring the old seed back. */
	dir = open(SEED_DIR, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
	if (dir < 0)
		return -1;
	ok = !fsync(dir);
	close(dir);
	return ok ? 0 : -1;
}

/* Read the seed into buf. 0 when it was read; otherwise -1 and the reason, for the log, in *why. */
static int read_seed(unsigned char *buf, const char **why)
{
	struct stat st;
	int fd = open(SEED_FILE, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);

	if (fd < 0) {
		*why = errno == ENOENT ? "no seed file" : "the seed file cannot be opened";
		return -1;
	}
	*why = NULL;
	if (fstat(fd, &st))
		*why = "the seed file cannot be examined";
	else if (!S_ISREG(st.st_mode))
		*why = "the seed is not a regular file";
	else if (st.st_uid != 0)
		*why = "the seed file is not owned by root";
	else if ((st.st_mode & 07777) != 0600)
		*why = "the seed file's mode is not 0600";
	else if (st.st_size != SEED_BYTES)
		*why = "the seed file has the wrong size";
	else if (read_all(fd, buf, SEED_BYTES))
		*why = "the seed file cannot be read";
	close(fd);
	return *why ? -1 : 0;
}

static int do_load(void)
{
	/* What RNDADDENTROPY takes, struct rand_pool_info: entropy_count, buf_size, then the bytes. Its last member is
	 * a flexible array, so it is laid out by hand here. */
	int entropy[2 + SEED_BYTES / sizeof(int)];
	unsigned char *seed = (unsigned char *)&entropy[2];
	unsigned char kick[KICK_BYTES];
	const char *why;
	char state[32];
	int fd, before, after, status = 0;

	if (!data_is_card(state, sizeof(state))) {
		say("load: skipped, /data is not the card (vendor.q20.data_state=%s)", state);
		return 0;
	}
	before = pool_ready();
	if (read_seed(seed, &why)) {
		wipe(entropy, sizeof(entropy));
		say("load: nothing loaded, %s; the kernel pool is %s", why, ready_word(before));
		return 0;
	}
	fd = open("/dev/urandom", O_RDWR | O_CLOEXEC);
	if (fd < 0) {
		wipe(entropy, sizeof(entropy));
		say("load: /dev/urandom cannot be opened (errno %d)", errno);
		return 1;
	}
	/* Mixed in, not counted. Whatever happens below, the pool is no worse off than without the seed. */
	if (write_all(fd, seed, SEED_BYTES)) {
		say("load: the seed could not be mixed in (errno %d)", errno);
		status = 1;
	} else if (write_new_seed(fd)) {
		say("load: the seed was mixed in but NOT counted: its replacement could not be written (errno %d)", errno);
		status = 1;
	} else {
		entropy[0] = CREDIT_BITS;
		entropy[1] = SEED_BYTES;
		if (ioctl(fd, RNDADDENTROPY, entropy)) {
			say("load: the seed was replaced and mixed in but NOT counted: RNDADDENTROPY failed (errno %d)", errno);
			status = 1;
		} else {
			if (read_all(fd, kick, sizeof(kick)))
				say("load: the read after RNDADDENTROPY failed (errno %d)", errno);
			wipe(kick, sizeof(kick));
			after = pool_ready();
			say("load: seed of %d bytes counted as %d bits and replaced; the kernel pool was %s, is %s",
			    SEED_BYTES, CREDIT_BITS, ready_word(before), ready_word(after));
		}
	}
	wipe(entropy, sizeof(entropy));
	close(fd);
	return status;
}

static int do_save(void)
{
	char state[32];
	int fd, ready;

	if (!data_is_card(state, sizeof(state))) {
		say("save: skipped, /data is not the card (vendor.q20.data_state=%s)", state);
		return 0;
	}
	/* A seed is counted in full by the next boot, so none is taken from a pool the kernel has not initialised.
	 * A seed that is already there stays: it has not been counted yet. */
	ready = pool_ready();
	if (ready == 0) {
		say("save: skipped, the kernel pool is NOT initialised");
		return 0;
	}
	fd = open("/dev/urandom", O_RDONLY | O_CLOEXEC);
	if (fd < 0) {
		say("save: /dev/urandom cannot be opened (errno %d)", errno);
		return 1;
	}
	if (write_new_seed(fd)) {
		say("save: the seed could not be written (errno %d)", errno);
		close(fd);
		return 1;
	}
	close(fd);
	say("save: new seed of %d bytes written; the kernel pool is %s", SEED_BYTES, ready_word(ready));
	return 0;
}

int main(int argc, char **argv)
{
	if (argc == 2 && !strcmp(argv[1], "load"))
		return do_load();
	if (argc == 2 && !strcmp(argv[1], "save"))
		return do_save();
	fprintf(stderr, "usage: q20-entropy load|save\n");
	return 2;
}
