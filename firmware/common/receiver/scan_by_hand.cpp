#include "scan_by_hand.h"

#include <algorithm>

namespace {

constexpr uint32_t NAMED_SKIPS = 3;  // of a finished scan

std::string number(uint32_t value) {
    return std::to_string(value);
}

// `51 direction 1`
std::string short_text(Measurement m) {
    return number(m.node) + " direction " + number(m.direction);
}

void add_large(Screen& screen, Measurement m) {
    screen.add_in(Column::left, "node " + number(m.node), Tone::plain, Form::value);
    screen.add_in(Column::right, "direction " + number(m.direction), Tone::plain, Form::value);
}

uint32_t index_of(Measurement m) {
    return (m.node - 1) * DIRECTIONS + m.direction - 1;
}

Measurement measurement_at(uint32_t index) {
    return {index / DIRECTIONS + 1, static_cast<uint8_t>(index % DIRECTIONS + 1)};
}

}  // namespace

ScanByHand::ScanByHand(Store& store, const std::string& plan_name, const Plan& plan, CycleClock& clock,
                       const HeardStations& stations, bool has_other_plans, ScreenKeeper& keeper)
    : store_(store), plan_name_(plan_name), plan_(plan), clock_(clock), stations_(stations),
      has_other_plans_(has_other_plans), keeper_(keeper), page_number_(keeper.new_page()),
      scan_(store, plan, clock, *this) {}

int64_t ScanByHand::wake_at() const {
    const bool counts = phase_ == Phase::measuring && scan_.is_running();
    return std::min(scan_.wake_at(), counts ? clock_.begin_of(clock_.cycle() + 1) : NEVER);
}

// --- news of the scan ------------------------------------------------------------------------------------------------

void ScanByHand::show(const ScanNews& news) {
    switch (news.kind) {
        case ScanNews::fits: fitting_ = news.fitting; break;
        case ScanNews::next:
            phase_ = Phase::ready;
            measurement_ = news.measurement;
            if (read_place()) break;
            [[fallthrough]];
        case ScanNews::failed:
            keeper_.tell(memory_failed("SCAN"));
            exit_ = Exit::main_menu;
            break;
        case ScanNews::waiting:
        case ScanNews::again:
            phase_ = Phase::starting;
            keeper_.show_now();
            break;
        case ScanNews::begin: phase_ = Phase::measuring; break;
        case ScanNews::finished:
            phase_ = Phase::finished;
            skipped_.clear();
            skipped_count_ = 0;
            break;
        case ScanNews::skipped:
            if (skipped_count_++ < NAMED_SKIPS) skipped_.push_back(news.measurement);
            break;
        case ScanNews::full:
            if (scan_.shown() && !scan_.is_running()) phase_ = Phase::ready;
            keeper_.tell({"SCAN", {{"MEMORY FULL", Tone::bad, Form::large},
                                   {"make room on the"}, {"computer: delete"}, {"files not needed"}}});
            break;
        case ScanNews::done:     // the next measurement follows, or the end of the scan
        case ScanNews::refused:  // what the person saw is over
        case ScanNews::closed: break;
    }
}

// The file is open only for this: littlefs may count the blocks of an open file twice, and then less room is reported.
bool ScanByHand::read_place() {
    std::unique_ptr<OpenFile> file;
    return store_.open(plan_name_, file) == Status::ok &&
           read_node(*file, plan_, measurement_.node, place_) == Status::ok;
}

// --- the buttons -----------------------------------------------------------------------------------------------------

void ScanByHand::go_to(Page page) {
    page_ = page;
    page_number_ = keeper_.new_page();
}

void ScanByHand::act(const Action& action) {
    if (action.kind == Action::measure) return scan_.start(action.measurement);
    if (action.page != page_number_) return;
    switch (action.kind) {
        case Action::leave: return leave(Exit::main_menu);
        case Action::other_files: return leave(Exit::other_files);
        case Action::begin:
        case Action::go_on: return go_to(Page::scan);
        case Action::open_menu: return open_menu(action.measurement);
        case Action::choose: return choose(action.number);
        case Action::show_again:
            go_to(Page::scan);
            return scan_.repeat(action.measurement);
        case Action::finish: return leave(Exit::main_menu);
        default: return;
    }
}

void ScanByHand::leave(Exit exit) {
    scan_.finish();
    exit_ = exit;
}

void ScanByHand::step(uint32_t page, int64_t steps) {
    if (page != page_number_) return;
    if (page_ == Page::menu) menu_.step(steps);
    if (page_ == Page::repeat) {
        repeat_ = std::clamp<int64_t>(repeat_ + steps, 0, index_of({plan_.nodes, DIRECTIONS}));
    }
}

void ScanByHand::open_menu(Measurement seen) {
    named_ = seen;
    lines_.clear();
    if (named_.node != 0) lines_ = {Line::skip_direction, Line::skip_node};
    lines_.push_back(Line::repeat);
    if (scan_.shown() == named_ && !scan_.is_running() && scan_.first_open() != named_) {
        lines_.push_back(Line::go_to_next);
    }
    lines_.insert(lines_.end(), {Line::finish, Line::back});
    const char* const texts[] = {"Skip direction", "Skip whole node", "Repeat", "Go to next", "Finish scan", "Back"};
    std::vector<std::string> shown;
    for (const Line line : lines_) shown.push_back(texts[static_cast<uint8_t>(line)]);
    menu_ = List(shown);
    go_to(Page::menu);
}

void ScanByHand::choose(uint32_t line) {
    switch (lines_[line]) {
        case Line::repeat:
            repeat_ = scan_.latest() ? index_of(*scan_.latest()) : 0;
            return go_to(Page::repeat);
        case Line::finish: return go_to(Page::finish);
        case Line::back: return go_to(Page::scan);
        case Line::skip_direction:
            go_to(Page::scan);
            return scan_.skip_direction(named_);
        case Line::skip_node:
            go_to(Page::scan);
            return scan_.skip_node(named_);
        case Line::go_to_next:
            go_to(Page::scan);
            return scan_.go_to_next(named_);
    }
}

// --- the screens -----------------------------------------------------------------------------------------------------

View ScanByHand::view() const {
    View view;
    view.screen.title = "SCAN";
    switch (page_) {
        case Page::before: show_before(view); break;
        case Page::scan: show_scan(view); break;
        case Page::menu: show_menu(view); break;
        case Page::repeat: show_repeat(view); break;
        case Page::finish: show_finish(view); break;
    }
    return view;
}

void ScanByHand::show_before(View& view) const {
    const uint32_t left = scan_.left();
    view.screen.add_long(plan_.name);
    view.screen.add("site " + hex(plan_.site));
    view.screen.add("nodes " + number(plan_.nodes));
    view.screen.add("left " + number(left), Tone::attention);
    if (fitting_ >= left) view.screen.add("room for all", Tone::good);
    else view.screen.add("ROOM FOR " + number(fitting_), Tone::bad);
    view.button(Button::up, "back", {Action::leave, page_number_});
    view.button(Button::middle, "start", {Action::begin, page_number_});
    if (has_other_plans_) view.button(Button::down, "other plan", {Action::other_files, page_number_});
    else view.no_button(Button::down);
}

void ScanByHand::show_scan(View& view) const {
    switch (phase_) {
        case Phase::ready: show_ready(view.screen); break;
        case Phase::starting:
        case Phase::measuring: show_measuring(view.screen); break;
        case Phase::finished: show_finished(view.screen); break;
    }
    const Measurement seen = phase_ == Phase::finished ? Measurement{} : measurement_;
    view.no_button(Button::up);
    view.no_button(Button::middle);
    if (phase_ == Phase::ready) {
        view.button(Button::middle, "START measuring", {Action::measure, page_number_, 0, seen});
    }
    view.button(Button::down, "menu", {Action::open_menu, page_number_, 0, seen});
}

void ScanByHand::show_ready(Screen& screen) const {
    screen.add_in(Column::left, "node " + number(measurement_.node), Tone::plain, Form::value);
    screen.add_in(Column::left, "direction " + number(measurement_.direction), Tone::attention, Form::side_value);
    screen.add_place(place_);
    stations_.show(screen);
    screen.picture = SitePicture{plan_.area, {}, place_, measurement_.direction};
    std::copy(std::begin(plan_.stations), std::end(plan_.stations), std::begin(screen.picture->stations));
}

void ScanByHand::show_measuring(Screen& screen) const {
    add_large(screen, measurement_);
    if (phase_ == Phase::starting) return screen.add("GET READY", Tone::attention, Form::large);
    screen.add("STAND STILL", Tone::attention, Form::large);
    const uint32_t cycle = scan_.cycle();
    screen.add(number(cycle) + " of " + number(plan_.frames), Tone::plain, Form::progress);
    if (cycle == 1) return;  // not every station had its turn yet
    std::string silent;
    for (uint8_t s = 0; s < STATIONS; s++) {
        if ((scan_.heard() >> s & 1) == 0) silent += " " + number(s + 1);
    }
    if (silent.empty()) screen.add_beside("all heard", Tone::good);
    else screen.add_beside("silent" + silent, Tone::bad);
}

void ScanByHand::show_finished(Screen& screen) const {
    screen.add("ALL MEASURED", Tone::good, Form::large);
    if (skipped_count_ == 0) return;
    screen.add("skipped " + number(skipped_count_), Tone::attention);
    for (const Measurement m : skipped_) screen.add(short_text(m));
    if (skipped_count_ > skipped_.size()) screen.add("and " + number(skipped_count_ - skipped_.size()) + " more");
}

void ScanByHand::show_menu(View& view) const {
    view.screen.title = "SCAN MENU";
    menu_.show(view, page_number_);
    if (named_.node != 0) view.screen.add(short_text(named_), Tone::quiet);
    view.screen.add("left " + number(scan_.left()), Tone::quiet);
}

void ScanByHand::show_repeat(View& view) const {
    const Measurement m = measurement_at(repeat_);
    view.screen.title = "REPEAT";
    add_large(view.screen, m);
    if (scan_.is_complete(m)) view.screen.add("done", Tone::good);
    else if (scan_.is_skipped(m)) view.screen.add("skipped", Tone::attention);
    else view.screen.add("open");
    view.screen.add("hold = fast", Tone::quiet);
    view.button(Button::up, "one back", {Action::step_up, page_number_});
    view.button(Button::middle, "repeat this", {Action::show_again, page_number_, 0, m});
    view.button(Button::down, "one forward", {Action::step_down, page_number_});
}

void ScanByHand::show_finish(View& view) const {
    view.screen.title = "FINISH SCAN?";
    view.screen.is_centred = true;
    view.screen.add("left " + number(scan_.left()), Tone::attention);
    view.button(Button::up, "no, go on", {Action::go_on, page_number_});
    view.no_button(Button::middle);
    view.button(Button::down, "yes, finish", {Action::finish, page_number_});
}
