// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

/*
 * BlackBerry Classic (Q20) — q20-evread
 *
 *   q20-evread <input device name>
 *   q20-evread /<path>          open that file directly instead of searching by name (for tests: feed events
 *                               through a FIFO; on the phone, q20-evread /dev/input/eventN)
 *
 * Opens the /dev/input/event* device whose name (EVIOCGNAME) matches and writes "<code> <value>\n" in decimal to
 * standard output for every key event (EV_KEY) (value: 1 press, 0 release, 2 repeat). Every line is flushed at once.
 * Exits with 3, writing nothing, when there is no such device, and with 4 when reading ends (the device went away).
 *
 * Why not toolbox getevent: system/core/toolbox/getevent.c does not fflush after printf (the 12L source has
 * neither fflush nor setvbuf). When standard output is a pipe bionic collects whole blocks, so the shell gets a
 * line when the buffer fills, not when the key is pressed. Starting a new `getevent -c 1` for every press loses the
 * events between the close and the open.
 *
 * This tool opens the device read-only and only reads (no EVIOCGRAB). The only thing it writes is standard output.
 */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <signal.h>
#include <sys/prctl.h>
#include <unistd.h>

static int open_by_name(const char *want)
{
	DIR *d = opendir("/dev/input");
	struct dirent *e;
	int fd = -1;

	if (!d)
		return -1;
	while ((e = readdir(d)) != NULL) {
		char path[300];
		char name[128];

		if (strncmp(e->d_name, "event", 5) != 0)
			continue;
		snprintf(path, sizeof(path), "/dev/input/%s", e->d_name);
		fd = open(path, O_RDONLY | O_CLOEXEC);
		if (fd < 0)
			continue;
		memset(name, 0, sizeof(name));
		if (ioctl(fd, EVIOCGNAME(sizeof(name) - 1), name) >= 0 && strcmp(name, want) == 0)
			break;
		close(fd);
		fd = -1;
	}
	closedir(d);
	return fd;
}

int main(int argc, char **argv)
{
	struct input_event ev[16];
	int fd;

	pid_t parent = getppid();

	/*
	 * Die together with the parent (the shell of q20-keys.sh). This phone's 3.4 kernel has no cgroup v2, so init's
	 * `stop` could not kill the service's process group (libprocessgroup DoKillProcessGroupOnce kills nothing and
	 * returns 0 when it cannot open cgroup.procs) until init.classic.rc mounted a cgroup v1 hierarchy in its
	 * place. This keeps the process from staying behind and consuming events when only the shell is killed, by
	 * init or by hand, and is kept.
	 */
	prctl(PR_SET_PDEATHSIG, SIGKILL);
	if (getppid() != parent)
		return 6;
	if (argc != 2 || argv[1][0] == '\0') {
		fprintf(stderr, "usage: q20-evread <input device name>\n");
		return 2;
	}
	if (argv[1][0] == '/')
		fd = open(argv[1], O_RDONLY | O_CLOEXEC);
	else
		fd = open_by_name(argv[1]);
	if (fd < 0)
		return 3;
	/* Line-buffered even when standard output is a pipe (a safeguard on top of the fflush below). */
	setvbuf(stdout, NULL, _IOLBF, 0);
	for (;;) {
		ssize_t n = read(fd, ev, sizeof(ev));
		ssize_t i;

		if (n < 0 && errno == EINTR)
			continue;
		if (n < (ssize_t)sizeof(ev[0])) {
			fprintf(stderr, "q20-evread: read returned %zd (errno %d)\n", n, n < 0 ? errno : 0);
			return 4;
		}
		for (i = 0; i < n / (ssize_t)sizeof(ev[0]); i++) {
			if (ev[i].type != EV_KEY)
				continue;
			if (printf("%u %d\n", (unsigned)ev[i].code, (int)ev[i].value) < 0)
				return 5;
		}
		if (fflush(stdout) != 0)
			return 5;
	}
}
