# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""What the installer knows about the one supported phone and firmware build.

BlackBerry Classic (SQC100-1), BB10 10.3.3.3216. The two stock programs below are the ones the
watchdog tool is tied to; their size and SHA-256 are the same values as in
devices/classic/bb10/tzwdt-firmware-profile.h (a host test compares the two files). A phone
whose copies differ runs another firmware build, and the installer refuses it. There is no
option to override that.
"""

DEVICE = 'classic'

# name under /proc/boot -> (size in bytes, SHA-256)
FIRMWARE = {
    'bide-msm8x60': (99874, '3e5cf92eec8fda522597a9c5d378072477019713ce2d3f5064d5b7e512e89c50'),
    'trustzone-msm8x60': (49980, 'b36192c3579384192b99585d362df4ed02bacc86080d486a6eaf8b5f62b8db4e'),
}

# BB10's own Wi-Fi, Bluetooth and GPU files that Android takes, as they are in BB10 10.3.3.3216.
# None of them may be passed on (the Wi-Fi and Bluetooth files are BlackBerry's and Broadcom's; the
# GPU file has no licence that allows it), so no release carries them: the installer has the phone
# copy them into the card's firmware area (installer/phone/firmware.sh), and they never pass
# through the computer. Android reads them from there at boot and checks them against the same
# values (the vendor image's list).
#   slot -> ((variant, size in bytes, SHA-256), ...), in the order of the firmware area
#   wifi-fw    /lib/firmware/bcm/firmware_bcm4334.bin
#   wifi-cal   /lib/firmware/bcm/bcm_cfg_bcm4334_<variant>.ini: the Wi-Fi calibration (NVRAM) text.
#              The stock image carries one per hardware variant and BB10 links the one the phone
#              needs into /var/wlan/. Listed are the five variants of the Classic in BB10 10.3.3.3216.
#              They differ in one line only, a comment with a revision number: the values the chip
#              gets are the same on every Classic
#   bt-patch   /lib/firmware/bluetooth/BCM_BCM4334_R044_Nevada.hcd
#   gpu-pm4p5  /usr/lib/graphics/msm8960/pm4_microcode_a225_v2.fw: the Adreno 225 PM4 microcode
#              for MSM8960 chips of patch level 5, which the kernel's GPU driver (kgsl) asks for
#              as a225p5_pm4.fw. The kernel image does not hold it, so this copy (the same
#              bytes) is its only source. kgsl asks for it only when the chip id it is given
#              says patch level 5; the Classic's kernel gives 2.2.0.6 by default, which takes
#              a225_pm4.fw and a225_pfp.fw, built into the kernel. So it is used only when the
#              kernel switch board_q20_gpu.chipid is changed to give patch level 5 (a test aid:
#              0x02020005, or 0, which makes kgsl read the chip's own value)
# A file that is missing or matches no entry is not copied: Android then runs without Wi-Fi, or
# with Bluetooth on the chip's own firmware; without gpu-pm4p5 nothing changes unless that
# switch is changed. tools/wifi-diagnostics/stage-wifi-firmware.sh (the Wi-Fi and Bluetooth
# files) and the device tree's list (all of them) hold the same values (a host test compares
# them).
# A slot is added at the end only, so that the files before it keep their places in the area.
RADIO = {
    'wifi-fw': (('-', 402240, '88b544951be2bbea9c50177ef8cb86480235301d1015e1e63ac14ddd4360b48a'),),
    'wifi-cal': (('classicrow_7', 1831, '87f76029ea4899fdf42819d473dad524ba968a509c17cff8f040a30c1c942225'),
                 ('classicna_7', 1831, 'a427484a5bca7ec09e8ce5907b2c0094e48b9e82506afe09697276b3bf5a25df'),
                 ('classicatt_7', 1831, 'dff0ce5c7588bdba39ee49003b4b060e4ac9dc1da57a632f08603a8dd574f1bb'),
                 ('classicvzw_7', 1831, 'da7c071197c573ff698974e3b3bd8a4333c6992001288cf13dbeecf3ea953133'),
                 ('classicvzwnc_7', 1831, '04456394b09e2a887ddb8261d203038e254a4ba96afebaa79c3c2295ad4a7067')),
    'bt-patch': (('-', 55295, '99856a92be72df50df6bf67a675073ed1a7eb950de1f2b5ef33fd6635db5d460'),),
    'gpu-pm4p5': (('-', 9220, '096a8abaf484e74a4f084d3cdd396cc2809d7f89cee3f25645a629a845ea37cf'),),
}
RADIO_SLOTS = ('wifi-fw', 'wifi-cal', 'bt-patch', 'gpu-pm4p5')
# The last slot of the firmware area is not a BB10 file: the boot chooser's marker key, which Android
# needs to answer the chooser's attempt marker (bb10/boot-chooser/README.md, "Card markers"). The
# key is made on the phone and is a secret of it, so the installer knows no value for it and sends
# no pin: the phone-side script fills the slot from state/marker.key and answers with a state
# only. Android copies it from the area into its own data at boot (q20-boot.sh
# marker-key-import), also after its data was reset.
KEY_SLOT = 'marker-key'


def radio_pins():
    """The pins as arguments for the phone-side script: <slot>=<sha256>:<size>, one per known file."""
    return ['%s=%s:%d' % (slot, sha256, size) for slot in RADIO_SLOTS for _variant, size, sha256 in RADIO[slot]]


# The Adreno 225 user-space driver (fork): the ten files Android's GPU path needs. Their source states no licence
# that allows passing them on, so no published image carries them: the installer fetches each from the source and
# commit the build fetches it from (devices/classic/android/graphics/fetch-blobs.sh) and takes it only with the
# size and SHA-256 below, which are those of the build's list (proprietary-files-graphics.txt) and of the list
# Android checks the files against at boot (the device tree's gpu-driver/q20-gpu-driver.txt); host tests compare
# the three. eglsubAndroid.so is taken from the later commit, where the source publishes it with the one string
# changed that the build changes itself (patch-blobs.sh): the same bytes.
# The files go into the firmware area after the slots above, each compressed with gzip
# (installer/lib/gpudriver.py); a slot is added at the end only.
GPU_DRIVER_SOURCE = 'https://raw.githubusercontent.com/AdrianDC/proprietary_vendor_sony/%s/blue-common/proprietary/%s'
_C_ORIG = 'd982f4e25dee89e48dd6f3f1705a970b2c084107'
_C_18 = '9f5a81ba2ec1a3f95e5869678ee7ea0fedbc794a'
# (slot, file name, size, sha256, commit of the source, path in the source)
GPU_DRIVER = (
    ('adreno-egl', 'libEGL_adreno.so', 153724,
     '67c2403531305cbcae9992c3ea7b347c33a4254c48c14c3b2d09631f75e4728d', _C_ORIG, 'vendor/lib/egl/libEGL_adreno.so'),
    ('adreno-gles2', 'libGLESv2_adreno.so', 1009168,
     'e517b3cfb189c504caf6d66f04ffe22808d7f756f302fc7c757dbb2d5ff707a0', _C_ORIG, 'vendor/lib/egl/libGLESv2_adreno.so'),
    ('adreno-gles1', 'libGLESv1_CM_adreno.so', 202132,
     'ccf713b8608fbe82174102ab5354323cb3b34f13ca009551bbb8929c65bc282f', _C_ORIG, 'vendor/lib/egl/libGLESv1_CM_adreno.so'),
    ('adreno-eglsub', 'eglsubAndroid.so', 38128,
     'f5fafdd1d7ba712d321083accd90ded4e0889f59758a934a9e191ff0d7984873', _C_18, 'vendor/lib/egl/eglsubAndroid.so'),
    ('adreno-q3d', 'libq3dtools_adreno.so', 558712,
     '079a0360cfd1dbbdb7946acba008208befdc6d86311fd32c5daeb03b8fcb5cbc', _C_ORIG, 'vendor/lib/egl/libq3dtools_adreno.so'),
    ('adreno-s3d', 'libGLESv2S3D_adreno.so', 66756,
     'eba2b41d2205fcb5a793eac20e7237dac0efab64e721bcae0897e95b308c740d', _C_ORIG, 'vendor/lib/egl/libGLESv2S3D_adreno.so'),
    ('adreno-gsl', 'libgsl.so', 63060,
     '33c4dc4fe91785091df6ad5ba35aae923ddc5d79463facedcb54d42dbfe051bb', _C_ORIG, 'vendor/lib/libgsl.so'),
    ('adreno-utils', 'libadreno_utils.so', 5252,
     'ee7ff1371b107ffb3031c566ee61e87e4a1feadc4949fae05bb2979c388d0461', _C_ORIG, 'vendor/lib/libadreno_utils.so'),
    ('adreno-sc', 'libsc-a2xx.so', 1555644,
     '7651483b696c22396f3886e1c10c61549c278017b3fd83046ba9f8a33b1e3847', _C_ORIG, 'vendor/lib/libsc-a2xx.so'),
    ('adreno-stl', 'libstlport.so', 243260,
     '977a9eb08e014b6c67f8f79778e81ff2a6705c8397ac6290faf21bc67739e119', _C_18, 'vendor/lib/libstlport.so'),
)


# Refusal thresholds. Both are estimates, not measured limits.
MIN_BATTERY_PCT = 30
MIN_FREE_KB = 32 * 1024

# Addresses of BB10's USB networking: the phone is always .1 and gives the computer .2.
PHONE_ADDRESS = '169.254.0.1'
HOST_ADDRESS = '169.254.0.2'
