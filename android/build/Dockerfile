# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Build image for LineageOS 19.1 (Android 12L).
#
# The host build tools of AOSP 12 (soong/go, ninja, ckati, clang, jdk11) exist only as
# x86_64 Linux prebuilts, so on an Apple Silicon Mac the image must be built and run with
# --platform linux/amd64 (Docker Desktop runs it under Rosetta).
#
#   docker build --platform linux/amd64 -t bb2droid-android-build android/build
#
# The source tree (/lineage), the build output (/lineage/out) and ccache (/ccache) are not
# part of the image; run.sh keeps them in named volumes.
FROM --platform=linux/amd64 ubuntu:20.04

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    TZ=UTC

# Packages the LineageOS wiki lists for 19.1 on Ubuntu 20.04, the AOSP list, and tools for
# building and inspecting the kernel in-tree.
# No JDK: 12L uses prebuilts/jdk/jdk11 from the source tree.
RUN apt-get update && apt-get install -y --no-install-recommends \
        bc bison build-essential ccache curl flex g++-multilib gcc-multilib \
        git git-lfs gnupg gperf imagemagick \
        lib32ncurses5-dev lib32readline-dev lib32z1-dev libc6-dev-i386 \
        libelf-dev liblz4-tool libncurses5 libncurses5-dev libsdl1.2-dev libssl-dev \
        libxml2 libxml2-utils lzop pngcrush rsync schedtool squashfs-tools xsltproc \
        zip unzip zlib1g-dev fontconfig \
        python3 python3-pip python-is-python3 \
        ca-certificates openssh-client wget cpio kmod file patch gawk m4 perl \
        procps psmisc time less nano vim-tiny sudo locales tzdata xz-utils zstd \
        libtinfo5 device-tree-compiler u-boot-tools \
    && rm -rf /var/lib/apt/lists/*

# The repo launcher as published by Google. The repo tool itself is fetched into .repo/repo
# by `repo init`.
RUN curl -fsSL https://storage.googleapis.com/git-repo-downloads/repo -o /usr/local/bin/repo \
    && chmod 0755 /usr/local/bin/repo \
    && git lfs install --system

# Build user. An AOSP build is not run as root: some tools refuse, and the volumes would
# end up owned by root.
ARG BUILD_UID=1000
ARG BUILD_GID=1000
RUN groupadd -g ${BUILD_GID} build \
    && useradd -m -u ${BUILD_UID} -g ${BUILD_GID} -s /bin/bash build \
    && echo 'build ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/build \
    && chmod 0440 /etc/sudoers.d/build \
    && mkdir -p /lineage/out /ccache \
    && chown -R build:build /lineage /ccache

# When a named volume is attached for the first time it inherits the ownership (build) of
# these directories.
VOLUME ["/lineage", "/lineage/out", "/ccache"]

USER build
WORKDIR /lineage

# `repo init` insists on a git identity. A generic one is used so that no local commit in
# the source tree refers to a person or a machine.
RUN git config --global user.name "bb2droid build" \
    && git config --global user.email "build@localhost" \
    && git config --global color.ui false \
    && git config --global advice.detachedHead false \
    && git config --global http.postBuffer 524288000 \
    && git config --global --add safe.directory '*'

ENV USE_CCACHE=1 \
    CCACHE_EXEC=/usr/bin/ccache \
    CCACHE_DIR=/ccache \
    CCACHE_COMPRESS=1 \
    CCACHE_MAXSIZE=30G \
    LINEAGE_ROOT=/lineage \
    PATH=/home/build/bin:/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin

CMD ["/bin/bash", "-l"]
