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
