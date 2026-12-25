#include "walk_player.h"

#include <algorithm>
#include <iostream>

#include "site_commands.h"
#include "text.h"

bool WalkPlayer::read_option(const std::string& name, const std::string& value) {
    if (name == "--seed") return read_number(value, seed_);
    if (name == "--calculate") return read_milliseconds(value, calculate_us_);
    std::string* const file = name == "--map"     ? &names_.map
                              : name == "--plan"  ? &names_.plan
                              : name == "--route" ? &names_.route
                                                  : nullptr;
    if (file == nullptr || value.empty()) return false;
    *file = value;
    return true;
}

bool WalkPlayer::is_command(const std::string& text) const {
    for (const char* command : {"start", "next", "same", "skip", "undo", "finish"}) {
        if (text == command) return true;
    }
    return false;
}

int WalkPlayer::play(Store& store) {
    if (names_.map.empty() && names_.plan.empty()) return refuse("a walk needs a map or a plan");
    std::vector<float> memory(LARGEST_MAP_MEMORY / sizeof(float));
    WalkFiles files;
    const std::string problem = read_walk_files(store, names_, memory.data(), LARGEST_MAP_MEMORY, files);
    if (!problem.empty()) return refuse(problem);

    CycleClock cycles(files.period_ms, 0);
    walk_.emplace(store, files, cycles, *this, *this, seed_);
    if (files.map) positions_.emplace(*files.map);
    walk_->run(own_time());  // shows how much fits, before any event
    play_events();
    // A walk that nobody has ended is ended now, but not shown any more.
    if (!walk_->is_ending()) {
        silent_ = true;
        if (!walk_->is_over()) walk_->finish(own_time());
    }
    play_events(true);
    walk_.reset();
    return 0;
}

// The calculation stands still too.
void WalkPlayer::before(FlashOperation operation) {
    const int64_t start = now_;
    ReceiverPlayer::before(operation);
    if (calculated_ && calculated_at_ > start) calculated_at_ += now_ - start;
}

void WalkPlayer::calculate(const UpdateRequest& request) {
    calculated_ = positions_->calculate(request);
    calculated_at_ = now_ + calculate_us_;
}

int64_t WalkPlayer::wake_at() const {
    return calculated_ ? std::min(walk_->wake_at(), clock_.shown_at(calculated_at_)) : walk_->wake_at();
}

void WalkPlayer::run(int64_t now) {
    if (!calculated_ || now < clock_.shown_at(calculated_at_)) return walk_->run(now);
    const Position position = *calculated_;
    calculated_.reset();
    walk_->calculated(position);
}

void WalkPlayer::received(int64_t end, const std::vector<uint8_t>& bytes, bool intact, Signal signal) {
    walk_->received(end, bytes.data(), bytes.size(), intact, signal);
}

void WalkPlayer::press(int64_t now, const std::string& command) {
    if (command == "start") walk_->start();
    if (command == "next") walk_->press(Walk::Press::next, now);
    if (command == "same") walk_->press(Walk::Press::same, now);
    if (command == "skip") walk_->press(Walk::Press::skip, now);
    if (command == "undo") walk_->press(Walk::Press::undo, now);
    if (command == "finish") walk_->finish(now);
}

void WalkPlayer::show(const WalkNews& news) {
    if (silent_ && news.kind != WalkNews::failed) return;
    const char* const words[] = {"fits",    "waiting",  "other site",     "begin",     "checkpoint", "route finished",
                                 "pressed", "skipped",  "undone",         "position",  "full",       "time over",
                                 "falling behind", "too short", "saved",  "closed",    "failed",     "refused"};
    std::cout << now_ << " " << words[news.kind];
    switch (news.kind) {
        case WalkNews::position: std::cout << " " << metres(news.x) << " " << metres(news.y); [[fallthrough]];
        case WalkNews::fits:
        case WalkNews::checkpoint:
        case WalkNews::pressed:
        case WalkNews::skipped:
        case WalkNews::undone: std::cout << " " << news.number; break;
        default: break;
    }
    std::cout << "\n";
}
