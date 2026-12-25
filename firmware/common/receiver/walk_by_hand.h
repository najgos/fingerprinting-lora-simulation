// A walk or refresh walk as the person sees it. So far only the screen before it begins.
#pragma once

#include "page.h"
#include "walk.h"

class WalkByHand : private WalkView {
public:
    struct Choice {
        bool is_refresh;
        bool has_other_period;  // the map has another one than the plan
        bool has_other_files;   // the person can choose others
    };

    // `files` must stay, and the memory of the map as long as `Walk::needs_map`.
    WalkByHand(Store& store, const WalkFiles& files, const Choice& choice, CycleClock& clock, PositionTask& task,
               uint32_t seed, ScreenKeeper& keeper);

    bool is_ready() const { return is_ready_; }  // before that nothing can be shown
    Exit exit() const { return exit_; }          // when there is one, no other call may follow
    bool can_be_covered() const { return true; }  // by a message that is not urgent

    View view() const;
    void act(const Action& action);

    void received(int64_t end, const uint8_t* bytes, uint32_t size, bool intact, Signal signal) {
        walk_.received(end, bytes, size, intact, signal);
    }
    int64_t wake_at() const { return walk_.wake_at(); }
    void run(int64_t now) { walk_.run(now); }

private:
    void show(const WalkNews& news) override;

    const WalkFiles& files_;
    const Choice choice_;
    ScreenKeeper& keeper_;

    const uint32_t page_number_;
    Exit exit_ = Exit::none;
    bool is_ready_ = false;
    uint32_t seconds_ = 0;  // so long a walk has room

    Walk walk_;
};
