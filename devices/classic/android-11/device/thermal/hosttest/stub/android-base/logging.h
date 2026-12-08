// SPDX-License-Identifier: Apache-2.0
// Copyright The bb2droid Authors
// Stand-in for <android-base/logging.h>, for the host test of the Thermal HAL only: LOG(x) writes one line to stderr.
#pragma once

#include <iostream>
#include <sstream>

namespace q20_stub {
struct LogLine {
    std::ostringstream s;
    ~LogLine() { std::cerr << s.str() << std::endl; }
};
}  // namespace q20_stub

#define LOG(severity) (q20_stub::LogLine().s << #severity " " LOG_TAG ": ")
