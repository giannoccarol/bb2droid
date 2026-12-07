/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */
/*
 * start-test.c — a program for start-emu.py: one pre-initialiser, two constructors, two
 * destructors and a main() that reports what it was given. mark() is an import that the
 * emulator records; the program is never run on a phone.
 */
extern void mark(int value);
extern int atexit(void (*function)(void));

static void pre_initialiser(void) { mark(1); }
__attribute__((section(".preinit_array"), used))
static void (*const pre_initialiser_entry)(void) = pre_initialiser;

__attribute__((constructor(101))) static void constructor_first(void) { mark(2); }
__attribute__((constructor(102))) static void constructor_second(void) { mark(3); }
__attribute__((destructor(101))) static void destructor_first(void) { mark(4); }
__attribute__((destructor(102))) static void destructor_second(void) { mark(5); }

static void at_exit(void) { mark(6); }

int main(int argc, char **argv, char **envp)
{
    int index;

    mark(100 + argc);
    for (index = 0; index < argc; index++) {
        mark(1000 + argv[index][0]);
    }
    mark(argv[argc] == 0 ? 200 : 201);
    for (index = 0; envp[index] != 0; index++) {
        mark(2000 + envp[index][0]);
    }
    atexit(at_exit);
    return 40 + argc;
}
