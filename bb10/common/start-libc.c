/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */
/*
 * start-libc.c — the C half of the project's own start-up code (see start.S and README.md).
 *
 * bb2droid_start_libc() takes the initial stack block and the run-time linker's exit function
 * from _start, hands the process over to the phone's C library, runs the executable's
 * constructors, calls main() and passes its result to exit().
 *
 * The file includes no header on purpose: it is compiled with -nostdinc, so nothing from the
 * BB10 SDK can enter the object. The five declarations below are the whole interface to the C
 * library, which is resolved at run time against the phone's own libc.so.3.
 */

typedef void (*bb2droid_function)(void);

/* Exported by libc.so.3. Stores argc, argv, the environment and the auxiliary vector for the
 * library, sets the library up for the process and registers exit_function (if not null) to be
 * called at exit. */
extern void _init_libc(int argc, char **argv, char **envp, void *auxv, bb2droid_function exit_function);
extern int atexit(bb2droid_function function);              /* ISO C */
extern void exit(int status) __attribute__((noreturn));     /* ISO C */
extern int errno;                                           /* the main thread's errno object */

extern int main(int argc, char **argv, char **envp, void *auxv);

/* Bounds of the three arrays of function pointers, defined by the linker script. */
#define BB2DROID_HIDDEN __attribute__((visibility("hidden")))
extern bb2droid_function __preinit_array_start[] BB2DROID_HIDDEN, __preinit_array_end[] BB2DROID_HIDDEN;
extern bb2droid_function __init_array_start[] BB2DROID_HIDDEN, __init_array_end[] BB2DROID_HIDDEN;
extern bb2droid_function __fini_array_start[] BB2DROID_HIDDEN, __fini_array_end[] BB2DROID_HIDDEN;

/* The number of entries is computed from the addresses as integers: a compiler may assume that
 * two different arrays never share an address, and for an empty array start and end do. */
static unsigned long entries(bb2droid_function *start, bb2droid_function *end)
{
    return ((unsigned long)end - (unsigned long)start) / sizeof(bb2droid_function);
}

/* Destructors run in reverse order, after the functions that main() registered with atexit(). */
static void run_fini_array(void)
{
    unsigned long count = entries(__fini_array_start, __fini_array_end);

    while (count > 0) {
        __fini_array_start[--count]();
    }
}

BB2DROID_HIDDEN __attribute__((noreturn))
void bb2droid_start_libc(unsigned long *stack, bb2droid_function exit_function)
{
    int argc = (int)stack[0];
    char **argv = (char **)(stack + 1);
    char **envp = argv + argc + 1;
    char **cursor = envp;
    void *auxv;
    unsigned long count, index;

    while (*cursor != 0) {
        cursor++;
    }
    auxv = cursor + 1;

    _init_libc(argc, argv, envp, auxv, exit_function);

    count = entries(__preinit_array_start, __preinit_array_end);
    for (index = 0; index < count; index++) {
        __preinit_array_start[index]();
    }
    /* Registered before the constructors run, and only when there is something to run: an
     * executable without destructors then does not call atexit() at all. */
    if (entries(__fini_array_start, __fini_array_end) != 0) {
        atexit(run_fini_array);
    }
    count = entries(__init_array_start, __init_array_end);
    for (index = 0; index < count; index++) {
        __init_array_start[index]();
    }

    errno = 0;
    exit(main(argc, argv, envp, auxv));
}
