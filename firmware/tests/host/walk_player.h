// Plays a receiver during walks and refresh walks.
#pragma once

#include <optional>

#include "fake_calculation.h"
#include "receiver_player.h"
#include "walk.h"

struct WalkNames {  // of the files, empty for what is not chosen; there must be a map or a plan
    std::string map, plan, route;
};

// The command `walk`, see "Interface" in firmware/docs/decisions.md.
class WalkPlayer : public ReceiverPlayer, public WalkView {
public:
    explicit WalkPlayer(SimulatedFlash& flash) : ReceiverPlayer(flash, "walk") {}

    int play(Store& store);  // the exit code

    void before(FlashOperation operation) override;
    void show(const WalkNews& news) override;

private:
    bool read_option(const std::string& name, const std::string& value) override;
    bool is_command(const std::string& text) const override;
    void received(int64_t end, const std::vector<uint8_t>& bytes, bool intact, Signal signal) override;
    void press(int64_t now, const std::string& command) override;
    int64_t wake_at() const override;
    void run(int64_t now) override;

    WalkNames names_;
    uint32_t seed_ = 0;
    FakeCalculation calculation_{now_, clock_};
    std::optional<Walk> walk_;  // while it is played
};
