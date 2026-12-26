// The text of a trial program at the serial port of the USB cable: what it says, and the words that a person types. It
// keeps its latest lines, for a terminal that is opened later and for the word `log`.
#pragma once

#include <cstdint>
#include <deque>
#include <functional>
#include <mutex>
#include <string>

#include "serial_files.h"

// All words of a trial, for a person: its own ones, or none, and `log`.
std::string trial_words(const std::string& own);

class TrialText {
public:
    using Obey = std::function<void(const std::string& word)>;

    explicit TrialText(SerialPort& port) : port_(port) {}

    // Keeps this line with its time, in microseconds since power-up. From any task: it does not wait for the port.
    void say(int64_t time, const std::string& line);

    // The others wait for the port, so they come from one task, and not from one that has to be on time.
    void send_new() { send(true); }   // the lines that nobody has sent yet
    void send_all() { send(false); }  // all that are kept
    // What has arrived. A word ends with Enter: CR, LF or both. `log` is obeyed here, the others by `obey`. Requests of
    // the serial fallback, which begin with @, are no words.
    void receive(const char* data, uint32_t size, const Obey& obey);

private:
    static constexpr size_t MOST_LINES = 100;

    void send(bool only_new);

    SerialPort& port_;
    std::mutex lock_;  // for the lines
    std::deque<std::string> lines_;
    size_t unsent_ = 0;  // the latest ones

    std::string word_;  // so far
    bool is_no_word_ = false;
};
