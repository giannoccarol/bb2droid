/* SPDX-License-Identifier: Apache-2.0 */
/* Copyright The bb2droid Authors */
/* The three names of BoringSSL that q20-update uses, for the host test: over the BB10 tools' own SHA-256. */
#pragma once

#include "../../../../../../../../bb10/common/sha256.h"

#define SHA256_DIGEST_LENGTH 32
typedef sha256_t SHA256_CTX;

static inline void SHA256_Init(SHA256_CTX *state) { sha256_init(state); }
static inline void SHA256_Update(SHA256_CTX *state, const void *data, size_t size)
{
    sha256_update(state, (const uint8_t *)data, size);
}
static inline void SHA256_Final(unsigned char *sum, SHA256_CTX *state) { sha256_final(state, sum); }
