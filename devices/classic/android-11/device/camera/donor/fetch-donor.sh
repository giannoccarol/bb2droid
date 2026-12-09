#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# BlackBerry Classic (Q20): fetch the donor camera user space of Q20_CAMERA_HAL=donor (camera/donor/donor.mk).
#
#   fetch-donor.sh <output folder>            download what is missing, check every file, apply the patch below
#   fetch-donor.sh --verify <output folder>   no network, no writes: exit 0 only when every file is in place and
#                                             matches (donor.mk runs this at every build)
#
# What: the Qualcomm HAL1 camera stack of the Motorola Moto X 2013 (MSM8960DT, Android 5.1 package
# VZW_XT1060_5.1_LPA23.12-39.7) as TheMuppets publish it:
#   https://github.com/TheMuppets/proprietary_vendor_motorola, commit a4cfd5bd2147cba254e986d109063ec712070a99,
#   folder msm8960dt-common/proprietary/ (the camera files were last changed in 68f3b1c54204).
# These files belong to Motorola and Qualcomm. No licence lets anyone pass them on: they are never part of this
# repository, of a release, or of an image the project publishes (the standard flavour refuses donor). Whether you may
# download and use them is for you to decide. The script refuses an output folder inside a git work tree unless git
# ignores it there.
#
# Every file is checked against the sha256 below (the values of the reviewed list
# local/camera-donor/motorola-a4cfd5bd.sha256). A file already in place with the right sha256 is not downloaded again
# and never touched. A download goes to a scratch name first and replaces the file in place only after it matched; a
# download that does not match is deleted and the run fails. Running it again after a complete run changes nothing.
#
# One file is patched after its check: libmmcamera_frameproc.so allocates 0x80 bytes for each android::GraphicBuffer
# it creates (AltmAdapter::setupFBO and AltmAdapter::init: "movs r0, #0x80" before "blx operator new", then the
# constructor), while Android 11's GraphicBuffer is 152 bytes on 32-bit ARM (checked against the LineageOS 18.1
# headers). The shim constructor (camera/donor/shim_graphicbuffer.cpp) builds Android 11's object in that block, so
# the two immediates become 0x98 (152): file offsets 0x8a42 and 0x8e82, byte 0x80 -> 0x98 (Thumb "movs r0, #imm8" is
# imm8, 0x20). The original is checked first, then the patched result against its own sha256, and only then installed.
#
# Which files, and why (from the ELF dynamic sections and the library names in the binaries; nothing was run):
#   mm-qcamera-daemon            NEEDED liboemcamera, libmotcameracalibration; dlopen()s libmmcamera_frameproc,
#                                libmmcamera_statsproc31, libmmcamera_plugin, libmmcamera_tintless_wrapper and
#                                libchromatix_<sensor>_<mode> by name (and libC2D2, libmmgesture_services,
#                                libmmcamera_plugin.oem, all optional, none shipped)
#   camera.vendor.msm8960.so     the vendor HAL1 (SONAME camera.msm8960.so); NEEDED libmmcamera_interface,
#                                libmmjpeg_interface, libmotcameracalibration
#   statsproc31                  NEEDED image_stab; dlopen()s libmmcamera_3a_bayer (version field above 3) or
#                                libmmcamera_3a_legacy, so both are kept
#   3a_bayer                     NEEDED libAisAdapter (-> libAlAisLib, libAlAisTune, libAlAisWrap),
#                                libmot_sensorlistener, libqc-opt
#   frameproc                    NEEDED hdr_lib, wavelet_lib (-> libadsprpc, libqc-opt), libmot_drscene_detect,
#                                libmot_hdr, libmot_sensorlistener, libmot_sis
#   plugin                       NEEDED tintless_algo, tintless_wrapper
#   JPEG                         libmmjpeg_interface -> libimage-jpeg-enc-omx-comp, libmmstillomx (dlopen()s both
#                                OMX components) -> libimage-omx-common, libmmjpeg -> libgemini, libmercury;
#                                libimage-jpeg-dec-omx-comp -> libmmmpod
#   libmotcameracalibration      NEEDED libl6lencgain
#   chromatix                    the OV8820 tuning, the nearest public one to the Classic's OV8835. liboemcamera's
#                                OV8835 table asks for libchromatix_ov8835_{preview,default_video,video_hd,zsl}.so;
#                                donor.mk installs the OV8820 files under those names
# Not fetched:
#   libqc-opt.so                 NEEDED by wavelet_lib and 3a_bayer, but not in the reviewed list: our own stub
#                                (camera/donor/qc-opt.c) takes its place
#   libmmipl.so, libmmjps.so, libmmmpo.so    not NEEDED by, and not named in, any of the other files
#   libmmcamera_imx091.so                    Sony IMX091 sensor module, reached only through libmmcamera_<sensor>.so
#                                            for a sensor outside the daemon's built-in table
#   libVdlFaceDetection.so, VdlData.dat      face detection, dlopen()ed by frameproc with an error path; it reads its
#                                            data from the fixed path /system/lib/VdlData.dat, which this vendor-only
#                                            stack does not write. 8.4 MB. Their lines are kept below, commented out
#   the chromatix of the other 13 sensors    the Classic has none of them
#
# Needs: a POSIX sh, curl, dd, od, and sha256sum (or shasum).
set -eu

RAW=https://raw.githubusercontent.com
REPO=TheMuppets/proprietary_vendor_motorola
COMMIT=a4cfd5bd2147cba254e986d109063ec712070a99
DIR=msm8960dt-common/proprietary

# "<sha256 as published> <path>"
files() {
    cat <<'EOF'
# daemon and vendor HAL
d47003330221d3ddcd22087c569c9f65b0a47b5e6df85844388d55ee7dc9f622 bin/mm-qcamera-daemon
e1b637a80285ba91743f6e0fc12b61aa356de0a3f982cb8b38a01f2edabadc29 lib/hw/camera.vendor.msm8960.so
52ea9046c270ebcfb4d312d08a5d125a0c3408bf8a06f4afd01a8eba936ff5b6 lib/liboemcamera.so
72f88f2ad2d5762bbcbae521045c5f6e41cb59e183f637e5b9aa67bab6501f91 lib/libmmcamera_interface.so
9e135d23bfb090caa57bea1d682f8bd1f4c966a89059033a0af638fc05d0597f lib/libmotcameracalibration.so
0aa2dadc1368aa830d8240197c0c80020a34c3edb3b1c231963273bb0442353b lib/libl6lencgain.so
# statistics and 3A
91b35cef005a0e7d5b189ec0a931faeb77902f8c0b478f9ff851693579cfd1ae lib/libmmcamera_statsproc31.so
de59cc586711638667924ba1a2f131fcbb7cde48805411917674bcd8fbe5a1d4 lib/libmmcamera_image_stab.so
1e4d4cac8c8bc3bd98d98a01e39bd8013bd235024661bf26cd386dd18c454ead lib/libmmcamera_3a_legacy.so
9517c7d60080446a9f518c779cf9a567afd58a73494c0bb305311a920f005506 lib/libmmcamera_3a_bayer.so
d86b561501d039ffcc69f3a649afa32016a532179fe6aa636a6469f5986a61c0 lib/libAisAdapter.so
02ce385a4e0fea0a1105642820636e228e27bc4cd7964c891296b0499ef2d87c lib/libAlAisLib.so
edf104bae265ec438e26b653e4c7d7b940adcba166589eb063a67252f57f683f lib/libAlAisTune.so
d8e8c6998c028d05b5e56892820379f8c5ebe3bd0bfe9431017132f41bc49837 lib/libAlAisWrap.so
f0497f2bf4efe8f10912f4ecfa2ccbab2f7467b9486cd23ebc71860506901679 lib/libmot_sensorlistener.so
# frame processing
c8702053d0d4b45aca8b0092e765be70413db183023e1ce0dcd70082ddad048a lib/libmmcamera_frameproc.so
4d07e10b0ec11bee001a95dfe11f9096ffd44f9a1cbefd78652f7b8c0bd2fb3a lib/libmmcamera_hdr_lib.so
8bd017d9110c9761b960ebbe8fcb41b1914910c01fc67b10663806415321c44b lib/libmmcamera_wavelet_lib.so
e61575be4049f9f82c16904cf8aba147bd01ecfce072a939440cb75452ce0059 lib/libadsprpc.so
77b3d5083850e392745c56c27da4c67150415f3ff3b9b928447f190ee8080437 lib/libmot_drscene_detect.so
27fdca8eacf812bb2b65a6efbefc21e7538225c842e742d272a7ee1f1c949355 lib/libmot_hdr.so
aef87cdad6c53293fc5ab1b2b244fbbdc9fc0bfcc3be3e0b19336d87d9fbe1cd lib/libmot_sis.so
#b1a72daff74cc036cd1be5b9cc07ccc04127f37dfc4cbbb6cb2447b99a35432f lib/libVdlFaceDetection.so
#5a92e59d5050cdac64bd7a3941cef79606850e81d84eecc7403b7c7840af980f lib/VdlData.dat
# lens shading (tintless)
2ad353c73d1184f2b3891eb0467b91d8509f673ef641841dea02b76c4679a7d0 lib/libmmcamera_plugin.so
3d53de5c8ab2c4c1d2bfd86f036dc0bbd1492cf4a317881f1e25568cfa47ca51 lib/libmmcamera_tintless_algo.so
eb89efc1edbfbd38646f260fe4a1b4cfbe5fddbb2a2c13ffc29389b59e07d7c2 lib/libmmcamera_tintless_wrapper.so
# JPEG
ae77b3e471601c0ff631f663a134751f9d96a9a9dce2207b87741a6c7a19286c lib/libmmjpeg_interface.so
43cdabe00a1cc384d2cc6a5ab328dd7db50a488cb4735a6912bbf79b155b4d2f lib/libmmstillomx.so
314627cb992a9d11e25f41d7556babf10d6259cebdeb8e9e89b15f07595d0fef lib/libimage-jpeg-enc-omx-comp.so
90ad166595c923867f2401cb6709b1f49efb377edde37d3f1961bc9061739692 lib/libimage-jpeg-dec-omx-comp.so
7e11040804758a19132661d8137b6b5577d5ada9d8d4c631ab4f622b32140a0a lib/libimage-omx-common.so
d53a1169867d6434e1ff3dc63eb6a323dd87d0147834c59811cee523fbc258e0 lib/libmmjpeg.so
0b1e8b4d7f6c44b43de6a40c589e74d7dfe692ef2a92df603405354efae82e3d lib/libmmmpod.so
34153f32362bb2e9d5a712cd395040def1c41bdc9a7f9cc2003f831279939eda lib/libgemini.so
c2c7f831427467b9884a87d9c91ce69158090589ffc8786d8760bb09951119ea lib/libmercury.so
# OV8820 tuning (stand-in for the OV8835)
8374b0868589f41b2ab88fda3adeb3699949b683cbde5d5ffd693917449fee4e lib/libchromatix_ov8820_preview.so
64b226f79b3ba4e03a2a7e2da8906f77a518104f6d42e7d3e4608a32c34b5e95 lib/libchromatix_ov8820_default_video.so
38eeb5ab0905f686b41e87dc2d05f42e06bcd876feb79898440a191c192f0394 lib/libchromatix_ov8820_video_hd.so
ad8e700f1fa3742b1facfcf0d8f203a8d337bc9168a67f3931d626a946e3e8d2 lib/libchromatix_ov8820_zsl.so
048745bdc9c871b4b877d654a1cfe5e6e632dfe81e5c85c92dd6e39ad1f7c085 lib/libchromatix_ov8820_hfr_60fps.so
EOF
}

# "<path> <sha256 after the patch> <offset>:<byte before>:<byte after> ..." (offsets and bytes in hex). The file's
# published sha256 is the one in files().
patches() {
    cat <<'EOF'
lib/libmmcamera_frameproc.so 702bd3b5a50c73df96564a9eafcf1aafd70744efb5a3132622cd4e95c8015523 8a42:80:98 8e82:80:98
EOF
}

die() { echo "fetch-donor.sh: $*" >&2; exit 1; }

usage() {
    echo "usage: fetch-donor.sh [--verify] <output folder>" >&2
    exit 2
}

mode=fetch
case ${1:-} in
    --verify) mode=verify; shift ;;
    -*) usage ;;
esac
[ $# -eq 1 ] || usage
out=$1

sha256_of() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | cut -d' ' -f1
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 "$1" | cut -d' ' -f1
    else
        die "needs sha256sum or shasum"
    fi
}

# 0 when $1 is a regular file (not a link) whose sha256 is $2.
matches() {
    [ -f "$1" ] && [ ! -L "$1" ] && [ "$(sha256_of "$1")" = "$2" ]
}

# The paths are fixed above; refuse anything that could leave the output folder all the same.
safe_path() {
    case $1 in
        /*|*..*|*' '*) die "unexpected path in the file list: $1" ;;
    esac
}

# The patch line of a file, or nothing.
patch_of() {
    patches | while read -r p rest; do
        if [ "$p" = "$1" ]; then
            echo "$rest"
        fi
    done
}

# The sha256 a file must have once in place: the patched one when there is a patch, else the published one.
final_sum() { # path published-sum
    line=$(patch_of "$1")
    if [ -n "$line" ]; then
        echo "${line%% *}"
    else
        echo "$2"
    fi
}

# Applies the patch of $1 (its line from patches(), without the path) to the file $2 in place.
apply_patch() { # patch-line file
    for edit in ${1#* }; do
        off=${edit%%:*}
        rest=${edit#*:}
        before=${rest%%:*}
        after=${rest#*:}
        got=$(od -An -tx1 -j $((0x$off)) -N1 "$2" | tr -d ' \n')
        [ "$got" = "$before" ] || die "patch: byte 0x$off is $got, expected $before"
        # printf takes octal escapes only.
        printf "\\$(printf '%03o' $((0x$after)))" |
            dd of="$2" bs=1 seek=$((0x$off)) count=1 conv=notrunc 2>/dev/null
    done
}

# --verify: no network, no writes.
if [ "$mode" = verify ]; then
    [ -d "$out" ] || die "no folder $out (run fetch-donor.sh $out first)"
    bad=0
    while read -r sum path; do
        case $sum in ''|'#'*) continue ;; esac
        safe_path "$path"
        if ! matches "$out/$path" "$(final_sum "$path" "$sum")"; then
            echo "missing or different: $out/$path" >&2
            bad=1
        fi
    done <<EOF
$(files)
EOF
    exit $bad
fi

command -v curl >/dev/null 2>&1 || die "needs curl"

# Never inside a git work tree unless git ignores the folder there (the files must not end up in a commit). Checked
# before anything is created, from the nearest folder that exists.
case $out in
    /*) target=$out ;;
    *) target=$(pwd)/$out ;;
esac
probe=$target
while [ ! -d "$probe" ]; do
    probe=$(dirname "$probe")
done
if command -v git >/dev/null 2>&1 && git -C "$probe" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    git -C "$probe" check-ignore -q -- "$target" ||
        die "$out is inside a git work tree and not ignored there; use an ignored folder such as local/camera-donor/"
fi
mkdir -p "$out"
out=$(cd "$out" && pwd)

scratch="$out/.incoming"
rm -rf "$scratch"
mkdir -p "$scratch"
trap 'rm -rf "$scratch"' EXIT
trap 'exit 130' INT TERM

fetched=0 kept=0 n=0
while read -r sum path; do
    case $sum in ''|'#'*) continue ;; esac
    safe_path "$path"
    dest="$out/$path"
    want=$(final_sum "$path" "$sum")
    if matches "$dest" "$want"; then
        kept=$((kept + 1))
        continue
    fi
    tmp="$scratch/f.$n"
    n=$((n + 1))
    if matches "$dest" "$sum"; then
        # The published file is already there (an earlier run without the patch): patch a copy of it.
        cp "$dest" "$tmp"
    else
        download_url="$RAW/$REPO/$COMMIT/$DIR/$path"
        curl -fsSL --proto '=https' --tlsv1.2 --retry 3 --max-time 300 -o "$tmp" "$download_url" ||
            die "download failed: $path (nothing replaced)"
        if [ "$(sha256_of "$tmp")" != "$sum" ]; then
            rm -f "$tmp"
            die "sha256 mismatch: $path (the download was deleted, nothing replaced)"
        fi
    fi
    line=$(patch_of "$path")
    if [ -n "$line" ]; then
        apply_patch "$line" "$tmp"
        if [ "$(sha256_of "$tmp")" != "$want" ]; then
            rm -f "$tmp"
            die "the patched $path does not have the expected sha256 (nothing replaced)"
        fi
    fi
    mkdir -p "$(dirname "$dest")"
    chmod 0644 "$tmp"
    mv -f "$tmp" "$dest"
    fetched=$((fetched + 1))
done <<EOF
$(files)
EOF

echo "camera donor files in $out: $fetched fetched or patched, $kept already in place (sha256 checked)"
