// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
/*
 * First-stage /init of the minimal kernel configuration (q20_defconfig) for
 * the BlackBerry Classic.
 *
 * No libc: the build container only has the kernel cross compiler.  The
 * program proves that the kernel reached user space, leaves marker lines in
 * the kernel log (and so in the RAM console), then asks for a restart, which
 * on this board is an AP watchdog bite back into BB10.
 *
 * Kernel command line:
 *   q20init.hold=<seconds>   stay up this long before restarting (default 20,
 *                            0 = restart at once, max 3600)
 *   q20init.halt             never restart; just keep logging (the kernel
 *                            watchdog driver keeps petting, or with
 *                            msm_watchdog.enable=0 the 55 s bite ends it)
 *
 * Build: arm-linux-gnueabi-gcc -march=armv7-a -marm -Os -ffreestanding
 *        -fno-stack-protector -nostdlib -static -o init q20-init.c
 */
typedef unsigned int u32;

static long sys(long nr, long a, long b, long c, long d, long e)
{
	register long r7 __asm__("r7") = nr;
	register long r0 __asm__("r0") = a;
	register long r1 __asm__("r1") = b;
	register long r2 __asm__("r2") = c;
	register long r3 __asm__("r3") = d;
	register long r4 __asm__("r4") = e;

	__asm__ volatile("svc 0" : "+r"(r0)
			 : "r"(r7), "r"(r1), "r"(r2), "r"(r3), "r"(r4)
			 : "memory");
	return r0;
}

#define NR_read		3
#define NR_write	4
#define NR_open		5
#define NR_close	6
#define NR_mknod	14
#define NR_mount	21
#define NR_sync		36
#define NR_mkdir	39
#define NR_reboot	88
#define NR_nanosleep	162

#define O_RDONLY	0
#define O_WRONLY	1
#define S_IFCHR		0020000

static int kmsg = -1;

static unsigned slen(const char *s)
{
	unsigned n = 0;

	while (s[n])
		n++;
	return n;
}

static void put(const char *s)
{
	if (kmsg >= 0)
		sys(NR_write, kmsg, (long)s, slen(s), 0, 0);
}

static void put_u(const char *prefix, unsigned v)
{
	char buf[96];
	char num[12];
	unsigned i = 0, j = 0;

	while (prefix[i] && i < 70) {
		buf[i] = prefix[i];
		i++;
	}
	do {
		/* v / 10 by reciprocal multiply: no libgcc division helper */
		unsigned q = (unsigned)(((unsigned long long)v * 0xCCCCCCCDu) >> 35);

		num[j++] = '0' + (v - q * 10);
		v = q;
	} while (v && j < sizeof(num));
	while (j)
		buf[i++] = num[--j];
	buf[i++] = '\n';
	buf[i] = 0;
	put(buf);
}

static void sleep_s(unsigned s)
{
	long ts[2];

	ts[0] = s;
	ts[1] = 0;
	sys(NR_nanosleep, (long)ts, 0, 0, 0, 0);
}

/* Returns a pointer just past "key" in the command line, or 0. */
static const char *find(const char *line, const char *key)
{
	unsigned kl = slen(key);
	const char *p = line;

	while (*p) {
		unsigned i = 0;

		while (i < kl && p[i] == key[i])
			i++;
		if (i == kl && (p == line || p[-1] == ' '))
			return p + kl;
		p++;
	}
	return 0;
}

void q20_main(void)
{
	static char cmdline[2048];
	unsigned hold = 20, t, tick = 0;
	int halt = 0, fd;
	long n;

	sys(NR_mkdir, (long)"/dev", 0755, 0, 0, 0);
	sys(NR_mkdir, (long)"/proc", 0755, 0, 0, 0);
	sys(NR_mknod, (long)"/dev/kmsg", S_IFCHR | 0600, (1 << 8) | 11, 0, 0);
	kmsg = sys(NR_open, (long)"/dev/kmsg", O_WRONLY, 0, 0, 0);

	put("<1>Q20-INIT: user space reached (first-stage init)\n");

	if (sys(NR_mount, (long)"proc", (long)"/proc", (long)"proc", 0, 0) == 0) {
		fd = sys(NR_open, (long)"/proc/cmdline", O_RDONLY, 0, 0, 0);
		if (fd >= 0) {
			const char *v;

			n = sys(NR_read, fd, (long)cmdline, sizeof(cmdline) - 1, 0, 0);
			if (n < 0)
				n = 0;
			cmdline[n] = 0;
			sys(NR_close, fd, 0, 0, 0, 0);

			v = find(cmdline, "q20init.hold=");
			if (v) {
				hold = 0;
				while (*v >= '0' && *v <= '9' && hold < 3600)
					hold = hold * 10 + (*v++ - '0');
				if (hold > 3600)
					hold = 3600;
			}
			if (find(cmdline, "q20init.halt"))
				halt = 1;
		}
	} else {
		put("<1>Q20-INIT: mounting /proc failed, using defaults\n");
	}

	put_u("<1>Q20-INIT: hold seconds = ", hold);
	for (t = 0; halt || t < hold; t++) {
		sleep_s(1);
		/* every second for 10 s, then every 10 s (no modulo: no libgcc) */
		if (t < 10 || ++tick == 10) {
			tick = 0;
			put_u("<1>Q20-INIT: alive, t = ", t + 1);
		}
	}

	put("<1>Q20-INIT: requesting restart (AP watchdog bite)\n");
	sys(NR_sync, 0, 0, 0, 0, 0);
	/* LINUX_REBOOT_MAGIC1, MAGIC2, CMD_RESTART */
	sys(NR_reboot, 0xfee1dead, 672274793, 0x01234567, 0, 0);

	put("<1>Q20-INIT: reboot() returned\n");
	for (;;)
		sleep_s(3600);
}

__asm__(".text\n"
	".global _start\n"
	".type _start, %function\n"
	"_start:\n"
	"	mov	fp, #0\n"
	"	bl	q20_main\n"
	"1:	b	1b\n");
