// Plays the events of a computer and of the buttons to a DiskSession, and prints what the device does.
#pragma once

#include <istream>
#include <string>
#include <vector>

#include "store.h"

struct SessionEvent {
    uint32_t time;  // ms
    std::string word;
    std::string file;  // `write`: the new content of the disk
                       // `late-write`: the same, but the session hears of it only after its next run()
                       // `serial`: the bytes that arrive at the serial port; `answer-WORD` is printed for each answer
};

bool parse_number(const std::string& text, uint32_t& number);  // up to 9 digits

// Reads lines `MS EVENT`. False, with the reason, when one is wrong or an image does not have `disk_size` bytes.
bool read_events(std::istream& from, uint32_t disk_size, std::vector<SessionEvent>& events, std::string& error);

void play_session(Store& store, uint32_t disk_size, const std::vector<SessionEvent>& events);
