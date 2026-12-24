#include "store.h"

#include <utility>

namespace {

const std::string TEMPORARY = ".new";  // a file being replaced; left over after a power cut, removed by the next writer
constexpr size_t LONGEST_NAME = 255;   // of littlefs, in bytes

bool is_internal(const std::string& name) {
    return name[0] == '.';
}

// Whether the text is UTF-8: no byte out of place, no character written longer than needed, no surrogates.
bool is_utf8(const std::string& text) {
    constexpr uint32_t SMALLEST[] = {0, 0x80, 0x800, 0x10000};  // the smallest character with so many bytes to follow
    for (size_t i = 0; i < text.size();) {
        const uint8_t first = text[i++];
        int following = 0;
        if (first >= 0x80) {
            following = first >> 5 == 0x06 ? 1 : first >> 4 == 0x0E ? 2 : 3;
            if (following == 3 && first >> 3 != 0x1E) return false;
        }
        uint32_t character = following == 0 ? first : first & (0x3F >> following);
        for (int k = 0; k < following; k++, i++) {
            if (i >= text.size() || (text[i] & 0xC0) != 0x80) return false;
            character = character << 6 | (text[i] & 0x3F);
        }
        if (character < SMALLEST[following] || character > 0x10FFFF || (character >= 0xD800 && character < 0xE000)) {
            return false;
        }
    }
    return true;
}

// Whether a file of the user may have this name: Windows must be able to show it on the USB disk.
bool is_possible(const std::string& name) {
    if (name.empty() || name.size() > LONGEST_NAME || is_internal(name)) return false;
    if (name.back() == '.' || name.back() == ' ') return false;
    for (const char c : name) {
        const uint8_t code = c;
        if (code < 0x20 || code == 0x7F || std::string("\"*/:<>?\\|").find(c) != std::string::npos) return false;
    }
    return is_utf8(name);
}

bool same_name(const std::string& a, const std::string& b) {
    if (a.size() != b.size()) return false;
    auto lower = [](char c) { return c >= 'A' && c <= 'Z' ? static_cast<char>(c + 'a' - 'A') : c; };
    for (size_t i = 0; i < a.size(); i++) {
        if (lower(a[i]) != lower(b[i])) return false;
    }
    return true;
}

}  // namespace

Writer::Writer(FileSystem& files, std::unique_ptr<OpenFile> file, std::string replaces)
    : files_(files), file_(std::move(file)), replaces_(std::move(replaces)) {}

Writer::~Writer() {
    if (!replaces_.empty() && file_) {
        file_.reset();
        files_.remove(TEMPORARY);
    }
}

Status Writer::write(const void* data, uint32_t size) {
    if (status_ == Status::ok) status_ = file_ ? file_->write(data, size) : Status::failed;
    return status_;
}

Status Writer::commit() {
    if (status_ == Status::ok) status_ = file_ ? file_->sync() : Status::failed;
    if (status_ == Status::ok && !replaces_.empty()) {
        file_.reset();
        status_ = files_.rename(TEMPORARY, replaces_);
        if (status_ != Status::ok) files_.remove(TEMPORARY);
    }
    return status_;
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
    Status status = prepare_writing(name, stored);
    if (status == Status::ok) status = files_.open(stored, OpenMode::append, file);
    if (status == Status::ok) writer.reset(new Writer(files_, std::move(file), ""));
    return status;
}

Status Store::replace(const std::string& name, std::unique_ptr<Writer>& writer) {
    std::string stored;
    std::unique_ptr<OpenFile> file;
    Status status = prepare_writing(name, stored);
    if (status == Status::ok) status = files_.open(TEMPORARY, OpenMode::create, file);
    if (status == Status::ok) writer.reset(new Writer(files_, std::move(file), stored));
    return status;
}

Status Store::free_bytes(uint32_t& bytes) {
    std::vector<FileInfo> all;
    uint32_t blocks = 0;
    Status status = files_.free_blocks(blocks);
    if (status == Status::ok) status = files_.list(all);
    for (const FileInfo& file : all) {
        if (file.name == TEMPORARY) blocks += file.size / BLOCK_BYTES;  // the next writer removes it first
    }
    bytes = blocks * BLOCK_BYTES;
    return status;
}

// The spelling under which the file is stored.
Status Store::find(const std::string& name, std::string& stored) {
    if (!is_possible(name)) return Status::bad_name;
    std::vector<FileInfo> all;
    const Status status = files_.list(all);
    if (status != Status::ok) return status;
    for (const FileInfo& file : all) {
        if (same_name(file.name, name)) {
            stored = file.name;
            return Status::ok;
        }
    }
    return Status::not_found;
}

// Finds the spelling to write to, the given one for a new file, and removes what a power cut has left over.
Status Store::prepare_writing(const std::string& name, std::string& stored) {
    Status status = find(name, stored);
    if (status == Status::not_found) {
        stored = name;
        status = Status::ok;
    }
    if (status == Status::ok) status = files_.remove(TEMPORARY);
    return status == Status::not_found ? Status::ok : status;
}
