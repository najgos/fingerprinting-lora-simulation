// Reading the text files of the devices, line by line and number by number.
#pragma once

#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

#include "file_system.h"

// A whole number without sign: digits only.
bool read_number(std::string_view text, uint32_t& number, int base = 10);

std::string hex(uint32_t number);  // 8 lowercase digits

// A number of quarters with the decimals it needs, at least one: -246 is `-61.5`.
std::string quarters(int32_t number);

// `-61.5` or `12`: at least one digit on both sides of the point, no plus sign, no exponent.
struct Decimal {
    bool negative = false;
    uint32_t whole = 0;         // UINT32_MAX for a larger one
    std::string_view fraction;  // its digits
};
bool read_decimal(std::string_view text, Decimal& decimal);

struct Point {
    int32_t x, y;  // mm
};
constexpr uint32_t LARGEST_METRES = 2000000;  // so that millimetres fit into 32 bits

// Metres with at most 3 decimals. More than LARGEST_METRES become one more.
bool read_metres(std::string_view text, int32_t& millimetres);
std::string metres(int32_t millimetres);  // with the decimals it needs, at least one: 2060 is `2.06`

// Lines that several files have.
bool read_site(std::string_view line, uint32_t& site);                  // `#site,32a93ba7`
bool read_point(std::string_view line, uint32_t number, Point& point);  // `3,20.0,10.0` with this number
bool is_edited(std::string_view first_line);  // it has a byte order mark or CR LF, which the program never writes

// Fills `parts` with what stands between the commas. False when their number is another one.
template <size_t COUNT>
bool split(std::string_view line, std::string_view (&parts)[COUNT]) {
    for (size_t i = 0; i < COUNT; i++) {
        const size_t comma = line.find(',');
        if ((comma == std::string_view::npos) != (i == COUNT - 1)) return false;
        parts[i] = line.substr(0, comma);
        if (i < COUNT - 1) line.remove_prefix(comma + 1);
    }
    return true;
}

// Reads a file of any size line by line, from the place where it stands. Needs about 2 kB of memory.
class LineReader {
public:
    static constexpr size_t LONGEST_LINE = 400;  // of a longer one the rest is left out

    explicit LineReader(OpenFile& file) : file_(file), buffer_(2048) {}

    bool next();  // goes to the next line; false at the end of the file and after an error, see `status`
    Status status() const { return status_; }

    std::string_view line() const { return line_; }  // without its LF, valid until `next`
    bool is_whole() const { return whole_; }         // it has its LF, and nothing was left out
    uint32_t start() const { return start_; }        // its first byte, counted from where the reading began

private:
    OpenFile& file_;
    std::vector<char> buffer_;
    size_t at_ = 0, size_ = 0;  // in the buffer: the next byte, the end
    std::string line_;
    bool whole_ = false;
    uint32_t start_ = 0, end_ = 0;
    Status status_ = Status::ok;
};
