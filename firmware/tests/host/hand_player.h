// Plays the whole receiver in the hand of a person, from power-up on.
#pragma once

#include <optional>

#include "receiver/receiver.h"
#include "receiver_player.h"

// The command `receiver`, see "Interface" in .autopilot/DECISIONS.md. It holds no rule of the receiver: it passes the
// events on and prints the screens.
class HandPlayer : public ReceiverPlayer, public Display, public PositionTask {
public:
    explicit HandPlayer(SimulatedFlash& flash) : ReceiverPlayer(flash, "receiver", true) {}

    int play(Store& store);  // the exit code

    int64_t show(const Screen& screen) override;
    void calculate(const UpdateRequest&) override {}  // no walk can begin yet

private:
    bool read_option(const std::string& name, const std::string& value) override;
    bool is_command(const std::string& text) const override;
    void received(int64_t end, const std::vector<uint8_t>& bytes, bool intact, Signal signal) override;
    void press(int64_t now, const std::string& command) override;
    int64_t wake_at() const override { return receiver_->wake_at(); }
    void run(int64_t now) override { receiver_->run(now); }
    bool is_question(const std::string& word) const override { return word == "look"; }
    void answer(int64_t time) override;

    uint32_t seed_ = 0;
    std::optional<Receiver> receiver_;  // while it is played
    std::string shown_;
};
