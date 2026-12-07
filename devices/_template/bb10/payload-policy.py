# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
"""PER-DEVICE PROFILE of the BB10-side tools (Python side). TEMPLATE: no values.

  Device:    <model>
  Firmware:  <BB10 version>

Set every name listed below to the value measured on the phone and delete the raise line.
devices/classic/bb10/payload-policy.py shows the form. Its values belong to the Classic only.

  RAM_LO, RAM_LAST   first and last physical address of RAM
  HARD_DENY          list of four (first, last, description): ranges a blob never writes
  PMEM_TAIL          (first, last) of the unused tail of the preserved-memory region
  RING_HALVES        addresses of the two halves of the stock log ring
  RING_LEN           length of one half
  SCM_WINDOWS        list of (first, last): where the stock SCM buffer can be
  SCM_DENY           index in HARD_DENY of the range those windows are cut out of
  LINUX_BANKS        list of (first, last): the memory banks the Linux kernel is given
"""
raise RuntimeError("devices/_template is a skeleton: copy it to devices/<name> and fill in the values")
