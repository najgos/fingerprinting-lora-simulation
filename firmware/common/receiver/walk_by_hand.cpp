#include "walk_by_hand.h"

#include <algorithm>
#include <cmath>
#include <cstdio>

namespace {

constexpr int64_t NOTE_US = 3'000'000;
constexpr uint32_t MINUTE = 60, HOUR = 60 * MINUTE;

std::string number(uint32_t value) {
    return std::to_string(value);
}

// `4:05` or `1:04:05`
std::string time_text(uint32_t seconds) {
    char text[24];
    const unsigned hours = seconds / HOUR, minutes = seconds % HOUR / MINUTE, rest = seconds % MINUTE;
    if (hours > 0) std::snprintf(text, sizeof text, "%u:%02u:%02u", hours, minutes, rest);
    else std::snprintf(text, sizeof text, "%u:%02u", minutes, rest);
    return text;
}

// Of a map, which may be wider than any other file allows.
int32_t millimetres(float metres) {
    constexpr float LARGEST = LARGEST_METRES;
    return std::lround(std::clamp(metres, -LARGEST, LARGEST) * 1000);
}

// A position to 0.1 m, inside the area. `most`: a side of the area.
int32_t rounded(int32_t place, int32_t most) {
    const int32_t tenths = (place + 50) / 100 * 100;
    return tenths > most ? tenths - 100 : tenths;
}

}  // namespace

WalkByHand::WalkByHand(Store& store, const WalkFiles& files, const Choice& choice, CycleClock& clock,
                       const HeardStations& stations, PositionTask& task, uint32_t seed, ScreenKeeper& keeper)
    : files_(files), choice_(choice), clock_(clock), stations_(stations), keeper_(keeper),
      page_number_(keeper.new_page()), walk_(store, files, clock, task, *this, seed) {}

// --- events ----------------------------------------------------------------------------------------------------------

void WalkByHand::received(int64_t end, const uint8_t* bytes, uint32_t size, bool intact, Signal signal) {
    now_ = end;
    walk_.received(end, bytes, size, intact, signal);
}

void WalkByHand::calculated(const Position& position, int64_t now) {
    now_ = now;
    walk_.calculated(position);
}

int64_t WalkByHand::wake_at() const {
    int64_t wake = walk_.wake_at();
    if (is_running()) wake = std::min(wake, walk_.next_second(now_));
    if (!note_.empty()) wake = std::min(wake, note_until_);
    return wake;
}

void WalkByHand::run(int64_t now) {
    now_ = now;
    if (now >= note_until_) note_.clear();
    walk_.run(now);
}

// --- news of the walk ------------------------------------------------------------------------------------------------

void WalkByHand::show(const WalkNews& news) {
    const std::string title = choice_.is_refresh ? "REFRESH WALK" : "WALK";
    const auto note = [&](const char* word) {
        note_ = word + number(news.number);
        note_until_ = now_ + NOTE_US;
    };
    switch (news.kind) {
        case WalkNews::fits:
            room_ = news.number;
            is_ready_ = true;
            break;
        case WalkNews::waiting:
            go_to(Page::walk);
            keeper_.show_now();
            break;
        case WalkNews::other_site: is_other_site_ = true; break;
        case WalkNews::begin: has_begun_ = true; break;
        case WalkNews::pressed: note("pressed "); break;
        case WalkNews::skipped: note("skipped "); break;
        case WalkNews::undone: note("undone "); break;
        case WalkNews::position: position_ = news; break;
        case WalkNews::full:
            if (walk_.is_over()) {
                keeper_.tell({title, {{"MEMORY FULL", Tone::bad, Form::large}, {"make room on the"},
                                      {"computer: delete"}, {"files not needed"}}});
                leave(Exit::main_menu);
            } else {
                remarks_.push_back({"MEMORY FULL", Tone::bad, Form::large});
            }
            break;
        case WalkNews::time_over: remarks_.push_back({"24 HOURS OVER", Tone::attention, Form::large}); break;
        case WalkNews::falling_behind: remarks_.push_back({"TOO SLOW", Tone::bad, Form::large}); break;
        case WalkNews::too_short: remarks_.push_back({"too short", Tone::attention}); break;
        case WalkNews::saved: tell_saved(); break;
        case WalkNews::closed:
            keeper_.tell({title, {{"NOTHING SAVED", Tone::attention, Form::large}, {"the walk had not"},
                                  {"begun yet"}}});
            leave(Exit::main_menu);
            break;
        case WalkNews::failed:
            keeper_.tell(memory_failed(title));
            leave(Exit::main_menu);
            break;
        case WalkNews::checkpoint:  // the screen asks the walk
        case WalkNews::route_finished:
        case WalkNews::refused: break;  // what the person saw is over
    }
}

void WalkByHand::tell_saved() {
    std::vector<Text> texts = {{"SAVED", Tone::good, Form::large}, {walk_.file_name()}};
    texts.insert(texts.end(), remarks_.begin(), remarks_.end());
    if (!walk_.has_frames()) {
        texts.push_back({"no frames", Tone::bad, Form::large});
        texts.push_back({"check the stations"});
    }
    keeper_.tell({choice_.is_refresh ? "REFRESH WALK" : "WALK", std::move(texts)});
    leave(Exit::main_menu);
}

// --- the buttons -----------------------------------------------------------------------------------------------------

void WalkByHand::go_to(Page page) {
    page_ = page;
    page_number_ = keeper_.new_page();
}

void WalkByHand::act(const Action& action, int64_t now) {
    now_ = now;
    if (action.kind == Action::checkpoint) return press(Walk::Press::next, action.number);
    if (action.kind == Action::leaving) return press(Walk::Press::same, action.number);
    if (action.page != page_number_) return;
    switch (action.kind) {
        case Action::leave: return leave(Exit::main_menu);
        case Action::other_files: return leave(Exit::other_files);
        case Action::begin: return walk_.start();
        case Action::open_menu: return open_menu();
        case Action::choose: return choose(action.number);
        case Action::go_on: return go_to(Page::walk);
        case Action::finish: return walk_.finish(now);
        default: return;
    }
}

// `seen`: the checkpoint that the person saw. When it is another one by now, or the walk has ended, nothing happens.
void WalkByHand::press(Walk::Press press, uint32_t seen) {
    if (walk_.point_of(press) != seen) return;
    walk_.press(press, now_);
    if (page_ == Page::menu) open_menu();  // a late press: the lines name other checkpoints now
}

void WalkByHand::step(uint32_t page, int64_t steps) {
    if (page == page_number_ && page_ == Page::menu) menu_.step(steps);
}

void WalkByHand::open_menu() {
    skipped_ = walk_.point_of(Walk::Press::skip);
    undone_ = walk_.point_of(Walk::Press::undo);
    lines_.clear();
    std::vector<std::string> texts;
    const auto add = [&](Line line, const std::string& text) {
        lines_.push_back(line);
        texts.push_back(text);
    };
    if (skipped_ != 0) add(Line::skip, "Skip checkpoint " + number(skipped_));
    if (undone_ != 0) add(Line::undo, "Undo press " + number(undone_));
    add(Line::finish, "Finish walk");
    add(Line::back, "Back");
    menu_ = List(std::move(texts));
    go_to(Page::menu);
}

void WalkByHand::choose(uint32_t line) {
    const Line chosen = lines_[line];
    go_to(chosen == Line::finish ? Page::finish : Page::walk);
    if (chosen == Line::skip) press(Walk::Press::skip, skipped_);
    if (chosen == Line::undo) press(Walk::Press::undo, undone_);
}

// --- the screens -----------------------------------------------------------------------------------------------------

View WalkByHand::view() const {
    View view;
    view.screen.title = choice_.is_refresh ? "REFRESH" : "WALK";
    if (walk_.is_ending() || exit_ != Exit::none) {
        view.screen.is_centred = true;
        view.screen.add(exit_ == Exit::none ? "SAVING" : "PLEASE WAIT", Tone::attention, Form::large);
        for (const Button button : {Button::up, Button::middle, Button::down}) view.no_button(button);
        return view;
    }
    switch (page_) {
        case Page::before: show_before(view); break;
        case Page::walk: show_walk(view); break;
        case Page::menu:
            view.screen.title = "WALK MENU";
            menu_.show(view, page_number_);
            break;
        case Page::finish: show_finish(view); break;
    }
    return view;
}

void WalkByHand::show_before(View& view) const {
    Screen& screen = view.screen;
    if (choice_.is_refresh) screen.title = "REFRESH WALK";
    const bool has_no_map = !choice_.is_refresh && !files_.map;
    if (has_no_map) screen.add("NO MAP", Tone::bad, Form::large);
    if (!files_.route) screen.add("NO ROUTE", Tone::bad, Form::large);
    if (choice_.has_other_period) screen.add("OTHER PERIOD", Tone::bad, Form::large);
    screen.add("site " + hex(files_.site));
    if (files_.map) screen.add("map " + hex(files_.map->id));
    if (files_.route) screen.add("route " + number(files_.route->points()) + " points");
    screen.add(room_ < 2 * HOUR ? "room for " + number(room_ / MINUTE) + " min"
                                : "room for " + number(room_ / HOUR) + " h");

    const bool is_warned = has_no_map || !files_.route || choice_.has_other_period;
    view.button(Button::up, "back", {Action::leave, page_number_});
    view.button(Button::middle, is_warned ? "walk anyway" : "start", {Action::begin, page_number_});
    if (choice_.has_other_files) view.button(Button::down, "other files", {Action::other_files, page_number_});
    else view.no_button(Button::down);
}

void WalkByHand::show_walk(View& view) const {
    Screen& screen = view.screen;
    view.no_button(Button::up);
    view.no_button(Button::middle);
    view.button(Button::down, "menu", {Action::open_menu, page_number_});
    if (!has_begun_) {
        const bool is_other_site = is_other_site_ && !clock_.has_heard();
        screen.is_centred = true;
        if (is_other_site) {
            screen.add("OTHER SITE", Tone::bad, Form::large);
            screen.add_long("stations of another site are heard");
        } else {
            screen.add("WAITING", Tone::attention, Form::large);
            screen.add("for the stations", Tone::quiet);
        }
        return stations_.show(screen);
    }
    const uint32_t next = walk_.point_of(Walk::Press::next), latest = walk_.point_of(Walk::Press::same);
    const bool has_picture = files_.map && position_;
    // The picture is on the left. Without it the place of the next checkpoint is on the right.
    const Column column = has_picture ? Column::right : Column::left;
    screen.add(time_text(walk_.seconds(now_)), Tone::plain, Form::time);
    if (files_.route && next == 0) screen.add("ROUTE FINISHED", Tone::good);
    if (next != 0) {
        screen.add_in(column, "next " + number(next), Tone::attention, Form::value);
        screen.add_in(Column::right, "of " + number(files_.route->points()), Tone::quiet);
        view.button(Button::middle, "CHECKPOINT " + number(next), {Action::checkpoint, page_number_, next});
    }
    if (latest != 0) {
        view.button(Button::up, "LEAVING " + number(latest) + " now", {Action::leaving, page_number_, latest});
    }
    if (has_picture) show_position(screen);
    else if (files_.map) screen.add("no position yet", Tone::quiet);
    else if (next != 0) screen.add_place(place_of(next), Tone::plain, Column::right);
    if (note_.empty()) screen.spare_rows = 1;
    else screen.add(note_, Tone::good);
    stations_.show(screen);
}

Point WalkByHand::place_of(uint32_t checkpoint) const {
    std::string_view parts[2];
    Point place{};
    split(files_.route->place(checkpoint), parts);
    read_metres(parts[0], place.x);  // good, or the route would have been refused
    read_metres(parts[1], place.y);
    return place;
}

void WalkByHand::show_position(Screen& screen) const {
    const MapHeader& map = files_.map->header;
    SitePicture picture{{millimetres(map.width), millimetres(map.height)}, {}, {}, 0};
    picture.dot = {rounded(position_->x, picture.area.x), rounded(position_->y, picture.area.y)};
    for (uint8_t s = 0; s < STATIONS; s++) {
        picture.stations[s] = {millimetres(map.stations[s].x), millimetres(map.stations[s].y)};
    }
    const uint32_t next = walk_.point_of(Walk::Press::next);
    if (next != 0) {
        const uint32_t around = SitePicture::CHECKPOINTS_AROUND;
        const uint32_t first = next > around ? next - around : 1;
        const uint32_t last = std::min<uint32_t>(next + around, files_.route->points());
        for (uint32_t i = first; i <= last; i++) picture.checkpoints[i - first] = place_of(i);
        picture.shown_checkpoints = last - first + 1;
        picture.next = next - first;
    }
    screen.picture = picture;
    const uint32_t heard = position_->number;
    screen.add_in(Column::right, "heard " + number(heard), heard == 0 ? Tone::bad : Tone::plain);
    screen.add_place(picture.dot, Tone::good);
}

uint32_t WalkByHand::points_left() const {
    if (!has_begun_) return files_.route->points();
    const uint32_t next = walk_.point_of(Walk::Press::next);
    return next == 0 ? 0 : files_.route->points() - next + 1;
}

void WalkByHand::show_finish(View& view) const {
    view.screen.title = "FINISH WALK?";
    view.screen.is_centred = true;
    view.screen.add(time_text(has_begun_ ? walk_.seconds(now_) : 0), Tone::plain, Form::time);
    if (files_.route) view.screen.add(number(points_left()) + " checkpoints left", Tone::attention);
    view.button(Button::up, "no, go on", {Action::go_on, page_number_});
    view.no_button(Button::middle);
    view.button(Button::down, "yes, finish", {Action::finish, page_number_});
}
