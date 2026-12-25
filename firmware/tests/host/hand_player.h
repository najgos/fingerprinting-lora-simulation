// Plays the whole receiver in the hand of a person, from power-up on.
#pragma once

#include <optional>

#include "fake_calculation.h"
#include "fake_usb.h"
#include "receiver/receiver.h"
#include "receiver_player.h"

// The command `receiver`, see "Interface" in .autopilot/DECISIONS.md. It holds no rule of the receiver: it passes the
// events on and prints the screens.
class HandPlayer : public ReceiverPlayer, public Display {
public:
    explicit HandPlayer(SimulatedFlash& flash) : ReceiverPlayer(flash, "receiver", true) {}

    int play(Store& store, uint32_t flash_size);  // the exit code

    void before(FlashOperation operation) override;
    int64_t show(const Screen& screen) override;

private:
    bool read_option(const std::string& name, const std::string& value) override;
    bool is_command(const std::string& text) const override;
    void received(int64_t end, const std::vector<uint8_t>& bytes, bool intact, Signal signal) override;
    void press(int64_t now, const std::string& command) override;
    int64_t wake_at() const override;
    void run(int64_t now) override;
    bool is_question(const std::string& word) const override { return word == "look"; }
    void answer(int64_t time) override;

    void change_disk(int64_t now, const std::string& command);

    uint32_t seed_ = 0;
    FakeCalculation calculation_{now_};
    FakeUsb usb_;
    uint8_t* disk_ = nullptr;  // its image
    uint32_t disk_bytes_ = 0;
    std::optional<Receiver> receiver_;  // while it is played
    std::string shown_;
};
