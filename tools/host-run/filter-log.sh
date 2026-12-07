#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Print a captured log with the filter from common.sh applied (MAC/IP masked; Wi-Fi, account,
# key, touch and trackpad lines dropped).
# usage: filter-log.sh <raw log>          or: … | filter-log.sh
# A relative path is taken from the repository root, as in the other scripts here.
. "$(dirname "$0")/common.sh"
if [ $# -gt 0 ]; then
	[ -f "$1" ] || { sed -n '5,8p' "$SELF"; exit 2; }
	filter_log "$1"
else
	filter_log
fi
