#include "scan_player.h"

#include <algorithm>
#include <iostream>
#include <sstream>

#include "site_commands.h"

namespace {

std::optional<Measurement> repeated(const std::string& command) {
    std::istringstream text(command);
    std::string word, more;
    Measurement measurement;
    uint32_t direction;
    if (!(text >> word >> measurement.node >> direction) || word != "repeat" || text >> more) return {};
    measurement.direction = std::min(direction, 255u);
    return measurement;
}

}  // namespace

bool ScanPlayer::is_command(const std::string& text) const {
    return text == "start" || text == "skip direction" || text == "skip node" || text == "finish" || repeated(text);
}

int ScanPlayer::play(Store& store, const std::string& name) {
    std::unique_ptr<OpenFile> file;
    Plan plan;
    std::string problem = open_to_read(store, name, file);
    if (problem.empty()) problem = read_plan(*file, plan);
    if (!problem.empty()) return refuse(problem);
    file.reset();

    CycleClock cycles(plan.period_ms, 0);
    scan_.emplace(store, plan, cycles, *this);
    while (!scan_->is_ready()) scan_->run(own_time());  // reading takes no time here
    play_events();
    silent_ = true;
    if (!is_finished_) scan_->finish();
    scan_.reset();
    return 0;
}

void ScanPlayer::received(int64_t end, const std::vector<uint8_t>& bytes, bool intact, Signal signal) {
    scan_->received(end, bytes.data(), bytes.size(), intact, signal);
}

void ScanPlayer::press(int64_t, const std::string& command) {
    const Measurement shown = scan_->shown().value_or(Measurement{});
    if (command == "start") scan_->start(shown);
    if (command == "skip direction") scan_->skip_direction(shown);
    if (command == "skip node") scan_->skip_node(shown);
    if (const auto measurement = repeated(command)) scan_->repeat(*measurement);
    is_finished_ = command == "finish";
    if (is_finished_) scan_->finish();
}

void ScanPlayer::show(const ScanNews& news) {
    if (silent_ && news.kind != ScanNews::failed) return;
    const char* const words[] = {"fits",     "next",    "waiting", "begin",  "again",   "done",
                                 "finished", "skipped", "full",    "failed", "failed",  "refused", "closed"};
    std::cout << now_ << " " << words[news.kind];
    if (news.kind == ScanNews::fits) {
        std::cout << " " << news.fitting << " of " << news.left;
    } else if ((news.kind >= ScanNews::next && news.kind <= ScanNews::done) || news.kind == ScanNews::skipped) {
        std::cout << " " << news.measurement.node << " " << +news.measurement.direction;
    }
    std::cout << "\n";
}
