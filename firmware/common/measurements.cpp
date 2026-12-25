#include "measurements.h"

#include <algorithm>

#include "text.h"

namespace {

const std::string HEAD = "#lorasim-skipped,1\n";

std::string marks_name(uint32_t site) {
    return ".skipped-" + hex(site);
}

}  // namespace

bool MeasurementSet::can_have(Measurement m) const {
    return m.node >= 1 && m.node <= nodes_ && m.direction >= 1 && m.direction <= DIRECTIONS;
}

uint32_t MeasurementSet::count_with(const MeasurementSet& other) const {
    uint32_t count = 0;
    for (size_t i = 0; i < bits_.size(); i++) {
        count += __builtin_popcount(static_cast<unsigned>(bits_[i] | other.bits_[i]));
    }
    return count;
}

Status read_marks(Store& store, uint32_t site, MeasurementSet& skipped, bool& stored) {
    skipped.clear();
    stored = false;
    std::unique_ptr<OpenFile> file;
    Status status = store.open_internal(marks_name(site), file);
    if (status == Status::not_found) return Status::ok;
    if (status != Status::ok) return status;
    std::string head(HEAD.size(), 0);
    const int32_t head_size = file->read(head.data(), head.size());
    if (head_size < 0) return Status::failed;
    if (head != HEAD) return Status::ok;  // of another version of the firmware
    // The site id goes with the nodes, so the size is always right.
    const auto size = static_cast<int32_t>(skipped.bytes().size());
    const int32_t found = file->read(skipped.bytes().data(), size);
    stored = found == size;
    if (!stored) skipped.clear();
    return found < 0 ? Status::failed : Status::ok;
}

Status write_marks(Store& store, uint32_t site, const MeasurementSet& skipped) {
    std::unique_ptr<Writer> writer;
    Status status = store.replace_internal(marks_name(site), writer);
    if (status == Status::ok) status = writer->write(HEAD.data(), HEAD.size());
    if (status == Status::ok) status = writer->write(skipped.bytes().data(), skipped.bytes().size());
    const std::string filling(marks_bytes(skipped) - HEAD.size() - skipped.bytes().size(), 0);
    if (status == Status::ok) status = writer->write(filling.data(), filling.size());
    return status == Status::ok ? writer->commit() : status;
}

Status remove_marks(Store& store, uint32_t site) {
    const Status status = store.remove_internal(marks_name(site));
    return status == Status::not_found ? Status::ok : status;
}

uint32_t marks_bytes(const MeasurementSet& skipped) {
    return std::max<uint32_t>(HEAD.size() + skipped.bytes().size(), SMALL_FILE_BYTES + 1);
}
