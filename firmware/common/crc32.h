// The checksum of ZIP and PNG files: "123456789" gives 0xCBF43926.
#pragma once

#include <cstdint>

// For data in several parts: `crc` is the result for the parts before.
uint32_t crc32(const void* data, uint32_t size, uint32_t crc = 0);
