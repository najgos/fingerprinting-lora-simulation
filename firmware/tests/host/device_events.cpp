#include "device_events.h"

#include <fstream>
#include <iterator>

#include "fat_volume.h"
#include "site_commands.h"
#include "text.h"

bool read_milliseconds(const std::string& text, int64_t& microseconds) {
    uint32_t number;
    if (!read_number(text, number)) return false;
    microseconds = int64_t{number} * 1000;
    return true;
}

bool is_frame(const std::string& word) {
    return word == "frame" || word == "damaged";
}

bool read_frame_event(std::istream& rest, std::vector<uint8_t>& bytes, Signal& signal) {
    std::string hex, more;
    int rssi, snr;
    if (!(rest >> hex >> rssi >> snr) || rssi < 0 || rssi > 255 || snr < -128 || snr > 127) return false;
    signal = {static_cast<uint8_t>(rssi), static_cast<int8_t>(snr)};
    return read_bytes(hex, bytes) && !(rest >> more);
}

std::optional<UsbEvent::Kind> read_usb(const std::string& text) {
    if (text == "connect") return UsbEvent::connected;
    if (text == "eject") return UsbEvent::ejected;
    if (text == "suspend") return UsbEvent::suspended;
    if (text == "resume") return UsbEvent::resumed;
    return {};
}

std::optional<DiskChange> read_disk_change(const std::string& text) {
    const std::string copy = "copy ", remove = "delete ";
    if (text.rfind(remove, 0) == 0) return DiskChange{text.substr(remove.size()), ""};
    const size_t space = text.rfind(' ');
    if (text.rfind(copy, 0) != 0 || space <= copy.size()) return {};
    return DiskChange{text.substr(copy.size(), space - copy.size()), text.substr(space + 1)};
}

bool carry_out(const DiskChange& change, uint8_t* image, uint32_t size) {
    FatVolume disk(image, size);  // the drive 0 of FatFs
    const std::string path = "0:/" + change.name;
    if (change.file.empty()) return f_unlink(path.c_str()) == FR_OK;
    std::ifstream from(change.file, std::ios::binary);
    if (!from) return false;
    const std::vector<char> content(std::istreambuf_iterator<char>(from), {});
    FIL file;
    if (f_open(&file, path.c_str(), FA_WRITE | FA_CREATE_ALWAYS) != FR_OK) return false;
    UINT written = 0;
    const bool is_written = f_write(&file, content.data(), content.size(), &written) == FR_OK;
    return f_close(&file) == FR_OK && is_written && written == content.size();
}
