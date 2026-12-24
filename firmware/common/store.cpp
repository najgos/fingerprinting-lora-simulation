#include "store.h"

#include <algorithm>
#include <cstring>
#include <utility>

#include "ff.h"

namespace {

const std::string TEMPORARY = ".new";  // a file being replaced, left over after a power cut
constexpr size_t LONGEST_NAME = 255;   // of littlefs, in bytes
constexpr uint32_t RECORDING_START_BYTES = 14;

// So many blocks must be free before a new name is written: littlefs may need them to enlarge the folder. If it finds
// none, its next write stops the program with a failed assertion (littlefs 2.11.3, `pcache->block == LFS_BLOCK_NULL`).
constexpr uint32_t RESERVED_BLOCKS = 4;

bool is_internal(const std::string& name) {
    return name[0] == '.';
}

// Reads the character that begins at `at` and moves `at` behind it. False when this is not UTF-8: a byte out of place,
// a character written longer than needed, a surrogate.
bool next_character(const std::string& text, size_t& at, uint32_t& character) {
    constexpr uint32_t SMALLEST[] = {0, 0x80, 0x800, 0x10000};  // the smallest character with so many bytes to follow
    const uint8_t first = text[at++];
    int following = 0;
    if (first >= 0x80) {
        following = first >> 5 == 0x06 ? 1 : first >> 4 == 0x0E ? 2 : 3;
        if (following == 3 && first >> 3 != 0x1E) return false;
    }
    character = following == 0 ? first : first & (0x3F >> following);
    for (int k = 0; k < following; k++, at++) {
        if (at >= text.size() || (text[at] & 0xC0) != 0x80) return false;
        character = character << 6 | (text[at] & 0x3F);
    }
    return character >= SMALLEST[following] && character <= 0x10FFFF && (character < 0xD800 || character >= 0xE000);
}

}  // namespace

bool is_possible_name(const std::string& name) {
    if (name.empty() || name.size() > LONGEST_NAME || is_internal(name)) return false;
    if (name.back() == '.' || name.back() == ' ') return false;
    for (size_t at = 0; at < name.size();) {
        uint32_t character;
        if (!next_character(name, at, character) || character < 0x20 || character == 0x7F) return false;
        if (character == 0xFFFF) return false;  // it fills up the entries of a FAT disk
        if (character < 0x80 && std::strchr("\"*/:<>?\\|", character) != nullptr) return false;
    }
    return true;
}

bool same_name(const std::string& a, const std::string& b) {
    size_t i = 0, k = 0;
    while (i < a.size() && k < b.size()) {
        uint32_t of_a, of_b;
        if (!next_character(a, i, of_a) || !next_character(b, k, of_b)) return a == b;
        if (ff_wtoupper(of_a) != ff_wtoupper(of_b)) return false;
    }
    return i == a.size() && k == b.size();
}

bool is_recording_name(const std::string& name) {
    if (name.size() < 9) return false;
    const std::string start = name.substr(0, 5), end = name.substr(name.size() - 4);
    return (same_name(start, "scan-") || same_name(start, "walk-")) && same_name(end, ".csv");
}

bool is_recording_start(const void* data, uint32_t size) {
    return size >= RECORDING_START_BYTES && (std::memcmp(data, "#lorasim-scan,", RECORDING_START_BYTES) == 0 ||
                                             std::memcmp(data, "#lorasim-walk,", RECORDING_START_BYTES) == 0);
}

Writer::Writer(Store& store, std::unique_ptr<OpenFile> file, std::string replaces)
    : store_(store), file_(std::move(file)), replaces_(std::move(replaces)) {}

Writer::~Writer() {
    drop();
}

void Writer::drop() {
    if (replaces_.empty() || !file_) return;
    file_.reset();
    store_.files_.remove(TEMPORARY);
    store_.replacing_ = nullptr;
    status_ = Status::failed;
}

Status Writer::write(const void* data, uint32_t size) {
    if (status_ == Status::ok) status_ = file_ ? file_->write(data, size) : Status::failed;
    return status_;
}

Status Writer::commit() {
    if (status_ == Status::ok) status_ = file_ ? file_->sync() : Status::failed;
    if (status_ == Status::ok && !replaces_.empty()) {
        file_.reset();
        store_.replacing_ = nullptr;
        status_ = store_.move(TEMPORARY, replaces_);
        if (status_ != Status::ok) store_.files_.remove(TEMPORARY);
    }
    return status_;
}

Store::Store(FileSystem& files) : files_(files) {
    // When the power fails while a file is renamed, littlefs 2.11.3 hides another file until the first writing call,
    // and only then finishes the renaming. This call changes nothing itself, but makes littlefs finish. `remove` is not
    // enough: on the board (esp_littlefs 1.23.1, `vfs_littlefs_unlink`) it first looks for the file with `lfs_stat`,
    // which only reads, and returns when there is none. `vfs_littlefs_rename` calls `lfs_rename` in any case.
    files_.rename(TEMPORARY, TEMPORARY);
    files_.remove(TEMPORARY);
}

Status Store::list(std::vector<FileInfo>& found) {
    std::vector<FileInfo> all;
    const Status status = files_.list(all);
    found.clear();
    for (FileInfo& file : all) {
        if (!is_internal(file.name)) found.push_back(std::move(file));
    }
    return status;
}

Status Store::open(const std::string& name, std::unique_ptr<OpenFile>& file) {
    std::string stored;
    const Status status = find(name, stored);
    return status == Status::ok ? files_.open(stored, OpenMode::read, file) : status;
}

Status Store::append(const std::string& name, std::unique_ptr<Writer>& writer) {
    std::string stored;
    std::unique_ptr<OpenFile> file;
    Status status = find_or_new(name, stored);
    if (status == Status::ok && !has_name(stored)) status = check_reserve();
    if (status == Status::ok) status = files_.open(stored, OpenMode::append, file);
    if (status == Status::ok) {
        add_name(stored);
        writer.reset(new Writer(*this, std::move(file), ""));
    }
    return status;
}

Status Store::replace(const std::string& name, std::unique_ptr<Writer>& writer) {
    std::string stored;
    const Status status = find_or_new(name, stored);
    return status == Status::ok ? start_replacement(stored, writer) : status;
}

Status Store::start_replacement(const std::string& stored, std::unique_ptr<Writer>& writer) {
    if (replacing_ != nullptr) return Status::failed;
    std::unique_ptr<OpenFile> file;
    Status status = check_reserve();
    if (status == Status::ok) status = files_.open(TEMPORARY, OpenMode::create, file);
    if (status == Status::ok) {
        writer.reset(new Writer(*this, std::move(file), stored));
        replacing_ = writer.get();
    }
    return status;
}

Status Store::open_internal(const std::string& name, std::unique_ptr<OpenFile>& file) {
    return is_internal(name) ? files_.open(name, OpenMode::read, file) : Status::bad_name;
}

Status Store::replace_internal(const std::string& name, std::unique_ptr<Writer>& writer) {
    return is_internal(name) && name != TEMPORARY ? start_replacement(name, writer) : Status::bad_name;
}

Status Store::remove_internal(const std::string& name) {
    return is_internal(name) ? files_.remove(name) : Status::bad_name;
}

void Store::drop_replacement() {
    if (replacing_ != nullptr) replacing_->drop();
}

Status Store::rename(const std::string& from, const std::string& to) {
    std::string stored, target;
    Status status = find(from, stored);
    if (status == Status::ok) status = find_or_new(to, target);
    return status == Status::ok ? move(stored, target) : status;
}

Status Store::remove(const std::string& name) {
    std::string stored;
    Status status = find(name, stored);
    if (status == Status::ok) status = files_.remove(stored);
    if (status == Status::ok) {
        remove_name(stored);
        changes_++;
    }
    return status;
}

Status Store::is_recording(const std::string& name, bool& answer) {
    answer = is_recording_name(name);
    if (answer) return Status::ok;

    std::unique_ptr<OpenFile> file;
    const Status status = open(name, file);
    if (status != Status::ok) return status;
    char start[RECORDING_START_BYTES];
    const int32_t size = file->read(start, sizeof start);
    answer = size > 0 && is_recording_start(start, size);
    return size < 0 ? Status::failed : Status::ok;
}

Status Store::free_blocks(int32_t& blocks) {
    uint32_t free = 0;
    const Status status = files_.free_blocks(free);
    blocks = static_cast<int32_t>(free) - static_cast<int32_t>(RESERVED_BLOCKS);
    return status;
}

// The spelling under which the file is stored.
Status Store::find(const std::string& name, std::string& stored) {
    if (!is_possible_name(name)) return Status::bad_name;
    if (!names_known_) {
        std::vector<FileInfo> all;
        const Status status = list(all);
        if (status != Status::ok) return status;
        names_.clear();
        for (FileInfo& file : all) names_.push_back(std::move(file.name));
        names_known_ = true;
    }
    const auto found = std::find_if(names_.begin(), names_.end(), [&](const auto& n) { return same_name(n, name); });
    if (found == names_.end()) return Status::not_found;
    stored = *found;
    return Status::ok;
}

// The spelling to write to: the given one for a new file.
Status Store::find_or_new(const std::string& name, std::string& stored) {
    const Status status = find(name, stored);
    if (status != Status::not_found) return status;
    stored = name;
    return Status::ok;
}

Status Store::check_reserve() {
    uint32_t blocks = 0;
    const Status status = files_.free_blocks(blocks);
    return status == Status::ok && blocks < RESERVED_BLOCKS ? Status::no_space : status;
}

// Renames with exact names.
Status Store::move(const std::string& from, const std::string& to) {
    Status status = check_reserve();
    if (status == Status::ok) status = files_.rename(from, to);
    if (status == Status::ok) {
        remove_name(from);
        add_name(to);
        changes_++;
    }
    return status;
}

bool Store::has_name(const std::string& name) const {
    return std::find(names_.begin(), names_.end(), name) != names_.end();
}

void Store::add_name(const std::string& name) {
    if (!is_internal(name) && !has_name(name)) names_.push_back(name);
}

void Store::remove_name(const std::string& name) {
    names_.erase(std::remove(names_.begin(), names_.end(), name), names_.end());
}
