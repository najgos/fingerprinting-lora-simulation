#include "text.h"

#include <algorithm>
#include <charconv>
#include <cstdio>

bool read_number(std::string_view text, uint32_t& number, int base) {
    const auto [end, error] = std::from_chars(text.data(), text.data() + text.size(), number, base);
    return error == std::errc() && end == text.data() + text.size();
}

std::string hex(uint32_t number) {
    char text[9];
    std::snprintf(text, sizeof text, "%08lx", static_cast<unsigned long>(number));
    return text;
}

std::string quarters(int32_t number) {
    static const char* const FRACTIONS[] = {".0", ".25", ".5", ".75"};
    const uint32_t size = number < 0 ? -number : number;
    return (number < 0 ? "-" : "") + std::to_string(size / 4) + FRACTIONS[size % 4];
}

bool read_decimal(std::string_view text, Decimal& decimal) {
    decimal.negative = !text.empty() && text[0] == '-';
    if (decimal.negative) text.remove_prefix(1);
    const size_t point = text.find('.');
    const std::string_view whole = text.substr(0, point);
    decimal.fraction = {};
    if (point != std::string_view::npos) {
        decimal.fraction = text.substr(point + 1);
        if (decimal.fraction.empty()) return false;
    }
    const char* const digits = "0123456789";
    if (whole.empty() || whole.find_first_not_of(digits) != std::string_view::npos ||
        decimal.fraction.find_first_not_of(digits) != std::string_view::npos) {
        return false;
    }
    if (!read_number(whole, decimal.whole)) decimal.whole = UINT32_MAX;
    return true;
}

bool read_metres(std::string_view text, int32_t& millimetres) {
    Decimal decimal;
    if (!read_decimal(text, decimal) || decimal.fraction.size() > 3) return false;
    millimetres = std::min(decimal.whole, LARGEST_METRES + 1);
    for (size_t i = 0; i < 3; i++) {
        millimetres = millimetres * 10 + (i < decimal.fraction.size() ? decimal.fraction[i] - '0' : 0);
    }
    if (decimal.negative) millimetres = -millimetres;
    return true;
}

std::string metres(int32_t millimetres) {
    const uint32_t size = millimetres < 0 ? -millimetres : millimetres;
    std::string fraction = std::to_string(1000 + size % 1000).substr(1);
    while (fraction.size() > 1 && fraction.back() == '0') fraction.pop_back();
    return (millimetres < 0 ? "-" : "") + std::to_string(size / 1000) + "." + fraction;
}

bool read_site(std::string_view line, uint32_t& site) {
    std::string_view parts[2];
    // `hex` finds capitals and a wrong number of digits.
    return split(line, parts) && parts[0] == "#site" && read_number(parts[1], site, 16) && hex(site) == parts[1];
}

bool read_point(std::string_view line, uint32_t number, Point& point) {
    std::string_view parts[3];
    uint32_t found;
    return split(line, parts) && read_number(parts[0], found) && found == number && read_metres(parts[1], point.x) &&
           read_metres(parts[2], point.y);
}

bool is_edited(std::string_view first_line) {
    return first_line.substr(0, 3) == "\xEF\xBB\xBF" || (!first_line.empty() && first_line.back() == '\r');
}

bool LineReader::next() {
    line_.clear();
    start_ = end_;
    bool ended = false;
    while (!ended) {
        if (at_ == size_) {
            const int32_t size = file_.read(buffer_.data(), buffer_.size());
            if (size < 0) {
                status_ = Status::failed;
                return false;
            }
            at_ = 0;
            size_ = size;
            if (size == 0) break;
        }
        const std::string_view rest(buffer_.data() + at_, size_ - at_);
        const size_t length = std::min(rest.find('\n'), rest.size());
        ended = length < rest.size();
        line_.append(rest.substr(0, std::min(length, LONGEST_LINE + 1 - line_.size())));
        at_ += length + ended;
        end_ += length + ended;
    }
    whole_ = ended && line_.size() <= LONGEST_LINE;
    if (line_.size() > LONGEST_LINE) line_.pop_back();
    return end_ > start_;
}
