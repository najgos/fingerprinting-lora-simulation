#include "scan.h"

#include <algorithm>

namespace {

constexpr int64_t NOW = INT64_MIN, NEVER = INT64_MAX;

// A long measurement writes its rows in pieces of this size, each right after a frame: then the next one is still far.
constexpr uint32_t ROWS_AT_ONCE = 64;

}  // namespace

Scan::Scan(Store& store, const Plan& plan, CycleClock& clock, ScanView& view)
    : store_(store), plan_(plan), clock_(clock), view_(view), complete_(plan.nodes), skipped_(plan.nodes),
      reader_(std::make_unique<ScanReader>(store, plan.site, complete_)), cycles_(plan.frames) {}

// --- events ----------------------------------------------------------------------------------------------------------

void Scan::received(int64_t end, const uint8_t* bytes, uint32_t size, bool intact, Signal signal) {
    Frame frame;
    if (!intact || !read_frame(bytes, size, plan_.site, frame)) return;
    const CycleClock::Heard heard = clock_.received(end, frame);
    if (heard.jumped) {
        if (state_ == State::waiting) state_ = State::started;
        if (state_ == State::measuring) state_ = State::jumped;
        return;
    }
    // Already while waiting: when the clock is a little slow, a frame may tell that the first cycle has begun.
    if (state_ != State::waiting && state_ != State::measuring) return;
    const uint32_t index = heard.cycle - first_;  // of a cycle before the first one it is a huge number
    if (index >= plan_.frames) return;
    Cycle& cycle = cycles_[index];
    const uint8_t bit = 1 << (frame.station - 1);
    if ((cycle.heard & bit) != 0) return;
    cycle.heard |= bit;
    cycle.signals[frame.station - 1] = signal;
    unwritten_++;
}

int64_t Scan::wake_at() const {
    switch (state_) {
        case State::reading:
        case State::started:
        case State::jumped: return NOW;
        case State::waiting: return clock_.begin_of(first_);
        case State::measuring: return unwritten_ >= ROWS_AT_ONCE ? NOW : clock_.begin_of(first_ + plan_.frames);
        case State::shown:
        case State::closed: break;
    }
    return NEVER;
}

void Scan::run(int64_t now) {
    clock_.go_on_to(now);
    switch (state_) {
        case State::reading: read_on(); break;
        case State::started:
            std::fill(cycles_.begin(), cycles_.end(), Cycle{});
            unwritten_ = 0;
            first_ = clock_.next(now);
            state_ = State::waiting;
            break;
        case State::jumped: begin(ScanNews::again); break;
        case State::waiting:
            if (now < clock_.begin_of(first_)) break;
            state_ = State::measuring;
            show(ScanNews::begin);
            break;
        case State::measuring:
            if (now >= clock_.begin_of(first_ + plan_.frames)) {
                end();
            } else if (unwritten_ >= ROWS_AT_ONCE) {
                const Status status = write_rows();
                if (status != Status::ok) report(status);
            }
            break;
        case State::shown:
        case State::closed: break;
    }
}

// --- commands --------------------------------------------------------------------------------------------------------

void Scan::start() {
    if (state_ != State::shown || !target_) return show(ScanNews::refused);
    begin(ScanNews::waiting);
}

void Scan::skip_direction() {
    if (target_) skip(target_->direction, target_->direction);
    else show(ScanNews::refused);
}

void Scan::skip_node() {
    if (target_) skip(1, DIRECTIONS);
    else show(ScanNews::refused);
}

void Scan::skip(uint8_t first, uint8_t last) {
    // Without a recording the next power-up would forget the mark.
    Status status = name_.empty() ? create_recording() : Status::ok;
    if (status == Status::ok) status = set_marks(first, last, true);
    if (status == Status::ok) {
        status = break_off();
    } else if (state_ != State::shown && writer_) {
        return show(status == Status::no_space ? ScanNews::full : ScanNews::failed);  // the measurement goes on
    }
    if (status != Status::ok) return report(status);
    go_on(first_open());
}

void Scan::repeat(Measurement measurement) {
    if (state_ == State::reading || state_ == State::closed || !complete_.can_have(measurement)) {
        return show(ScanNews::refused);
    }
    const Status status = break_off();
    if (status != Status::ok) return report(status);
    go_on(measurement);
}

void Scan::finish() {
    break_off();
    writer_.reset();
    state_ = State::closed;
    show(ScanNews::closed);
}

// --- what comes next -------------------------------------------------------------------------------------------------

void Scan::read_on() {
    if (reader_->read_some()) return;
    Status status = reader_->status();
    if (status == Status::ok) {
        next_name_ = reader_->next_name();
        name_ = reader_->last().name;
        size_ = committed_size_ = reader_->last().size;
        // Marks left from an earlier scan do not count in a new one, `create_recording` removes them.
        if (!name_.empty()) status = read_marks(store_, plan_.site, skipped_, marks_stored_);
    }
    if (status != Status::ok) {
        state_ = State::closed;
        return show(ScanNews::failed);
    }
    // Without room for it `start` and `skip` say so.
    if (name_.empty()) create_recording();
    if (!name_.empty()) open_recording();
    std::optional<Measurement> target = reader_->interrupted();
    if (!target || skipped_.has(*target)) target = first_open();
    reader_.reset();
    tell_what_fits();
    go_on(target);
}

void Scan::go_on(std::optional<Measurement> target) {
    state_ = State::shown;
    target_ = target;
    if (target_) return show(ScanNews::next);
    show(ScanNews::finished);
    for (Measurement m{1, 1}; m.node <= plan_.nodes; m.node++) {
        for (m.direction = 1; m.direction <= DIRECTIONS; m.direction++) {
            if (skipped_.has(m) && !complete_.has(m)) view_.show({ScanNews::skipped, m});
        }
    }
}

std::optional<Measurement> Scan::first_open() const {
    for (Measurement m{1, 1}; m.node <= plan_.nodes; m.node++) {
        for (m.direction = 1; m.direction <= DIRECTIONS; m.direction++) {
            if (!complete_.has(m) && !skipped_.has(m)) return m;
        }
    }
    return {};
}

// After an error: the measurement stays the same, and does not run any more.
void Scan::report(Status status) {
    state_ = State::shown;
    show(status == Status::no_space ? ScanNews::full : ScanNews::failed);
}

Status Scan::set_marks(uint8_t first, uint8_t last, bool skipped) {
    MeasurementSet changed = skipped_;
    for (uint8_t direction = first; direction <= last; direction++) {
        const Measurement m = {target_->node, direction};
        if (skipped) changed.add(m);
        else changed.remove(m);
    }
    if (changed == skipped_) return Status::ok;
    const Status status = store_marks(changed);
    if (status == Status::ok) skipped_ = std::move(changed);
    return status;
}

Status Scan::store_marks(const MeasurementSet& marks) {
    uint32_t free = 0;
    Status status = free_blocks(free);
    if (status == Status::ok && file_blocks(marks_bytes(marks)) > free) status = Status::no_space;
    if (status == Status::ok) status = write_marks(store_, plan_.site, marks);
    marks_stored_ = marks_stored_ || status == Status::ok;
    return status;
}

// --- a measurement ---------------------------------------------------------------------------------------------------

// `kind`: `waiting` or `again`.
void Scan::begin(ScanNews::Kind kind) {
    Status status = break_off();
    if (status == Status::ok) status = open_recording();
    if (status == Status::ok) status = check_room();
    if (status == Status::ok) {
        show(kind);
        if (skipped_.has(*target_)) status = set_marks(target_->direction, target_->direction, false);
    }
    if (status == Status::ok) status = write(row(0, 0) + ",\n");
    if (status == Status::ok) status = commit();
    if (status != Status::ok) return report(status);
    state_ = State::started;
}

void Scan::end() {
    Status status = write_rows();
    if (status == Status::ok) status = write(row(0, plan_.frames) + ",\n");
    if (status == Status::ok) status = commit();
    if (status != Status::ok) return report(status);
    complete_.add(*target_);
    show(ScanNews::done);
    go_on(first_open());
}

// The frames received so far get their rows, but no end follows.
Status Scan::break_off() {
    if (state_ == State::reading || state_ == State::shown) return Status::ok;
    state_ = State::shown;
    const Status status = write_rows();
    return status == Status::ok ? commit() : status;
}

// --- the recording ---------------------------------------------------------------------------------------------------

// In this order: a power cut in between leaves no recording, and the next power-up does it all again. The file appears
// only with its whole head.
Status Scan::create_recording() {
    if (next_name_.empty()) return Status::bad_name;
    Status status = remove_marks(store_, plan_.site);
    if (status != Status::ok) return status;
    skipped_.clear();
    marks_stored_ = false;
    const std::string head = scan_head(plan_.site);
    std::unique_ptr<Writer> writer;
    status = store_.replace(next_name_, writer);
    if (status == Status::ok) status = writer->write(head.data(), head.size());
    if (status == Status::ok) status = writer->commit();
    if (status != Status::ok) return status;
    name_ = next_name_;
    size_ = committed_size_ = head.size();
    needs_line_end_ = false;
    return Status::ok;
}

Status Scan::open_recording() {
    if (writer_) return Status::ok;
    if (name_.empty()) {
        const Status status = create_recording();
        if (status != Status::ok) return status;
    }
    // The marks take their room now, also when there are none. Otherwise fewer measurements would fit after the first
    // skip than the person was told. Without room for them measuring is still possible, but `skip` has none either.
    if (!marks_stored_) store_marks(skipped_);
    uint32_t free = 0;
    Status status = free_blocks(free);
    if (status == Status::ok && free == 0) status = Status::no_space;
    if (status == Status::ok) status = store_.append(name_, writer_);
    if (status == Status::ok) status = writer_->prepare_room();
    if (status != Status::ok) writer_.reset();
    return status;
}

Status Scan::write(const std::string& text) {
    const std::string lines = (needs_line_end_ ? "\n" : "") + text;
    const Status status = writer_->write(lines.data(), lines.size());
    if (status != Status::ok) {
        drop_writer();
        return status;
    }
    size_ += lines.size();
    needs_line_end_ = false;
    return Status::ok;
}

Status Scan::commit() {
    if (size_ == committed_size_) return Status::ok;
    const Status status = writer_->commit();
    if (status == Status::ok) committed_size_ = size_;
    else drop_writer();
    return status;
}

// After an error only a new one can go on. What was not committed is lost.
void Scan::drop_writer() {
    writer_.reset();
    size_ = committed_size_;
    needs_line_end_ = true;
}

Status Scan::write_rows() {
    if (unwritten_ == 0) return Status::ok;
    std::string text;
    for (uint32_t i = 0; i < cycles_.size(); i++) {
        Cycle& cycle = cycles_[i];
        for (uint8_t s = 0; s < STATIONS; s++) {
            if (((cycle.heard & ~cycle.written) >> s & 1) == 0) continue;
            const Signal& signal = cycle.signals[s];
            text += row(s + 1, i + 1) + quarters(-2 * signal.rssi) + "," + quarters(signal.snr) + "\n";
        }
        cycle.written = cycle.heard;
    }
    unwritten_ = 0;
    return write(text);
}

// The first four columns, with a comma behind them.
std::string Scan::row(uint8_t station, uint32_t seq) const {
    return std::to_string(target_->node) + "," + std::to_string(target_->direction) + "," + std::to_string(station) +
           "," + std::to_string(seq) + ",";
}

// --- room in the flash -----------------------------------------------------------------------------------------------

// Rows not yet committed are committed first, or the recording would count twice.
Status Scan::free_blocks(uint32_t& blocks) {
    int32_t free = 0;
    Status status = commit();
    if (status == Status::ok) status = store_.free_blocks(free);
    blocks = std::max<int32_t>(free, 0);
    return status;
}

// The longest that a measurement can become, with a line end before it.
uint32_t Scan::measurement_bytes() const {
    const uint32_t start = 1 + std::to_string(plan_.nodes).size() + 9;  // LF, node and `,4,0,0,,` with its line end
    const uint32_t end = start + std::to_string(plan_.frames).size();
    const uint32_t frame = end + 13;  // `-127.5` and `-31.75` instead of nothing
    return start + STATIONS * plan_.frames * frame + end;
}

// How many whole measurements fit into so many free blocks. The recording is open, so it has at least one block.
uint32_t Scan::fitting(uint32_t free) const {
    // When a pair of blocks of the folder has been written very often, littlefs once takes two more, but only while more
    // than an eighth of the flash is free.
    if (free > 32) free -= 2;
    if (!writer_ || free == 0) return 0;
    // While the last block of a file grows, its older version stays: that is the block that is not counted.
    const uint32_t blocks = std::max<uint32_t>(file_blocks(size_), 1) + free - 1;
    return (bytes_in_blocks(blocks) - size_) / measurement_bytes();
}

Status Scan::check_room() {
    uint32_t free = 0;
    const Status status = free_blocks(free);
    if (status != Status::ok) return status;
    const bool marks_fit = !skipped_.has(*target_) || file_blocks(marks_bytes(skipped_)) <= free;
    return marks_fit && fitting(free) > 0 ? Status::ok : Status::no_space;
}

void Scan::tell_what_fits() {
    ScanNews news{ScanNews::fits};
    for (Measurement m{1, 1}; m.node <= plan_.nodes; m.node++) {
        for (m.direction = 1; m.direction <= DIRECTIONS; m.direction++) {
            if (!complete_.has(m) && !skipped_.has(m)) news.left++;
        }
    }
    uint32_t free = 0;
    if (free_blocks(free) == Status::ok) news.fitting = std::min(news.left, fitting(free));
    view_.show(news);
}
