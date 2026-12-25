#include "scan_files.h"

#include <algorithm>

#include "recording.h"

namespace {

constexpr int LINES_AT_ONCE = 500;
constexpr uint32_t MOST_FRAMES = 1000;
const std::string NAME_START = "scan-";

std::string site_lines(uint32_t site) {
    return "#lorasim-scan,1\n#site," + hex(site) + "\n";
}

// Files with other names come before the numbered ones, by name.
bool comes_before(const FileInfo& a, const FileInfo& b) {
    const auto number_a = number_of(a.name, NAME_START), number_b = number_of(b.name, NAME_START);
    if (number_a != number_b) return number_a < number_b;
    const auto small = [](char c) { return c >= 'A' && c <= 'Z' ? static_cast<char>(c - 'A' + 'a') : c; };
    return std::lexicographical_compare(a.name.begin(), a.name.end(), b.name.begin(), b.name.end(),
                                        [&](char x, char y) { return small(x) < small(y); });
}

}  // namespace

std::string scan_head(uint32_t site) {
    return site_lines(site) + "node,direction,station,seq,rssi_dbm,snr_db\n";
}

ScanReader::ScanReader(Store& store, uint32_t site, MeasurementSet& complete)
    : store_(store), head_(site_lines(site)), complete_(complete) {
    status_ = store.list(files_);
    std::sort(files_.begin(), files_.end(), comes_before);
}

bool ScanReader::read_some() {
    if (status_ != Status::ok || (!lines_ && next_ == files_.size())) return false;
    if (!lines_) {
        open(files_[next_++]);
        return status_ == Status::ok;
    }
    for (int i = 0; i < LINES_AT_ONCE; i++) {
        if (!lines_->next()) {
            status_ = lines_->status();
            lines_.reset();
            file_.reset();
            break;
        }
        take(lines_->line());
    }
    return status_ == Status::ok;
}

void ScanReader::open(const FileInfo& file) {
    status_ = store_.open(file.name, file_);
    if (status_ != Status::ok) return;
    std::string start(head_.size(), 0);
    if (file_->read(start.data(), start.size()) < 0) status_ = Status::failed;
    if (start == head_) {
        lines_.emplace(*file_);
        running_.reset();
        last_ = file;
    } else {
        file_.reset();
    }
}

// Only rows of a start or an end count here. They are whole with all their commas, also without a line end.
void ScanReader::take(std::string_view line) {
    std::string_view parts[6];
    uint32_t node, direction, seq;
    if (!split(line, parts) || parts[2] != "0" || !parts[4].empty() || !parts[5].empty() ||
        !read_number(parts[0], node) || !read_number(parts[1], direction) || !read_number(parts[3], seq)) {
        return;
    }
    const Measurement m = {node, static_cast<uint8_t>(std::min<uint32_t>(direction, DIRECTIONS + 1))};
    if (!complete_.can_have(m)) return;
    if (seq == 0) {
        running_ = last_start_ = m;
    } else if (seq <= MOST_FRAMES && running_ == m) {
        complete_.add(m);
        latest_ = m;
        running_.reset();
        last_start_.reset();
    }
}

std::string ScanReader::next_name() const {
    return ::next_name(files_, NAME_START);
}
