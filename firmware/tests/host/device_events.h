// Words that several players of whole devices understand: events of the radio and of the USB, and the disk as the
// computer at the other end of the cable changes it.
#pragma once

#include <istream>
#include <optional>
#include <string>
#include <vector>

#include "frame.h"
#include "usb_events.h"

bool read_milliseconds(const std::string& text, int64_t& microseconds);

bool is_frame(const std::string& word);  // `frame` or `damaged`; `HEX RSSI SNR` comes behind it
bool read_frame_event(std::istream& rest, std::vector<uint8_t>& bytes, Signal& signal);

std::optional<UsbEvent::Kind> read_usb(const std::string& text);  // `connect` and so on

// `copy NAME FILE` or `delete NAME`: the name of the file on the disk may have spaces.
struct DiskChange {
    std::string name;
    std::string file;  // of this computer, to be copied; empty for `delete`
};

std::optional<DiskChange> read_disk_change(const std::string& text);
bool carry_out(const DiskChange& change, uint8_t* image, uint32_t size);
