#include "walk.h"

#include <algorithm>
#include <cmath>

#include "text.h"

namespace {

constexpr uint32_t DAY = 86'400'000;     // ms, the longest walk
constexpr uint32_t PENDING_BYTES = 2000;  // rows of a long update are written in pieces of this size
constexpr uint32_t COUNTED_PRESSES = 100;  // in what fits
constexpr int64_t FOREIGN_CYCLES = 3;      // so long the own stations have time to be heard before those of others

// More updates than this wait for their calculation only when it is slower than the walk for good. That does not happen
// with the maps of the program, which leave more than half of the time.
constexpr uint32_t MOST_UNCALCULATED = 32;

// A coordinate in mm, inside the area also after rounding. `most`: a side of the area. For 10.7 the map holds a number
// that is a little smaller, but the edge is at 10.7.
int32_t rounded(float value, float most) {
    double limit = std::round(std::min<double>(most, LARGEST_METRES) * 1000);
    if (static_cast<float>(limit / 1000) > most) limit--;
    return static_cast<int32_t>(std::clamp(std::round(value * 1000.0), 0.0, limit));
}

std::string frame_text(uint8_t station, const Signal& signal) {
    return "frame," + std::to_string(station) + ",,," + signal_text(signal);
}

std::string point_text(uint32_t number, std::string_view place) {
    return "point," + std::to_string(number) + "," + std::string(place) + ",,";
}

std::string live_text(uint32_t heard, int32_t x, int32_t y) {
    return "live," + std::to_string(heard) + "," + metres(x) + "," + metres(y) + ",,";
}

const std::string END_TEXT = "end,,,,,";

std::string row(uint32_t time, const std::string& rest) {
    return std::to_string(time) + "," + rest + "\n";
}

// Such a press concerns the latest one that counts, not the next checkpoint.
bool goes_back(Walk::Press press) {
    return press == Walk::Press::same || press == Walk::Press::undo;
}

}  // namespace

Position WalkPositions::calculate(const UpdateRequest& request) {
    if (request.is_first) {
        live_.reset();
        random_.emplace(request.seed);
        live_.emplace(*request.map, *random_);
    }
    return live_->update(request.rssi);
}

Walk::Walk(Store& store, const WalkFiles& files, CycleClock& clock, PositionTask& task, WalkView& view, uint32_t seed)
    : store_(store), files_(files), clock_(clock), task_(task), view_(view), next_seed_(seed), recording_(store),
      frame_bytes_(row(DAY, frame_text(1, {255, -127})).size()), press_bytes_(0), live_bytes_(0),
      end_bytes_(row(DAY, END_TEXT).size()) {
    if (files.map) {
        const auto longest = [](float side) { return rounded(side, side) / 1000 * 1000 + 999; };
        const MapHeader& h = files.map->header;
        live_bytes_ = row(DAY, live_text(1, longest(h.width), longest(h.height))).size();
    }
    for (uint32_t point = 1; files.route && point <= files.route->points(); point++) {
        const std::string text = row(DAY, point_text(point, files.route->place(point)));
        press_bytes_ = std::max<uint32_t>(press_bytes_, text.size());
    }
}

// --- events ----------------------------------------------------------------------------------------------------------

void Walk::received(int64_t end, const uint8_t* bytes, uint32_t size, bool intact, Signal signal) {
    Frame frame;
    if (!intact || !read_frame(bytes, size, frame)) return;
    if (frame.site != files_.site) {
        if ((state_ == State::started || state_ == State::waiting) && !foreign_since_) foreign_since_ = end;
        return;
    }
    if (size != files_.radio.payload) return;
    go_on_to(end);
    const CycleClock::Heard heard = clock_.received(end, frame);
    if (state_ == State::waiting) first_ = clock_.next(end);
    follow_clock(end);
    if (state_ != State::walking) return;
    take(heard, frame.station, signal);
    end_when_full(time_at(end));
}

void Walk::go_on_to(int64_t now) {
    clock_.go_on_to(now);
    follow_clock(now);
}

// What the time brings, by the clock as it is now.
void Walk::follow_clock(int64_t now) {
    if (state_ == State::waiting && clock_.has_heard() && now >= clock_.begin_of(first_)) begin();
    while (state_ == State::walking && update_end(updates_ + 1) <= static_cast<uint64_t>(cycle()) * files_.period_ms &&
           update_end(updates_ + 1) <= DAY) {
        end_update();
    }
    if (state_ == State::walking && time_at(now) >= DAY) {
        show(WalkNews::time_over);
        end(DAY);
    }
}

// The time of the end of so many updates.
uint64_t Walk::update_end(uint32_t updates) const {
    return uint64_t{updates} * files_.frames * files_.period_ms;
}

// The time of a press or of the end, at most DAY. It is never before a live row, because the number of the cycle never
// goes down. After a frame has set the clock back the running cycle may begin only later.
uint32_t Walk::time_at(int64_t now) const {
    const int64_t period = files_.period_ms;
    const int64_t part = std::clamp<int64_t>((now - clock_.begin_of(clock_.cycle())) / 1000, 0, period - 1);
    return static_cast<uint32_t>(std::min<int64_t>(cycle() * period + part, DAY));
}

// When it is so many ms since cycle 0 by the clock of the receiver, as it is now.
int64_t Walk::moment_of(uint64_t time) const {
    return clock_.begin_of(first_ + static_cast<uint32_t>(time / files_.period_ms)) +
           static_cast<int64_t>(time % files_.period_ms) * 1000;
}

int64_t Walk::wake_at() const {
    switch (state_) {
        case State::opening:
        case State::started: return NOW;
        case State::waiting:
            if (clock_.has_heard()) return clock_.begin_of(first_);
            if (foreign_since_ && !foreign_shown_) {
                return *foreign_since_ + FOREIGN_CYCLES * 1000 * files_.period_ms;
            }
            return NEVER;
        case State::walking:
            if (store_now_ || pending_.size() >= PENDING_BYTES) return NOW;
            return moment_of(std::min<uint64_t>(update_end(updates_ + 1), DAY));
        case State::ending: return store_now_ || calculated_ == updates_ ? NOW : NEVER;
        case State::none: break;
    }
    return NEVER;
}

void Walk::run(int64_t now) {
    go_on_to(now);
    switch (state_) {
        case State::opening: {
            state_ = State::none;
            uint32_t bytes = 0;
            const Status status = room_for_walk(bytes);
            if (status == Status::ok) show(WalkNews::fits, seconds_in(bytes));
            else show(WalkNews::failed);
            break;
        }
        case State::started:
            first_ = clock_.next(now);
            state_ = State::waiting;
            break;
        case State::waiting:
            if (now < wake_at() || clock_.has_heard()) break;
            foreign_shown_ = true;
            show(WalkNews::other_site);
            break;
        case State::walking:
        case State::ending: store(); break;
        case State::none: break;
    }
}

// --- commands --------------------------------------------------------------------------------------------------------

void Walk::start() {
    if (state_ != State::none) return show(WalkNews::refused);
    uint32_t room = 0;
    Status status = room_for_walk(room);
    if (status == Status::ok) status = create_recording(room);
    if (status != Status::ok) return fail(status);
    seed_ = next_seed_++;
    foreign_since_.reset();
    foreign_shown_ = false;
    state_ = State::started;
}

uint32_t Walk::point_of(Press press) const {
    if (state_ != State::walking || !files_.route) return 0;
    if (goes_back(press)) return presses_.empty() ? 0 : presses_.back();
    return next_point_ > files_.route->points() ? 0 : next_point_;
}

void Walk::press(Press press, int64_t now) {
    go_on_to(now);
    const uint32_t number = point_of(press);
    if (number == 0) {
        const bool has_route = state_ == State::walking && files_.route;
        return show(has_route && !goes_back(press) ? WalkNews::route_finished : WalkNews::refused);
    }
    if (press != Press::skip) {
        latest_press_ = std::max(latest_press_, time_at(now));
        const std::string undo = "undo," + std::to_string(number) + ",,,,";
        add(latest_press_, press == Press::undo ? undo : point_text(number, files_.route->place(number)));
    }
    switch (press) {
        case Press::next:
            next_point_++;
            [[fallthrough]];
        case Press::same:
            presses_.push_back(number);
            show(WalkNews::pressed, number);
            break;
        case Press::skip:
            next_point_++;
            show(WalkNews::skipped, number);
            break;
        case Press::undo:
            presses_.pop_back();
            next_point_ = presses_.empty() ? 1 : presses_.back() + 1;
            show(WalkNews::undone, number);
            break;
    }
    show_next_point();
    end_when_full(time_at(now));
}

void Walk::finish(int64_t now) {
    go_on_to(now);
    switch (state_) {
        case State::walking: return end(time_at(now));
        case State::started:
        case State::waiting:
            recording_.close();
            state_ = State::none;
            show(WalkNews::too_short);
            return show(WalkNews::closed);
        case State::opening:
        case State::none:
        case State::ending: return show(WalkNews::refused);
    }
}

void Walk::show_next_point() {
    if (!files_.route) return;
    if (next_point_ > files_.route->points()) show(WalkNews::route_finished);
    else show(WalkNews::checkpoint, next_point_);
}

// --- a walk ----------------------------------------------------------------------------------------------------------

void Walk::begin() {
    state_ = State::walking;
    for (FrameRows& rows : rows_) rows = {-1, 0};
    latest_frame_ = latest_press_ = 0;
    presses_.clear();
    next_point_ = 1;
    store_now_ = false;
    updates_ = calculated_ = 0;
    std::fill(std::begin(levels_), std::end(levels_), Level{});
    shows_position_ = false;
    show(WalkNews::begin);
    show_next_point();
}

// A frame of the running cycle or of the one before.
void Walk::take(const CycleClock::Heard& heard, uint8_t station, Signal signal) {
    const auto cycle = static_cast<int32_t>(heard.cycle - first_);
    if (cycle < 0) return;
    FrameRows& rows = rows_[cycle % 2];
    if (rows.cycle != cycle) rows = {cycle, 0};
    const uint8_t bit = 1 << (station - 1);
    if ((rows.stations & bit) != 0) return;
    rows.stations |= bit;
    if (cycle / files_.frames == updates_) {
        levels_[station - 1].sum += signal.rssi;
        levels_[station - 1].count++;
    } else {
        store_now_ = true;  // its update is over
    }
    const uint32_t time = static_cast<uint32_t>(cycle) * files_.period_ms +
                          static_cast<uint32_t>(frame_end_us(station, files_.period_ms) / 1000);
    latest_frame_ = std::max(latest_frame_, time);
    add(time, frame_text(station, signal));
}

void Walk::end_update() {
    MeanRssi rssi;
    for (uint8_t s = 0; s < STATIONS; s++) {
        if (levels_[s].count > 0) rssi[s] = -0.5f * levels_[s].sum / levels_[s].count;
        levels_[s] = {};
    }
    updates_++;
    store_now_ = true;
    const auto time = static_cast<uint32_t>(update_end(updates_));
    if (files_.map) {
        uncalculated_.push_back(rssi);
        calculate_next();
        if (uncalculated_.size() > MOST_UNCALCULATED) {
            show(WalkNews::falling_behind);
            return end(time);
        }
    } else {
        calculated_++;
    }
    end_when_full(time);
}

void Walk::calculate_next() {
    if (is_calculating_ || uncalculated_.empty()) return;
    const UpdateRequest request{&*files_.map, calculated_ == 0, seed_, uncalculated_.front()};
    uncalculated_.erase(uncalculated_.begin());
    is_calculating_ = true;
    task_.calculate(request);
}

void Walk::calculated(const Position& position) {
    is_calculating_ = false;
    if (is_forgotten_) {
        is_forgotten_ = false;
        return calculate_next();
    }
    calculated_++;
    shows_position_ = shows_position_ || position.heard > 0;
    if (shows_position_ && position.is_known) {
        const MapHeader& h = files_.map->header;
        const int32_t x = rounded(position.x, h.width), y = rounded(position.y, h.height);
        add(static_cast<uint32_t>(update_end(calculated_)), live_text(position.heard, x, y));
        view_.show({WalkNews::position, position.heard, x, y});
        if (updates_ > calculated_) store_now_ = true;  // the next update is over too
    }
    calculate_next();
}

// The time of the row of the end, unless there is a later row.
void Walk::end(uint32_t time) {
    end_ = std::max({time, latest_press_, latest_frame_});
    state_ = State::ending;
    store_now_ = true;  // the last calculation may take longer than the update under way would
    if (updates_ == 0) show(WalkNews::too_short);
}

// Called after every row and update, so that there is always room for what follows from the next one, and for the end.
void Walk::end_when_full(uint32_t time) {
    if (state_ != State::walking || left_ >= bytes_to_end(updates_ - calculated_)) return;
    show(WalkNews::full);
    end(time);
}

void Walk::fail(Status status) {
    recording_.close();
    state_ = State::none;
    pending_.clear();
    uncalculated_.clear();
    is_forgotten_ = is_calculating_;
    show(status == Status::no_space   ? WalkNews::full
         : status == Status::bad_name ? WalkNews::no_number  // see `create_recording`
                                      : WalkNews::failed);
}

// --- the recording ---------------------------------------------------------------------------------------------------

std::string Walk::head() const {
    return "#lorasim-walk,1\n#site," + hex(files_.site) + "\n#map," + (files_.map ? hex(files_.map->id) : "none") +
           "\n#period," + std::to_string(files_.period_ms) + "\n#update," + std::to_string(files_.frames) +
           "\ntime_ms,event,number,x_m,y_m,rssi_dbm,snr_db\n";
}

// `room`: for the rows, as far as it is sure now.
Status Walk::create_recording(uint32_t room) {
    if (!is_enough(room)) return Status::no_space;
    std::vector<FileInfo> names;
    Status status = store_.list(names);
    const std::string name = next_name(names, "walk-");
    if (status == Status::ok && name.empty()) status = Status::bad_name;
    if (status != Status::ok) return status;
    show(WalkNews::waiting);
    uint32_t free = 0;
    status = recording_.create(name, head());
    if (status == Status::ok) status = recording_.open();
    if (status == Status::ok) status = recording_.free_blocks(free);
    left_ = recording_.room(free);
    return status;
}

void Walk::add(uint32_t time, const std::string& rest) {
    const std::string text = row(time, rest);
    pending_ += text;
    left_ -= std::min<uint32_t>(left_, text.size());
}

// Writes what has to be written by now, at the end also the last row.
void Walk::store() {
    const bool is_whole = state_ == State::ending && calculated_ == updates_;
    if (is_whole) add(end_, END_TEXT);
    else if (!store_now_ && pending_.size() < PENDING_BYTES) return;
    Status status = recording_.write(pending_);
    pending_.clear();
    if (status == Status::ok && (is_whole || store_now_)) status = recording_.commit();
    store_now_ = false;
    if (status != Status::ok) return fail(Status::failed);  // not `no_space`: the room was reserved
    if (!is_whole) return;
    recording_.close();
    state_ = State::none;
    show(WalkNews::saved);
}

// --- room in the flash -----------------------------------------------------------------------------------------------

Status Walk::room_for_walk(uint32_t& bytes) const {
    return room_of_new(store_, head().size(), bytes);
}

uint32_t Walk::bytes_for_update() const {
    return files_.frames * STATIONS * frame_bytes_ + live_bytes_;
}

// What must stay free while so many updates wait for their calculation: for their rows, for one more event, which can
// also be the end of an update, and for the end.
uint32_t Walk::bytes_to_end(uint32_t calculations) const {
    return (calculations + 1) * live_bytes_ + std::max(frame_bytes_, press_bytes_) + end_bytes_;
}

// For the shortest walk: one update and the end.
bool Walk::is_enough(uint32_t bytes) const {
    return bytes >= bytes_for_update() + bytes_to_end(0);
}

// How long a walk is that fits for sure into such a room.
uint32_t Walk::seconds_in(uint32_t bytes) const {
    const uint32_t others = bytes_to_end(0) + COUNTED_PRESSES * press_bytes_;
    if (!is_enough(bytes) || bytes < others) return 0;
    const uint64_t cycles = uint64_t{bytes - others} * files_.frames / bytes_for_update();
    return static_cast<uint32_t>(std::min<uint64_t>(cycles * files_.period_ms / 1000, UINT32_MAX));
}
