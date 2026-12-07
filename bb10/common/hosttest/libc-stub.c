/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */
/*
 * libc-stub.c — a stand-in shared library for linking start-test.c without the BB10 SDK. It only
 * has to define the names; start-emu.py replaces every import with its own model, so none of
 * this code runs.
 */
int errno;
void _init_libc(void) { }
int atexit(void (*function)(void)) { (void)function; return 0; }
void exit(int status) { (void)status; for (;;) { } }
void mark(int value) { (void)value; }
