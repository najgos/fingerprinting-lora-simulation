// Plays a receiver during walks and refresh walks.
#pragma once

#include <optional>

#include "receiver_player.h"
#include "walk.h"

// The command `walk`, see "Interface" in .autopilot/DECISIONS.md.
class WalkPlayer : public ReceiverPlayer, public WalkView, public PositionTask {
public:
    explicit WalkPlayer(SimulatedFlash& flash) : ReceiverPlayer(flash, "walk") {}

    int play(Store& store);  // the exit code

    void before(FlashOperation operation) override;
    void show(const WalkNews& news) override;
    void calculate(const UpdateRequest& request) override;

private:
    bool read_option(const std::string& name, const std::string& value) override;
    bool is_command(const std::string& text) const override;
    void received(int64_t end, const std::vector<uint8_t>& bytes, bool intact, Signal signal) override;
    void press(int64_t now, const std::string& command) override;
    int64_t wake_at() const override;
    void run(int64_t now) override;

    WalkNames names_;
    uint32_t seed_ = 0;
    int64_t calculate_us_ = 0;

    // While it is played.
    std::optional<Walk> walk_;
    std::optional<WalkPositions> positions_;
    std::optional<Position> calculated_;  // the walk is told at `calculated_at_`
    int64_t calculated_at_ = 0;
    bool silent_ = false;
};
