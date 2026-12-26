#include "receiver.h"

#include <algorithm>

namespace {

constexpr int64_t MESSAGE_US = 1'000'000;  // so long a message ignores every press

// Warnings are messages without a page number. Those about batteries have the devices, together with this bit.
constexpr uint32_t BATTERY_MESSAGE = 1u << 31;
constexpr uint32_t RADIO_MESSAGE = 1u << 30;

const std::vector<std::string> MAIN_MENU = {"Scan", "Refresh walk", "Walk", "Information"};
constexpr uint32_t INFORMATION_LINE = 3;

struct KindWords {
    const char *title, *refused, *none;
};
constexpr KindWords WORDS[FILE_KINDS] = {
    {"WHICH PLAN?", "PLAN REFUSED", nullptr},
    {"WHICH MAP?", "MAP REFUSED", "no map"},
    {"WHICH ROUTE?", "ROUTE REFUSED", "no route"},
};

uint8_t index_of(FileKind kind) {
    return static_cast<uint8_t>(kind);
}

}  // namespace

Receiver::Receiver(Store& store, Display& display, PositionTask& task, DiskDriver& usb, SerialPort& port,
                   const ReceiverMemory& memory, uint32_t seed)
    : store_(store), display_(display), task_(task), memory_(memory), seed_(seed),
      disk_(store, usb, port, static_cast<uint8_t*>(memory.bytes), memory.disk_bytes, *this) {}

void Receiver::begin(uint16_t millivolts) {
    millivolts_ = millivolts;
    open_main_menu();
    show_now();
}

// --- events ----------------------------------------------------------------------------------------------------------

void Receiver::received(int64_t end, const uint8_t* bytes, uint32_t size, bool intact, Signal signal) {
    forget_before(end);
    if (!has_activity()) return;
    Frame frame;
    if (intact && read_frame(bytes, size, site_, frame)) {
        stations_.received(frame, signal, end);
        const bool is_on_screen = shows_warning() && !has_radio_warning_ && is_weak(frame.station);
        if (frame.battery < WEAK_BATTERY && !is_on_screen) weak_[frame.station] = frame.battery;
    }
    if (scan_) scan_->received(end, bytes, size, intact, signal);
    if (walk_) walk_->received(end, bytes, size, intact, signal);
    update();
}

void Receiver::measured_battery(uint16_t millivolts, bool is_sure, int64_t now) {
    forget_before(now);
    millivolts_ = millivolts;
    const bool is_on_screen = shows_warning() && !has_radio_warning_ && is_weak(0);
    if (millivolts < WEAK_BATTERY && is_sure && !is_on_screen) weak_[0] = millivolts;
    update();
}

// A failure that is over before the person could be told is of no use any more. What is on the screen stays there.
void Receiver::radio_changed(bool answers, int64_t time) {
    forget_before(time);
    has_radio_warning_ = !answers || (has_radio_warning_ && shows_warning());
    update();
}

void Receiver::changed(Button button, bool is_low, int64_t time) {
    forget_before(time);
    if (!buttons_.changed(button, is_low, time)) return;
    // What was due before the press comes before it: a measurement that is over cannot be skipped any more.
    while (is_activity_ready() && activity_wake_at() <= time) run_activity(time);
    if (time >= shown_.front().accepts_from) {
        const Action action = shown_.front().actions[static_cast<uint8_t>(button)];
        if (action.kind == Action::step_up || action.kind == Action::step_down) {
            held_ = action;
            buttons_.repeat();
        }
        act(action);
    }
    update();
}

void Receiver::happened(UsbEvent::Kind kind, int64_t time) {
    forget_before(time);
    with_disk([&] { disk_.happened(kind, time); });
    update();
}

void Receiver::wrote(const std::string& bytes, int64_t time) {
    forget_before(time);
    with_disk([&] { disk_.receive(bytes, time); });
    if (store_.changes() != changes_) ask_free();
    update();
}

void Receiver::calculated(const Position& position, int64_t now) {
    forget_before(now);
    if (walk_) walk_->calculated(position, now);
    update();
}

std::optional<RadioSettings> Receiver::radio() const {
    if (scan_) return plan_.radio;
    if (walk_) return walk_files_.radio;
    return {};
}

int64_t Receiver::wake_at() const {
    const int64_t wake = std::min({buttons_.wake_at(), activity_wake_at(), disk_.wake_at()});
    return has_activity() ? std::min(wake, stations_.wake_at()) : wake;
}

void Receiver::run(int64_t now) {
    forget_before(now);
    if (activity_wake_at() <= now) run_activity(now);
    if (disk_.wake_at() <= now) with_disk([&] { disk_.run(now); });
    stations_.run(now);
    const uint32_t steps = buttons_.run(now);
    if (steps > 0) {
        // Not on a page that has opened under the finger, and not under a message.
        if (shown_.back().message == 0) step(held_.page, held_.kind == Action::step_up ? -int64_t{steps} : steps);
        else buttons_.stop();
    }
    update();
}

int64_t Receiver::activity_wake_at() const {
    return scan_ ? scan_->wake_at() : walk_ ? walk_->wake_at() : NEVER;
}

void Receiver::run_activity(int64_t now) {
    if (scan_) scan_->run(now);
    if (walk_) walk_->run(now);
    leave_when_over();
}

// --- the USB disk ----------------------------------------------------------------------------------------------------

// Something that can make the disk go. Then the free room is another one.
template <typename Work>
void Receiver::with_disk(const Work& work) {
    const bool was_there = disk_.is_on_screen();
    work();
    if (was_there && !disk_.is_on_screen()) open_main_menu();
}

// It comes in place of the main menu, after the messages that would come before that.
bool Receiver::is_free_for_disk() const {
    return !has_activity() && page_ == Page::main_menu && messages_.empty() && !shows_warning();
}

// --- the screen ------------------------------------------------------------------------------------------------------

// All later calls are about this time or a later one.
void Receiver::forget_before(int64_t time) {
    now_ = time;
    const auto is_later = [&](const Shown& shown) { return shown.since > time; };
    const auto later = std::find_if(shown_.begin(), shown_.end(), is_later);
    if (later - shown_.begin() > 1) shown_.erase(shown_.begin(), later - 1);
}

void Receiver::update() {
    leave_when_over();
    if (disk_.is_kept_away() && is_free_for_disk()) disk_.let_come(now_);
    show_now();
}

// The same message does not wait twice: a computer that tries again and again would fill the memory with `NO DISK`.
void Receiver::tell(const Message& message) {
    const auto is_same = [&](const WaitingMessage& waiting) {
        const std::vector<Text>&a = waiting.message.texts, &b = message.texts;
        return waiting.message.title == message.title &&
               std::equal(a.begin(), a.end(), b.begin(), b.end(),
                          [](const Text& one, const Text& other) { return one.text == other.text; });
    };
    if (std::none_of(messages_.begin(), messages_.end(), is_same)) messages_.push_back({new_page(), message});
}

void Receiver::drop_disk_messages() {
    const auto is_about_disk = [](const WaitingMessage& waiting) { return waiting.message.is_about_disk; };
    messages_.erase(std::remove_if(messages_.begin(), messages_.end(), is_about_disk), messages_.end());
}

void Receiver::show_now() {
    const View view = this->view();
    std::string text = text_form(view.screen);
    const bool is_new = shown_.empty() || text != shown_text_;
    if (is_new) {
        shown_.push_back({});
        shown_.back().number = ++last_shown_;
        shown_.back().message = view.message;
        shown_text_ = std::move(text);
    }
    std::copy(std::begin(view.actions), std::end(view.actions), std::begin(shown_.back().actions));
    if (is_new) display_.show(view.screen, last_shown_);
}

// Screens that were to come before this one were never whole.
void Receiver::appeared(uint32_t number, int64_t time) {
    const auto shown = std::find_if(shown_.begin(), shown_.end(), [&](const Shown& s) { return s.number == number; });
    if (shown == shown_.end()) return;
    const auto is_to_come = [](const Shown& s) { return s.since == NEVER; };
    const auto first = std::find_if(shown_.begin(), shown, is_to_come);
    shown->since = time;
    shown->accepts_from = shown->message != 0 ? time + MESSAGE_US : time;
    // A message that has only changed its battery at the top does not begin anew.
    const bool stays = shown->message != 0 && first != shown_.begin() && (first - 1)->message == shown->message;
    if (stays) shown->accepts_from = (first - 1)->accepts_from;
    shown_.erase(first, shown);
}

// The disk, or a message, or what is under it. Warnings come after all other messages, and never cover a measurement or
// walk.
View Receiver::view() const {
    View view;
    if (disk_.is_on_screen()) {
        view = disk_.view();
    } else if (!messages_.empty()) {
        const WaitingMessage& first = messages_.front();
        view = message_view(first.message, first.number);
    } else if (is_reading_ || (has_activity() && !is_activity_ready())) {
        view.screen.title = "READING";
        view.screen.is_centred = true;
        view.screen.add("reading the files", Tone::quiet);
        view.no_buttons();
    } else if (shows_warning()) {
        view = warning_view();
    } else {
        view = scan_ ? scan_->view() : walk_ ? walk_->view() : page_view();
    }
    view.screen.battery = millivolts_;
    return view;
}

View Receiver::message_view(const Message& message, uint32_t number) const {
    View view;
    view.screen.title = message.title;
    view.screen.texts = message.texts;
    view.screen.is_centred = message.is_centred;
    view.message = number;
    view.no_button(Button::up);
    view.button(Button::middle, "ok", {Action::close, 0, number});
    view.no_button(Button::down);
    return view;
}

bool Receiver::shows_warning() const {
    bool is_waiting = has_radio_warning_;
    for (uint8_t device = 0; device < DEVICES; device++) {
        is_waiting = is_waiting || (is_weak(device) && (reported_ >> device & 1) == 0);
    }
    if (!is_waiting || disk_.is_on_screen() || !messages_.empty() || is_reading_) return false;
    if (has_activity()) return is_activity_ready() && (scan_ ? scan_->can_be_covered() : walk_->can_be_covered());
    return page_ == Page::main_menu;
}

// That of the radio comes first.
View Receiver::warning_view() const {
    if (has_radio_warning_) return message_view(radio_failed(), RADIO_MESSAGE);
    std::vector<Text> texts = {{"BATTERY WEAK", Tone::bad, Form::large}};
    uint32_t number = BATTERY_MESSAGE;
    for (uint8_t device = 0; device < DEVICES; device++) {
        if (!is_weak(device) || (reported_ >> device & 1) != 0) continue;
        number |= 1u << device;
        const std::string name = device == 0 ? "receiver " : "station " + std::to_string(device) + " ";
        texts.push_back({name + voltage(weak_[device])});
    }
    texts.push_back({"charge soon", Tone::quiet});
    return message_view({"BATTERY", std::move(texts)}, number);
}

View Receiver::page_view() const {
    View view;
    switch (page_) {
        case Page::main_menu:
            view.screen.title = "RECEIVER";
            list_.show(view, page_number_);
            view.screen.add("free " + free_, Tone::quiet);
            break;
        case Page::files:
            view.screen.title = WORDS[index_of(kind_)].title;
            list_.show(view, page_number_);
            break;
        case Page::information:
            view.screen.title = "INFORMATION";
            if (shows_batteries_) {
                view.screen.add("battery", Tone::quiet);
                for (uint8_t station = 1; station <= STATIONS; station++) {
                    const auto battery = stations_.battery(station);
                    const bool is_good = battery && *battery >= WEAK_BATTERY;
                    view.screen.add(std::to_string(station) + " " + (battery ? voltage(*battery) : "unknown"),
                                    is_good ? Tone::plain : Tone::bad);
                }
            } else {
                view.screen.texts = information_;
            }
            view.no_button(Button::up);
            view.button(Button::middle, "back", {Action::leave, page_number_});
            view.button(Button::down, "more", {Action::more, page_number_});
            break;
    }
    return view;
}

// --- the buttons -----------------------------------------------------------------------------------------------------

void Receiver::act(const Action& action) {
    switch (action.kind) {
        case Action::nothing: return;
        case Action::step_up: return step(action.page, -1);
        case Action::step_down: return step(action.page, 1);
        case Action::close:
            if ((action.number & BATTERY_MESSAGE) != 0) {
                reported_ |= action.number & ~BATTERY_MESSAGE;
            } else if (action.number == RADIO_MESSAGE) {
                has_radio_warning_ = false;
            } else if (!messages_.empty() && messages_.front().number == action.number) {
                messages_.erase(messages_.begin());
            }
            return;
        default: break;
    }
    if (scan_) return scan_->act(action);
    if (walk_) return walk_->act(action, now_);
    if (action.page != page_number_) return;
    if (action.kind == Action::leave) return open_main_menu();
    if (action.kind == Action::more) shows_batteries_ = !shows_batteries_;
    if (action.kind != Action::choose) return;
    if (page_ == Page::files) choose_file(action.number);
    else choose_in_main_menu(action.number);
}

void Receiver::step(uint32_t page, int64_t steps) {
    if (scan_) return scan_->step(page, steps);
    if (walk_) return walk_->step(page, steps);
    if (page == page_number_) list_.step(steps);
}

// The person has left the scan or walk, or an error has.
void Receiver::leave_when_over() {
    const Exit exit = scan_ ? scan_->exit() : walk_ ? walk_->exit() : Exit::none;
    if (exit == Exit::none) return;
    if (walk_) seed_ = walk_->next_seed();
    scan_.reset();
    walk_.reset();
    if (exit == Exit::other_files) choose_files();
    else open_main_menu();
}

// --- main menu and information ---------------------------------------------------------------------------------------

void Receiver::open_main_menu() {
    is_reading_ = true;  // with a full flash it takes seconds to know the free room
    show_now();
    ask_free();
    is_reading_ = false;
    page_ = Page::main_menu;
    page_number_ = new_page();
    list_ = List(MAIN_MENU, main_line_);
}

void Receiver::ask_free() {
    changes_ = store_.changes();
    int32_t blocks = 0;
    if (store_.free_blocks(blocks) == Status::ok) {
        const uint32_t tenths = uint64_t{BLOCK_BYTES} * std::max<int32_t>(blocks, 0) / 100'000;
        free_ = std::to_string(tenths / 10) + "." + std::to_string(tenths % 10) + " MB";
    } else {
        free_ = "?";
    }
}

// The disk stays away from here on: opening a recording writes to the flash, and the map needs the memory of the disk.
void Receiver::choose_in_main_menu(uint32_t line) {
    if (!disk_.keep_away(now_)) return;
    main_line_ = line;
    if (line == INFORMATION_LINE) return open_information();
    activity_ = static_cast<Activity>(line);
    std::fill(std::begin(asked_), std::end(asked_), false);
    choose_files();
}

void Receiver::open_information() {
    is_reading_ = true;
    show_now();
    if (find_site_files(store_, files_) != Status::ok) {
        tell(memory_failed("INFORMATION"));
        return open_main_menu();
    }
    Screen screen;
    describe_plan(screen);
    screen.add("recordings " + std::to_string(files_.recordings));
    screen.add("free " + free_);
    information_ = std::move(screen.texts);
    shows_batteries_ = false;
    is_reading_ = false;
    page_ = Page::information;
    page_number_ = new_page();
}

// The plan in use, for the information.
void Receiver::describe_plan(Screen& screen) {
    const std::vector<std::string>& plans = files_.of(FileKind::plan);
    const std::optional<std::string>& latest = latest_[index_of(FileKind::plan)];
    const bool is_chosen = latest && std::find(plans.begin(), plans.end(), *latest) != plans.end();
    if (plans.empty()) return screen.add("there is no plan", Tone::attention);
    if (plans.size() > 1 && !is_chosen) return screen.add("no plan chosen yet", Tone::attention);
    std::unique_ptr<OpenFile> file;
    std::string problem = open_to_read(store_, is_chosen ? *latest : plans[0], file);
    if (problem.empty()) problem = read_plan(*file, plan_);
    if (!problem.empty()) return screen.add("the plan is bad", Tone::bad);
    screen.add_long(plan_.name);
    screen.add("site " + hex(plan_.site));
    screen.add("nodes " + std::to_string(plan_.nodes));
}

// --- the files -------------------------------------------------------------------------------------------------------

std::string Receiver::activity_title() const {
    switch (activity_) {
        case Activity::scan: return "SCAN";
        case Activity::refresh_walk: return "REFRESH WALK";
        case Activity::walk: break;
    }
    return "WALK";
}

bool Receiver::needs(FileKind kind) const {
    switch (kind) {
        case FileKind::plan: return true;
        case FileKind::map: return activity_ == Activity::walk;  // a refresh walk never uses a map
        case FileKind::route: break;
    }
    return activity_ != Activity::scan;
}

void Receiver::choose_files() {
    is_reading_ = true;
    show_now();
    has_plan_ = false;
    walk_files_ = WalkFiles{};
    if (find_site_files(store_, files_) != Status::ok) {
        tell(memory_failed(activity_title()));
        return open_main_menu();
    }
    go_on_with(0);
}

// Goes on with this kind and those after it, as far as the person does not have to choose.
void Receiver::go_on_with(uint8_t first) {
    for (uint8_t i = first; i < FILE_KINDS; i++) {
        const auto kind = static_cast<FileKind>(i);
        const std::vector<std::string>& names = files_.of(kind);
        const bool is_there = needs(kind) && !names.empty();
        // A walk without a plan is possible, but only with a map.
        if (kind != FileKind::plan && !has_plan_ && !walk_files_.map && !(kind == FileKind::map && is_there)) {
            tell({activity_title(), {{"NO PLAN", Tone::bad, Form::large}, {"copy plan.csv from"}, {"the computer"}}});
            return open_main_menu();
        }
        if (!is_there) continue;
        if (names.size() > 1 || asked_[i]) return open_files(kind);
        if (!take(kind, names[0])) return;
    }
    open_activity();
}

void Receiver::open_files(FileKind kind) {
    kind_ = kind;
    asked_[index_of(kind)] = true;
    const std::optional<std::string>& latest = latest_[index_of(kind)];
    const std::vector<std::string>& names = files_.of(kind);
    uint32_t chosen = latest == "" ? names.size() : 0;  // the line behind the files
    for (uint32_t i = 0; i < names.size(); i++) {
        if (latest == names[i]) chosen = i;
    }
    list_ = List(lines_of(kind), chosen);
    is_reading_ = false;
    page_ = Page::files;
    page_number_ = new_page();
}

// The files, `no map` or `no route`, and `Back`.
std::vector<std::string> Receiver::lines_of(FileKind kind) const {
    std::vector<std::string> others = {"Back"};
    if (kind != FileKind::plan) others.insert(others.begin(), WORDS[index_of(kind)].none);
    std::vector<std::string> lines = shown_names(files_.of(kind), others);
    lines.insert(lines.end(), others.begin(), others.end());
    return lines;
}

void Receiver::choose_file(uint32_t line) {
    const std::vector<std::string>& names = files_.of(kind_);
    if (line == list_.size() - 1) return open_main_menu();
    const std::string name = line < names.size() ? names[line] : "";
    latest_[index_of(kind_)] = name;
    is_reading_ = true;
    show_now();
    if (name.empty() || take(kind_, name)) go_on_with(index_of(kind_) + 1);
}

// Reads the file. When it is refused, the message is ready, and under it the page that comes after it.
bool Receiver::take(FileKind kind, const std::string& name) {
    std::unique_ptr<OpenFile> file;
    std::string problem = open_to_read(store_, name, file);
    if (problem.empty()) problem = read(kind, *file);
    if (!problem.empty()) {
        refuse(kind, name, problem);
        return false;
    }
    if (kind == FileKind::plan) plan_name_ = name;
    return true;
}

// The result is why the file is refused, or empty.
std::string Receiver::read(FileKind kind, OpenFile& file) {
    std::string problem;
    switch (kind) {
        case FileKind::plan:
            problem = read_plan(file, plan_);
            has_plan_ = problem.empty();
            if (has_plan_) walk_files_.take_from(plan_);
            break;
        case FileKind::map: {
            Map map;
            const auto site = has_plan_ ? std::optional(plan_.site) : std::nullopt;
            problem = read_map(file, site, memory_.bytes, memory_.map_bytes, map);
            if (problem.empty()) walk_files_.take_from(map);
            break;
        }
        case FileKind::route:
            problem = walk_files_.route.emplace().read(file, walk_files_.site);
            if (!problem.empty()) walk_files_.route.reset();
            break;
    }
    return problem;
}

void Receiver::refuse(FileKind kind, const std::string& name, const std::string& reason) {
    Screen screen;
    screen.add(WORDS[index_of(kind)].refused, Tone::bad, Form::large);
    const std::vector<std::string>& names = files_.of(kind);
    const auto place = std::find(names.begin(), names.end(), name) - names.begin();
    screen.add(lines_of(kind)[place], Tone::attention);
    screen.add_long(reason);
    Message message = {activity_title(), std::move(screen.texts)};
    message.is_centred = false;  // the reason can be long
    tell(message);
    if (is_choice(kind)) open_files(kind);
    else open_main_menu();
}

// From here on the receiver hears the stations of the site.
void Receiver::open_activity() {
    const bool is_scan = activity_ == Activity::scan;
    site_ = is_scan ? plan_.site : walk_files_.site;
    const uint32_t period = is_scan ? plan_.period_ms : walk_files_.period_ms;
    if (!clock_ || clock_site_ != site_ || clock_period_ != period) {
        clock_.emplace(period, now_);
        clock_site_ = site_;
        clock_period_ = period;
    }
    stations_.listen(period);
    is_reading_ = false;
    const bool has_others = std::any_of(std::begin(asked_), std::end(asked_), [](bool asked) { return asked; });
    ScreenKeeper& keeper = *this;
    if (is_scan) {
        scan_.emplace(store_, plan_name_, plan_, *clock_, stations_, has_others, keeper);
    } else {
        const bool has_other_period = walk_files_.map && has_plan_ && plan_.period_ms != period;
        const WalkByHand::Choice choice = {activity_ == Activity::refresh_walk, has_other_period, has_others};
        walk_.emplace(store_, walk_files_, choice, *clock_, stations_, task_, seed_, keeper);
    }
}
