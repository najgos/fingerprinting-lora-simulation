// The serial fallback: the files through the USB serial port, for when the USB disk does not work. The other side is
// firmware/bringup/serial_files.py, which asks; the device only answers.
//
// Requests and answers are lines of text between other text, like boot messages:
//
//     @CRC ID WORD VALUES
//
// CRC is the CRC-32 of everything behind it and the space, in 8 hex digits; a line with a wrong one is ignored. A line
// feed stands before the @ too, so that a rest of other text does not spoil the line. ID is a number the computer
// chooses, a new one for each request, and the answer repeats it. When no answer comes, the computer sends the same
// line again. File contents travel in parts of at most 3072 bytes as base64, names as UTF-8 at the end of the line.
//
//     list OFFSET            data MARK BASE64    lines `SIZE NAME` of all files, read like the content of a file
//     read OFFSET NAME       data MARK BASE64    an empty part is the end
//     put SIZE CRC NAME      go | done           begins a new file; `done`: it is already there with this content
//     data OFFSET BASE64     go                  its next part
//     end                    done                it is whole and has taken the place of the old one
//     delete NAME            done
//
// Further answers: `error TEXT` (refused, TEXT is for the user), `restart TEXT` (begin the file anew), and `busy`
// before another answer that takes longer. Parts with different MARKs do not belong together: the files have changed
// meanwhile.
//
// A repeated request does no harm: reading changes nothing, and for the last request that changes something the device
// keeps the answer and gives it again.
#pragma once

#include <string_view>

#include "disk_session.h"

class SerialPort {
public:
    virtual ~SerialPort() = default;
    virtual void send(const std::string& bytes) = 0;  // an answer comes in several calls
};

// Needs about 12 kB while a request is carried out, 4 kB of it all the time, besides the list of the files. The port
// must be able to hold a whole request, 4200 bytes, while the flash is busy; what it loses is only sent again.
class SerialFiles {
public:
    // `session`: that of the USB disk, or nullptr when there is none. Before a file is changed, a visible disk goes,
    // see DiskSession::hide_for_serial. During a measurement no file is changed, but all can be read.
    SerialFiles(Store& store, SerialPort& port, DiskSession* session);

    // Bytes from the computer, any number of them, and the time for `session`. Must be called from the task of the
    // session.
    void receive(const void* data, uint32_t size, uint32_t now);

private:
    void handle(std::string_view line, uint32_t now);
    void send(const std::string& answer);

    // Each gives the answer.
    std::string read(bool list, std::string_view values);
    std::string change(std::string_view word, std::string_view values, uint32_t now);
    std::string begin(std::string_view values, uint32_t now);
    std::string add(std::string_view values);
    std::string end();
    std::string come();  // the file is there
    std::string make_way(uint32_t now);  // empty when files may be changed
    std::string refusal(Status status);

    Status sum(const std::string& name, uint32_t& crc);

    Store& store_;
    SerialPort& port_;
    DiskSession* session_;
    std::string line_;
    uint32_t id_ = 0;  // of the request that is being answered

    bool changed_ = false;  // whether there was a request that changes something: the last one
    uint32_t changed_id_ = 0;
    std::string changed_answer_;

    // The file that is arriving.
    std::unique_ptr<Writer> writer_;
    uint32_t size_ = 0, crc_ = 0;          // as announced
    uint32_t received_ = 0, received_crc_ = 0;
};
