#include "recording.h"

#include <algorithm>
#include <cstdio>

#include "text.h"

namespace {

const std::string ENDING = ".csv";
constexpr size_t MOST_DIGITS = 9;  // of the number in a name
constexpr uint32_t HIGHEST_NUMBER = 999'999'999;

// The largest file that fits into so many blocks. Every block of a file but the first begins with links to earlier
// ones: block i with one more than the zeros at the end of i in binary, 4 bytes each (DESIGN.md of littlefs, "CTZ
// skip-lists"). The blocks 1 to n have 2 n - (ones in n).
uint32_t bytes_in_blocks(uint32_t blocks) {
    if (blocks == 0) return SMALL_FILE_BYTES;
    uint32_t links = 2 * (blocks - 1);
    for (uint32_t rest = blocks - 1; rest > 0; rest >>= 1) links -= rest & 1;
    return blocks * BLOCK_BYTES - 4 * links;
}

// How many of the free blocks the rows can have. When a pair of blocks of the folder has been written very often,
// littlefs once takes two more, but only while more than an eighth of the flash is free.
uint32_t for_rows(uint32_t free_blocks) {
    return free_blocks > 32 ? free_blocks - 2 : free_blocks;
}

// How many bytes can follow in a file with blocks of its own, when so many more are free. While the last block of a
// file grows, its older version stays: that is the block that is not counted.
uint32_t room_behind(uint32_t size, uint32_t free_blocks) {
    if (free_blocks == 0) return 0;
    return bytes_in_blocks(std::max<uint32_t>(file_blocks(size), 1) + free_blocks - 1) - size;
}

}  // namespace

std::string signal_text(const Signal& signal) {
    return quarters(-2 * signal.rssi) + "," + quarters(signal.snr);
}

std::optional<uint32_t> number_of(const std::string& name, const std::string& start) {
    const size_t rest = start.size() + ENDING.size();
    if (name.size() <= rest || name.size() > rest + MOST_DIGITS) return {};
    if (!same_name(name.substr(0, start.size()), start) ||
        !same_name(name.substr(name.size() - ENDING.size()), ENDING)) {
        return {};
    }
    uint32_t number;
    const std::string_view digits(&name[start.size()], name.size() - rest);
    return read_number(digits, number) ? std::optional(number) : std::nullopt;
}

// A number with more digits would not be recognised later: the next recording would get the same name and take the place
// of this one.
std::string next_name(const std::vector<FileInfo>& files, const std::string& start) {
    uint32_t highest = 0;
    for (const FileInfo& file : files) highest = std::max(highest, number_of(file.name, start).value_or(0));
    if (highest >= HIGHEST_NUMBER) return "";
    char digits[12];
    std::snprintf(digits, sizeof digits, "%03lu", static_cast<unsigned long>(highest) + 1);
    return start + digits + ENDING;
}

Status room_of_new(Store& store, uint32_t head_bytes, uint32_t& bytes) {
    // The new name can divide one pair of blocks of the folder, which takes two more. The temporary name before it
    // divides none: half of every pair is free in an arranged folder, and when it is arranged again that name is gone.
    constexpr uint32_t FOLDER_BLOCKS = 2;
    bytes = 0;
    int32_t free = 0;
    Status status = store.free_blocks(free);
    if (status != Status::ok || free <= 0) return status;
    status = store.arrange_folder();
    if (status == Status::ok) status = store.free_blocks(free);
    if (status != Status::ok) return status;
    const uint32_t taken = std::max<uint32_t>(file_blocks(head_bytes), 1) + FOLDER_BLOCKS;
    if (free <= static_cast<int32_t>(taken)) return Status::ok;
    // The folder may also take fewer: with one block more the rows can have less, see `for_rows`.
    uint32_t blocks = UINT32_MAX;
    for (uint32_t spared = 0; spared <= FOLDER_BLOCKS; spared++) {
        blocks = std::min(blocks, for_rows(free - taken + spared));
    }
    bytes = room_behind(head_bytes, blocks);
    return Status::ok;
}

uint32_t file_blocks(uint32_t size) {
    uint32_t blocks = size / BLOCK_BYTES;
    while (bytes_in_blocks(blocks) < size) blocks++;
    return blocks;
}

Status Recording::create(const std::string& name, const std::string& head) {
    Status status = close();
    name_.clear();
    std::unique_ptr<Writer> writer;
    if (status == Status::ok) status = store_.replace(name, writer);
    if (status == Status::ok) status = writer->write(head.data(), head.size());
    if (status == Status::ok) status = writer->commit();
    if (status != Status::ok) return status;
    name_ = name;
    size_ = committed_size_ = head.size();
    needs_line_end_ = false;
    return Status::ok;
}

void Recording::go_on_with(const FileInfo& file) {
    name_ = file.name;
    size_ = committed_size_ = file.size;
    needs_line_end_ = true;
}

Status Recording::open() {
    if (writer_) return Status::ok;
    uint32_t free = 0;
    Status status = free_blocks(free);
    if (status == Status::ok && free == 0) status = Status::no_space;
    if (status == Status::ok) status = store_.append(name_, writer_);
    if (status == Status::ok) status = writer_->prepare_room();
    if (status != Status::ok) writer_.reset();
    return status;
}

Status Recording::close() {
    const Status status = commit();
    writer_.reset();
    return status;
}

Status Recording::write(const std::string& rows) {
    const std::string text = (needs_line_end_ ? "\n" : "") + rows;
    const Status status = writer_->write(text.data(), text.size());
    if (status != Status::ok) {
        drop();
        return status;
    }
    size_ += text.size();
    needs_line_end_ = false;
    return Status::ok;
}

Status Recording::commit() {
    if (size_ == committed_size_) return Status::ok;
    const Status status = writer_->commit();
    if (status == Status::ok) committed_size_ = size_;
    else drop();
    return status;
}

// After an error only a new writer can go on.
void Recording::drop() {
    writer_.reset();
    size_ = committed_size_;
    needs_line_end_ = true;
}

Status Recording::free_blocks(uint32_t& blocks) {
    int32_t free = 0;
    Status status = commit();
    if (status == Status::ok) status = store_.free_blocks(free);
    blocks = std::max<int32_t>(free, 0);
    return status;
}

uint32_t Recording::room(uint32_t free_blocks) const {
    return writer_ ? room_behind(size_, for_rows(free_blocks)) : 0;
}
