// A part of the flash, without files: the partition of the board, or a simulated flash on the computer.
#pragma once

#include <cstdint>

constexpr uint32_t BLOCK_BYTES = 4096;  // the smallest part of the flash that can be erased

// The functions return false after an error, and from then on always, without touching the flash any more. For the
// files this is like a power cut, which costs nothing that is stored. Going on could damage other files, because
// littlefs no longer knows what is stored (its issues 1228 and 1229).
class Flash {
public:
    virtual ~Flash() = default;
    virtual uint32_t size() const = 0;  // in bytes
    virtual bool read(uint32_t address, void* data, uint32_t size) = 0;
    virtual bool program(uint32_t address, const void* data, uint32_t size) = 0;
    virtual bool erase(uint32_t address) = 0;  // one block
};
