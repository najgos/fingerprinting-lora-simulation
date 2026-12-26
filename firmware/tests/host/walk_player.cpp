#include "walk_player.h"

#include <algorithm>
#include <iostream>

#include "site_commands.h"
#include "text.h"

namespace {

// `memory`: see `read_map`. The result is why a file is refused, or empty.
std::string read_walk_files(Store& store, const WalkNames& names, void* memory, uint32_t memory_bytes,
                            WalkFiles& files) {
    files = WalkFiles{};
    std::unique_ptr<OpenFile> file;
    std::string problem;
    std::optional<uint32_t> site;  // of the plan
    if (!names.plan.empty()) {
        Plan plan;
        problem = open_to_read(store, names.plan, file);
        if (problem.empty()) problem = read_plan(*file, plan);
        if (!problem.empty()) return problem;
        site = plan.site;
        files.take_from(plan);
    }
    if (!names.map.empty()) {
        Map map;
        problem = open_to_read(store, names.map, file);
        if (problem.empty()) problem = read_map(*file, site, memory, memory_bytes, map);
        if (!problem.empty()) return problem;
        files.take_from(map);
    }
    if (!names.route.empty()) {
        problem = open_to_read(store, names.route, file);
        if (problem.empty()) problem = files.route.emplace().read(*file, files.site);
    }
    return problem;
}

}  // namespace

bool WalkPlayer::read_option(const std::string& name, const std::string& value) {
    if (name == "--seed") return read_number(value, seed_);
    if (calculation_.read_option(name, value)) return true;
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
    walk_.emplace(store, files, cycles, calculation_, *this, seed_);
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

void WalkPlayer::before(FlashOperation operation) {
    const int64_t start = now_;
    ReceiverPlayer::before(operation);
    calculation_.stood_still_since(start);
}

int64_t WalkPlayer::wake_at() const {
    return std::min(walk_->wake_at(), calculation_.wake_at());
}

void WalkPlayer::run(int64_t now) {
    if (calculation_.wake_at() <= now) walk_->calculated(calculation_.take());
    else walk_->run(now);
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
    const char* const words[] = {"fits",      "waiting",        "other site", "begin",     "checkpoint",
                                 "route finished", "pressed",   "skipped",    "undone",    "position",
                                 "full",      "time over",      "falling behind", "too short", "saved",
                                 "closed",    "failed",         "failed",     "refused"};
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
