#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Applies the kernel patch series to its pinned base commit and compares the resulting tree
# with the one recorded in kernel/msm8960/series.tree.
#
#   tools/ci/kernel-series.sh            compare; exit status 1 when the series does not apply
#                                        or gives another tree
#   tools/ci/kernel-series.sh --print    print the tree id the series gives (to refresh
#                                        series.tree after the series was regenerated)
#
# The base commit and repository are read from kernel/msm8960/build.sh (KERNEL_COMMIT and
# KERNEL_REPO there, or the environment variables of those names). The commit is fetched
# shallowly (about 130 MB) into a bare repository under kernel/msm8960/out/work/series-check
# and kept for the next run. The patches are applied to the index only (`git apply --cached`),
# so no kernel tree is checked out and the check also works on a case-insensitive file system.
# A patch edited by hand either stops applying or changes the tree id.
set -eu
root=$(cd "$(dirname "$0")/../.." && pwd)
kernel=$root/kernel/msm8960
default() { sed -n "s/^$1=\${$1:-\(.*\)}\$/\1/p" "$kernel/build.sh"; }
repo=${KERNEL_REPO:-$(default KERNEL_REPO)}
commit=${KERNEL_COMMIT:-$(default KERNEL_COMMIT)}
case $commit in
    *[!0-9a-f]* | '') echo "kernel-series: no base commit found in kernel/msm8960/build.sh" >&2; exit 1 ;;
esac
git_dir=$kernel/out/work/series-check/base.git
mkdir -p "$git_dir"
[ -f "$git_dir/HEAD" ] || git init -q --bare "$git_dir"
GIT_DIR=$git_dir
GIT_INDEX_FILE=$git_dir/series.index
export GIT_DIR GIT_INDEX_FILE
if ! git cat-file -e "$commit^{commit}" 2>/dev/null; then
    echo "kernel-series: fetching $commit from $repo" >&2
    git fetch -q --depth 1 "$repo" "$commit"
fi
rm -f "$GIT_INDEX_FILE"
git read-tree "$commit"
count=0
for patch in "$kernel"/patches/*.patch; do
    git apply --cached --whitespace=nowarn "$patch" || {
        echo "FAIL kernel-series: does not apply: kernel/msm8960/patches/$(basename "$patch")"
        exit 1
    }
    count=$((count + 1))
done
tree=$(git write-tree)
rm -f "$GIT_INDEX_FILE"
if [ "${1:-}" = --print ]; then
    echo "$tree"
    exit 0
fi
want=$(tr -d ' \n' < "$kernel/series.tree")
if [ "$tree" != "$want" ]; then
    echo "FAIL kernel-series: $count patches on $commit give tree $tree, kernel/msm8960/series.tree says $want"
    exit 1
fi
echo "kernel-series: $count patches apply to $commit and give the recorded tree $tree"
