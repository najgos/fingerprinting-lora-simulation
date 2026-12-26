// The flash of a device in a file, with NOR behaviour (programming only clears bits) and power cuts. A wrong access,
// also programming what is not erased, stops the program.
#pragma once

#include <cstdint>
#include <string>
#include <vector>

#include "flash.h"

enum class FlashOperation { read, program, erase };

// Lets time pass while the flash is busy.
class FlashTimer {
public:
    virtual ~FlashTimer() = default;
    // May switch the power off or break the flash down: then the operation does not happen.
    virtual void before(FlashOperation operation) = 0;
};

class SimulatedFlash : public Flash {
public:
    // cut_at: the operation (program or erase, counted from 1) during which the power fails, 0 for never. Then the
    // flash is saved as it is and the program ends with exit code 3. With an empty path the flash is only in memory:
    // the program goes on, and all further calls fail until `power_on`.
    SimulatedFlash(std::string path, uint32_t cut_at) : path_(std::move(path)), cut_at_(cut_at) {}

    bool load();
    void create(uint32_t size) { bytes_.assign(size, 0xFF); }
    bool save() const;

    void set_timer(FlashTimer* timer) { timer_ = timer; }

    uint32_t size() const override { return bytes_.size(); }
    uint32_t operations() const { return operations_; }

    bool read(uint32_t address, void* data, uint32_t size) override;
    bool program(uint32_t address, const void* data, uint32_t size) override;
    bool erase(uint32_t address) override;

    [[noreturn]] void power_off() const;  // like a cut, between two operations
    void break_down() { is_off_ = true; }  // the program goes on, and all further calls fail

    // Only for a flash in memory: begins to count the operations anew.
    void power_on(uint32_t cut_at);
    bool is_off() const { return is_off_; }
    const std::vector<uint8_t>& bytes() const { return bytes_; }

private:
    bool begin(FlashOperation operation);  // whether the power fails during it
    void fail();
    void check(uint32_t address, uint32_t size) const;

    std::string path_;
    uint32_t cut_at_;
    uint32_t operations_ = 0;
    bool is_off_ = false;
    FlashTimer* timer_ = nullptr;
    std::vector<uint8_t> bytes_;
};
