#include "walk_by_hand.h"

WalkByHand::WalkByHand(Store& store, const WalkFiles& files, const Choice& choice, CycleClock& clock,
                       PositionTask& task, uint32_t seed, ScreenKeeper& keeper)
    : files_(files), choice_(choice), keeper_(keeper), page_number_(keeper.new_page()),
      walk_(store, files, clock, task, *this, seed) {}

void WalkByHand::show(const WalkNews& news) {
    if (news.kind == WalkNews::fits) {
        seconds_ = news.number;
        is_ready_ = true;
    } else if (news.kind == WalkNews::failed) {
        keeper_.tell(memory_failed(choice_.is_refresh ? "REFRESH WALK" : "WALK"));
        exit_ = Exit::main_menu;
    }
}

void WalkByHand::act(const Action& action) {
    if (action.page != page_number_) return;
    if (action.kind == Action::leave) exit_ = Exit::main_menu;
    if (action.kind == Action::other_files) exit_ = Exit::other_files;
}

View WalkByHand::view() const {
    constexpr uint32_t HOUR = 3600;
    View view;
    Screen& screen = view.screen;
    screen.title = choice_.is_refresh ? "REFRESH WALK" : "WALK";
    const bool has_no_map = !choice_.is_refresh && !files_.map;
    if (has_no_map) screen.add("NO MAP", Tone::bad, Form::large);
    if (!files_.route) screen.add("NO ROUTE", Tone::bad, Form::large);
    if (choice_.has_other_period) screen.add("OTHER PERIOD", Tone::bad, Form::large);
    screen.add("site " + hex(files_.site));
    if (files_.map) screen.add("map " + hex(files_.map->id));
    if (files_.route) screen.add("route " + std::to_string(files_.route->points()) + " points");
    screen.add(seconds_ < 2 * HOUR ? "room for " + std::to_string(seconds_ / 60) + " min"
                                   : "room for " + std::to_string(seconds_ / HOUR) + " h");

    const bool is_warned = has_no_map || !files_.route || choice_.has_other_period;
    view.button(Button::up, "back", {Action::leave, page_number_});
    view.button(Button::middle, is_warned ? "walk anyway" : "start", {Action::begin, page_number_});
    if (choice_.has_other_files) view.button(Button::down, "other files", {Action::other_files, page_number_});
    else view.no_button(Button::down);
    return view;
}
