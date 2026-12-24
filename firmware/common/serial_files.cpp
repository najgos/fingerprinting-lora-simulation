#include "serial_files.h"

#include <algorithm>
#include <charconv>
#include <cstdio>

#include "crc32.h"

namespace {

constexpr uint32_t PART_BYTES = 3072;    // of a file
constexpr uint32_t LONGEST_LINE = 4200;  // a part in base64 and up to 100 characters before it; a name is shorter
constexpr uint32_t CRC_DIGITS = 8;

const char BASE64[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
const char* const TRANSFER_ENDED = "restart the device has given up the transfer";

// The text up to the next space. `text` moves behind it.
std::string_view take_word(std::string_view& text) {
    const size_t end = std::min(text.find(' '), text.size());
    const std::string_view word = text.substr(0, end);
    text.remove_prefix(std::min(end + 1, text.size()));
    return word;
}

bool read_number(std::string_view text, uint32_t& number, int base = 10) {
    const auto [end, error] = std::from_chars(text.data(), text.data() + text.size(), number, base);
    return error == std::errc() && end == text.data() + text.size();
}

std::string hex(uint32_t number) {
    char text[CRC_DIGITS + 1];
    std::snprintf(text, sizeof text, "%08lx", static_cast<unsigned long>(number));
    return text;
}

void add_base64(const std::string& data, std::string& text) {
    text.reserve(text.size() + (data.size() + 2) / 3 * 4);
    for (size_t i = 0; i < data.size(); i += 3) {
        const size_t count = std::min<size_t>(data.size() - i, 3);
        uint32_t bits = 0;
        for (size_t k = 0; k < 3; k++) bits = bits << 8 | (k < count ? static_cast<uint8_t>(data[i + k]) : 0);
        for (size_t k = 0; k < 4; k++) text += k <= count ? BASE64[bits >> (18 - 6 * k) & 63] : '=';
    }
}

// False when this is no complete base64.
bool from_base64(std::string_view text, std::string& data) {
    if (text.size() % 4 != 0) return false;
    const size_t padding = text.size() - std::min(text.find('='), text.size());
    if (padding > 2 || (padding == 2 && text.back() != '=')) return false;
    data.reserve(text.size() / 4 * 3);
    uint32_t bits = 0;
    for (size_t i = 0; i < text.size(); i++) {
        const std::string_view alphabet(BASE64, 64);
        const size_t value = i < text.size() - padding ? alphabet.find(text[i]) : 0;
        if (value == std::string_view::npos) return false;
        bits = bits << 6 | value;
        if (i % 4 == 3) {
            for (int shift = 16; shift >= 0; shift -= 8) data += static_cast<char>(bits >> shift);
        }
    }
    data.resize(data.size() - padding);
    return true;
}

}  // namespace

SerialFiles::SerialFiles(Store& store, SerialPort& port, DiskSession* session)
    : store_(store), port_(port), session_(session) {
    line_.reserve(LONGEST_LINE + 1);
}

void SerialFiles::receive(const void* data, uint32_t size, uint32_t now) {
    for (const char c : std::string_view(static_cast<const char*>(data), size)) {
        if (c == '\n') {
            if (line_.size() <= LONGEST_LINE) handle(line_, now);
            line_.clear();
        } else if (line_.size() <= LONGEST_LINE) {
            line_ += c;
        }
    }
}

void SerialFiles::handle(std::string_view line, uint32_t now) {
    if (line.empty() || line[0] != '@') return;
    line.remove_prefix(1);
    const std::string_view crc_text = take_word(line);
    uint32_t crc = 0, id = 0;
    if (crc_text.size() != CRC_DIGITS || !read_number(crc_text, crc, 16)) return;
    if (crc32(line.data(), line.size()) != crc || !read_number(take_word(line), id)) return;
    id_ = id;
    const std::string_view word = take_word(line);
    if (word == "list" || word == "read") {
        send(read(word == "list", line));
        return;
    }
    if (!changed_ || changed_id_ != id) {
        changed_answer_ = change(word, line, now);
        changed_id_ = id;
        changed_ = true;
    }
    send(changed_answer_);
}

void SerialFiles::send(const std::string& answer) {
    const std::string id = std::to_string(id_) + " ";
    const uint32_t crc = crc32(answer.data(), answer.size(), crc32(id.data(), id.size()));
    port_.send("\n@" + hex(crc) + " " + id);
    port_.send(answer);
    port_.send("\n");
}

std::string SerialFiles::read(bool list, std::string_view values) {
    uint32_t offset = 0;
    if (!read_number(take_word(values), offset)) return "error the request is wrong";
    std::string part;
    uint32_t mark = 0;
    if (list) {
        std::vector<FileInfo> files;
        const Status status = store_.list(files);
        if (status != Status::ok) return refusal(status);
        std::string text;
        for (const FileInfo& file : files) text += std::to_string(file.size) + " " + file.name + "\n";
        mark = crc32(text.data(), text.size());
        part = text.substr(std::min<size_t>(offset, text.size()), PART_BYTES);
    } else {
        std::unique_ptr<OpenFile> file;
        Status status = store_.open(std::string(values), file);
        if (status == Status::ok) status = file->seek(offset);
        if (status != Status::ok) return refusal(status);
        mark = store_.changes();
        part.resize(PART_BYTES);
        const int32_t size = file->read(part.data(), part.size());
        if (size < 0) return refusal(Status::failed);
        part.resize(size);
    }
    std::string answer = "data " + std::to_string(mark) + " ";
    add_base64(part, answer);
    return answer;
}

std::string SerialFiles::change(std::string_view word, std::string_view values, uint32_t now) {
    if (word == "data") return add(values);
    if (word == "end") return end();
    writer_.reset();
    if (word == "put") return begin(values, now);
    if (word != "delete") return "error the device does not know this request, its firmware may be too old";
    const std::string obstacle = make_way(now);
    if (!obstacle.empty()) return obstacle;
    const Status status = store_.remove(std::string(values));
    return status == Status::ok ? "done" : refusal(status);
}

std::string SerialFiles::begin(std::string_view values, uint32_t now) {
    if (!read_number(take_word(values), size_) || !read_number(take_word(values), crc_, 16)) {
        return "error the request is wrong";
    }
    const std::string obstacle = make_way(now);
    if (!obstacle.empty()) return obstacle;

    const std::string name(values);
    std::vector<FileInfo> files;
    Status status = store_.list(files);
    if (status != Status::ok) return refusal(status);
    const auto old = std::find_if(files.begin(), files.end(), [&](const auto& f) { return same_name(f.name, name); });
    if (old != files.end()) {
        if (old->size == size_) {
            send("busy");
            uint32_t crc = 0;
            status = sum(name, crc);
            if (status != Status::ok) return refusal(status);
            if (crc == crc_) return "done";
        }
        bool recording = false;
        status = store_.is_recording(name, recording);
        if (status != Status::ok) return refusal(status);
        if (recording) return "error the device has another recording with this name, recordings are never replaced";
    }
    int32_t free = 0;
    status = store_.free_blocks(free);
    if (status == Status::ok && static_cast<int32_t>(size_ / BLOCK_BYTES) > free) status = Status::no_space;
    if (status == Status::ok) status = store_.replace(name, writer_);
    received_ = received_crc_ = 0;
    return status == Status::ok ? "go" : refusal(status);
}

std::string SerialFiles::add(std::string_view values) {
    uint32_t offset = 0;
    std::string part;
    if (!read_number(take_word(values), offset) || !from_base64(values, part)) return "error the request is wrong";
    if (!writer_ || offset != received_ || part.size() > size_ - received_) return TRANSFER_ENDED;
    const Status status = writer_->write(part.data(), part.size());
    if (status != Status::ok) {
        writer_.reset();
        return status == Status::failed ? TRANSFER_ENDED : refusal(status);  // e.g. for a measurement
    }
    received_ += part.size();
    received_crc_ = crc32(part.data(), part.size(), received_crc_);
    return "go";
}

std::string SerialFiles::end() {
    if (!writer_) return TRANSFER_ENDED;
    const bool whole = received_ == size_ && received_crc_ == crc_;
    const Status status = whole ? writer_->commit() : Status::failed;
    writer_.reset();
    if (status == Status::ok) return "done";
    return status == Status::failed ? TRANSFER_ENDED : refusal(status);
}

std::string SerialFiles::make_way(uint32_t now) {
    if (session_ == nullptr) return "";
    if (session_->is_measuring()) return "error a measurement is running, finish it first";
    if (!session_->is_visible()) return "";
    send("busy");
    const Status status = session_->hide_for_serial(now);
    if (status == Status::ok) return "";
    if (status == Status::interrupted) {
        return "error the computer has not finished copying to the USB disk of the device, eject the disk first";
    }
    return "error the changes on the USB disk of the device could not be saved. The disk is gone now: try again, and"
           " copy those files once more";
}

std::string SerialFiles::refusal(Status status) {
    switch (status) {
        case Status::not_found: return "error there is no such file on the device";
        case Status::bad_name: return "error a file on the device cannot have this name";
        case Status::no_space: {
            int32_t blocks = 0;
            store_.free_blocks(blocks);
            return "error not enough space on the device, " +
                   std::to_string(std::max<int32_t>(blocks, 0) * BLOCK_BYTES) + " bytes are free";
        }
        default: return "error the flash of the device could not be read or written";
    }
}

Status SerialFiles::sum(const std::string& name, uint32_t& crc) {
    std::unique_ptr<OpenFile> file;
    const Status status = store_.open(name, file);
    if (status != Status::ok) return status;
    std::vector<uint8_t> part(BLOCK_BYTES);
    int32_t size;
    crc = 0;
    while ((size = file->read(part.data(), part.size())) > 0) crc = crc32(part.data(), size, crc);
    return size < 0 ? Status::failed : Status::ok;
}
