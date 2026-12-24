#include "simulated_flash.h"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <iterator>
#include <random>

#include "file_system.h"

bool SimulatedFlash::load() {
    std::ifstream file(path_, std::ios::binary);
    bytes_.assign(std::istreambuf_iterator<char>(file), {});
    return file.good() || file.eof();
}

bool SimulatedFlash::save() const {
    std::ofstream file(path_, std::ios::binary);
    file.write(reinterpret_cast<const char*>(bytes_.data()), bytes_.size());
    file.close();
    return file.good();
}

void SimulatedFlash::read(uint32_t address, void* data, uint32_t size) const {
    check(address, size);
    std::memcpy(data, &bytes_[address], size);
}

bool SimulatedFlash::begin(FlashOperation operation) {
    if (timer_ != nullptr) timer_->before(operation);
    return ++operations_ == cut_at_;
}

void SimulatedFlash::program(uint32_t address, const void* data, uint32_t size) {
    check(address, size);
    const bool cut = begin(FlashOperation::program);
    const auto* from = static_cast<const uint8_t*>(data);
    for (uint32_t i = 0; i < size; i++) {
        if ((from[i] & ~bytes_[address + i]) != 0) {
            std::fprintf(stderr, "programming without erasing: address %u, %u bytes\n", address, size);
            std::abort();
        }
    }
    std::copy_n(from, cut ? size / 2 : size, bytes_.begin() + address);
    if (cut) power_off();
}

void SimulatedFlash::erase(uint32_t address) {
    check(address, BLOCK_BYTES);
    const bool cut = begin(FlashOperation::erase);
    const auto block = bytes_.begin() + address;
    std::fill_n(block, cut ? BLOCK_BYTES / 2 : BLOCK_BYTES, 0xFF);
    if (cut) {
        std::mt19937 random(cut_at_);  // the same bytes in every run
        std::generate_n(block + BLOCK_BYTES / 2, BLOCK_BYTES / 2, random);
        power_off();
    }
}

void SimulatedFlash::check(uint32_t address, uint32_t size) const {
    if (size > bytes_.size() || address > bytes_.size() - size) {
        std::fprintf(stderr, "access outside the flash: address %u, %u bytes\n", address, size);
        std::abort();
    }
}

void SimulatedFlash::power_off() const {
    if (!save()) std::abort();
    std::cout.flush();
    std::_Exit(3);
}
