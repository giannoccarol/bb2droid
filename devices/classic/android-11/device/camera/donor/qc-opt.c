// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors

/*
 * BlackBerry Classic (Q20): libqc-opt, a stub for Q20_CAMERA_HAL=donor. /vendor/lib/libqc-opt.so
 *
 * Two donor libraries name libqc-opt.so in DT_NEEDED: libmmcamera_wavelet_lib.so, which imports perf_lock_acq and
 * perf_lock_rel from it, and libmmcamera_3a_bayer.so, which imports nothing. Without a file of that name neither loads,
 * and with them the daemon's frame processing and Bayer 3A. The donor's own libqc-opt.so (Qualcomm's performance lock
 * client) is not used: it is not in the reviewed file list, it asks Qualcomm's perf daemon (mpdecision/perfd, which
 * this phone does not run) to raise CPU and bus clocks, and it imports ICU 53 symbols that Android 11 does not have.
 *
 * Prototypes as the callers use them (the perf lock client of that generation):
 *   int perf_lock_acq(int handle, int duration, int list[], int numArgs)   returns a lock handle
 *   int perf_lock_rel(int handle)                                          returns 0 on success
 * Both return 0 here: no lock is taken, so the CPU governor decides the clocks, as for everything else.
 */

int perf_lock_acq(int handle, int duration, int list[], int numArgs)
{
    (void)handle;
    (void)duration;
    (void)list;
    (void)numArgs;
    return 0;
}

int perf_lock_rel(int handle)
{
    (void)handle;
    return 0;
}
