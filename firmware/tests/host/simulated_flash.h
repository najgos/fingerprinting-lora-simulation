// The flash of a device in a file, with NOR behaviour (programming only clears bits) and power cuts. A wrong access,
// also programming what is not erased, stops the program.
#pragma once

#include <cstdint>
#include <string>
#include <vector>

class SimulatedFlash {
public:
    // cut_at: the operation (program or erase, counted from 1) during which the power fails, 0 for never. Then the
    // flash is saved as it is and the program ends with exit code 3.
    SimulatedFlash(std::string path, uint32_t cut_at) : path_(std::move(path)), cut_at_(cut_at) {}

    bool load();
    void create(uint32_t size) { bytes_.assign(size, 0xFF); }
    bool save() const;

    uint32_t size() const { return bytes_.size(); }
    uint32_t operations() const { return operations_; }

    void read(uint32_t address, void* data, uint32_t size) const;
    void program(uint32_t address, const void* data, uint32_t size);
    void erase(uint32_t address);  // one block

private:
    void check(uint32_t address, uint32_t size) const;
    [[noreturn]] void power_off() const;

    std::string path_;
    uint32_t cut_at_;
    uint32_t operations_ = 0;
    std::vector<uint8_t> bytes_;
};
