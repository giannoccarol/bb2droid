# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Build container for Linux 3.4 (Sony msm8x60, LineageOS lineage-18.1 branch).
#
# A 3.4 kernel does not build as it is with GCC 5 or later.  LineageOS 18.1 builds this
# kernel with the AOSP prebuilt arm-linux-androideabi-4.9 (GCC 4.9.x, x86_64 hosts only).
# Ubuntu 16.04's gcc-4.9-arm-linux-gnueabi (4.9.3) is the same 4.9 line and runs
# natively on both x86_64 and arm64 hosts, so no emulation is needed.
#
# Image name: bb2droid-kernel-build (build.sh builds it when it is absent).
FROM ubuntu:16.04

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       bc build-essential ca-certificates git lzop make perl python xz-utils \
       gcc-4.9-arm-linux-gnueabi binutils-arm-linux-gnueabi \
    && rm -rf /var/lib/apt/lists/*

# The Ubuntu packages provide only version-suffixed names (arm-linux-gnueabi-gcc-4.9).
# Pin the names the kernel's CROSS_COMPILE prefix looks for to 4.9.
RUN set -eu; mkdir -p /opt/cross/bin; \
    for tool in gcc cpp gcov gcc-ar gcc-nm gcc-ranlib; do \
        if [ -x "/usr/bin/arm-linux-gnueabi-$tool-4.9" ]; then \
            ln -s "/usr/bin/arm-linux-gnueabi-$tool-4.9" "/opt/cross/bin/arm-linux-gnueabi-$tool"; \
        fi; \
    done; \
    /opt/cross/bin/arm-linux-gnueabi-gcc --version | grep -q ' 4\.9\.'

# The user and host of the kernel banner are pinned by container-build.sh, not here.
ENV PATH=/opt/cross/bin:$PATH \
    ARCH=arm \
    SUBARCH=arm \
    CROSS_COMPILE=arm-linux-gnueabi-

WORKDIR /src
