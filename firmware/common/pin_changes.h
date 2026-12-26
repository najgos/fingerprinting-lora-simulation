// The changes of one pin, from its interrupt to the program.
#pragma once

#include <cstddef>
#include <cstdint>

struct PinChange {
    int pin;
    bool is_high;  // from now on
    int64_t time;
};

// `add` is part of the interrupt, which must lie in the internal memory as a whole, or it could not come while the
// flash is erased. Whoever uses it holds a lock during each call.
class PinChanges {
public:
    // When there is no room the last one is lost, not this one.
    __attribute__((always_inline)) void add(const PinChange& change) {
        if (count_ < MOST) count_++;
        PinChange& place = changes_[(first_ + count_ - 1) % MOST];
        place.pin = change.pin;
        place.is_high = change.is_high;
        place.time = change.time;
    }

    const PinChange* first() const { return count_ == 0 ? nullptr : &changes_[first_]; }  // the oldest one
    void remove_first() {
        first_ = (first_ + 1) % MOST;
        count_--;
    }

private:
    static constexpr size_t MOST = 32;  // more than a button that bounces for a while

    PinChange changes_[MOST]{};
    size_t first_ = 0, count_ = 0;
};
