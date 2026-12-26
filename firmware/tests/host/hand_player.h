// Plays the whole receiver in the hand of a person, from power-up on.
#pragma once

#include <optional>

#include "fake_calculation.h"
#include "fake_usb.h"
#include "receiver/receiver.h"
#include "receiver_player.h"

// The command `receiver`, see "Interface" in firmware/docs/decisions.md. It holds no rule of the receiver: it passes
// the events on and prints the screens.
class HandPlayer : public ReceiverPlayer, public Display, public SerialPort {
public:
    explicit HandPlayer(SimulatedFlash& flash) : ReceiverPlayer(flash, "receiver", true) {}

    int play(Store& store, uint32_t flash_size);  // the exit code

    void before(FlashOperation operation) override;
    void show(const Screen& screen, uint32_t number) override;

private:
    static std::string shot_name(const std::string& event);  // of `shot NAME`; empty for all others
    bool read_option(const std::string& name, const std::string& value) override;
    bool is_command(const std::string& text) const override;
    void received(int64_t end, const std::vector<uint8_t>& bytes, bool intact, Signal signal) override;
    void press(int64_t now, const std::string& command) override;
    int64_t wake_at() const override;
    void run(int64_t now) override;
    bool is_question(const std::string& text) const override { return text == "look" || !shot_name(text).empty(); }
    void answer(int64_t time, const std::string& question) override;

    void send(const std::string&) override {}  // nobody is at the serial port

    void change_disk(int64_t now, const std::string& command);
    void print_screen() const;

    uint32_t seed_ = 0;
    FakeCalculation calculation_{now_, clock_};
    FakeUsb usb_;
    uint8_t* disk_ = nullptr;  // its image
    uint32_t disk_bytes_ = 0;
    std::optional<Receiver> receiver_;  // while it is played
    std::string shots_;  // the folder for pictures
    Screen screen_;      // what the person sees, and its text form
    std::string shown_;
};
