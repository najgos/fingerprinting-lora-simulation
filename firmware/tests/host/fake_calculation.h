// The task that calculates the positions, in the time of the events: it takes as long as the option --calculate says.
#pragma once

#include <optional>

#include "device_events.h"
#include "receiver_player.h"
#include "walk.h"

class FakeCalculation : public PositionTask {
public:
    // `now`: in the time of the events. `clock`: that of the receiver.
    FakeCalculation(const int64_t& now, const DeviceClock& clock) : now_(now), clock_(clock) {}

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

    int64_t wake_at() const { return result_ ? clock_.shown_at(ready_at_) : NEVER; }  // when `take` has a result

    Position take() {
        const Position position = *result_;
        result_.reset();
        return position;
    }

private:
    const int64_t& now_;
    const DeviceClock& clock_;
    int64_t takes_us_ = 0;
    WalkPositions positions_;
    std::optional<Position> result_;
    int64_t ready_at_ = 0;
};
