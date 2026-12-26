// Plays a receiver during a scan.
#pragma once

#include <optional>

#include "receiver_player.h"
#include "scan.h"

// The command `scan`, see "Interface" in firmware/docs/decisions.md.
class ScanPlayer : public ReceiverPlayer, public ScanView {
public:
    explicit ScanPlayer(SimulatedFlash& flash) : ReceiverPlayer(flash, "scan") {}

    int play(Store& store, const std::string& plan);  // the exit code

    void show(const ScanNews& news) override;

private:
    bool is_command(const std::string& text) const override;
    bool is_last(const std::string& command) const override { return command == "finish" || command == "off"; }
    void received(int64_t end, const std::vector<uint8_t>& bytes, bool intact, Signal signal) override;
    void press(int64_t now, const std::string& command) override;
    int64_t wake_at() const override { return scan_->wake_at(); }
    void run(int64_t now) override { scan_->run(now); }

    std::optional<Scan> scan_;  // while it is played
    bool is_finished_ = false;  // by the person
};
