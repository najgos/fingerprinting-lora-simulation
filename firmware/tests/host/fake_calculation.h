// The task that calculates the positions, in the time of the events: it takes as long as the option --calculate says.
#pragma once

#include <optional>

#include "receiver_player.h"
#include "walk.h"

class FakeCalculation : public PositionTask {
public:
    explicit FakeCalculation(const int64_t& now) : now_(now) {}

    bool read_option(const std::string& name, const std::string& value) {
        return name == "--calculate" && read_milliseconds(value, takes_us_);
    }

    void calculate(const UpdateRequest& request) override {
        result_ = positions_.calculate(request);
        ready_at_ = now_ + takes_us_;
    }

    // The chip has stood still from then until now, and the calculation with it.
    void stood_still_since(int64_t start) {
        if (result_ && ready_at_ > start) ready_at_ += now_ - start;
    }

    std::optional<int64_t> ready_at() const { return result_ ? std::optional(ready_at_) : std::nullopt; }

    Position take() {
        const Position position = *result_;
        result_.reset();
        return position;
    }

private:
    const int64_t& now_;
    int64_t takes_us_ = 0;
    WalkPositions positions_;
    std::optional<Position> result_;
    int64_t ready_at_ = 0;
};
