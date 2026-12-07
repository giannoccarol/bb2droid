# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Build and host-test image of the BB10 side.
#
#   docker build -t bb2droid-bb10-build bb10/common
#
# The BB10 executables are compiled on the host by the Android NDK's clang; the container supplies
# only what the NDK has not got:
#   binutils-arm-linux-gnueabi   ld.bfd links the objects with the project's own start-up code
#                                against the BB10 sysroot's libc.so.3; objdump and nm write the
#                                listings the static checks read
#   gcc, libc6-dev               the host tests compile the tools natively against their shims
#   python3                      for scripts run inside the container
# The build scripts use the image named by BB2DROID_BB10_IMAGE (default bb2droid-bb10-build) and
# start it with --network none.
FROM debian:bookworm-slim
RUN apt-get update -qq \
    && apt-get install -y --no-install-recommends \
        binutils-arm-linux-gnueabi \
        gcc \
        libc6-dev \
        python3 \
    && rm -rf /var/lib/apt/lists/*
