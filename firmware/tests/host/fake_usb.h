// The USB side of the disk, for a computer that is played.
#pragma once

#include <cstdio>
#include <cstdlib>

#include "disk_session.h"

// Stops the program when the disk is taken over while the computer could write to it.
class FakeUsb : public DiskDriver {
public:
    bool is_visible() const { return visible_; }

    void show_disk() override { visible_ = true; }
    void hide_disk() override { visible_ = false; }
    void hold_writes(bool held) override { held_ = held; }
    bool has_new_writes() override { return false; }
    void leave_bus() override {}
    void join_bus() override {}
    void saved(const std::vector<std::string>&) override { check_image_is_safe(); }
    void failed(Status) override { check_image_is_safe(); }

private:
    void check_image_is_safe() const {
        if (!visible_ || held_) return;
        std::fprintf(stderr, "the computer could write to the disk while it was taken over\n");
        std::abort();
    }

    bool visible_ = false;
    bool held_ = false;
};
