#include "trial_text.h"

#include <algorithm>
#include <cstdio>

namespace {

constexpr size_t LONGEST_WORD = 20;

}  // namespace

std::string trial_words(const std::string& own) {
    return "Words, each with Enter: " + (own.empty() ? own : own + ", ") + "log (all lines once more)";
}

void TrialText::say(int64_t time, const std::string& line) {
    char seconds[24];
    std::snprintf(seconds, sizeof seconds, "%8.3f  ", time / 1000 / 1000.0);
    const std::lock_guard<std::mutex> guard(lock_);
    lines_.push_back(seconds + line + "\r\n");
    if (lines_.size() > MOST_LINES) lines_.pop_front();
    unsent_ = std::min(unsent_ + 1, lines_.size());
}

void TrialText::send(bool only_new) {
    std::string text;
    {
        const std::lock_guard<std::mutex> guard(lock_);
        for (size_t i = only_new ? lines_.size() - unsent_ : 0; i < lines_.size(); i++) text += lines_[i];
        unsent_ = 0;
    }
    if (!text.empty()) port_.send(text);  // in one piece: a computer that does not read makes each call wait
}

void TrialText::receive(const char* data, uint32_t size, const Obey& obey) {
    for (const char c : std::string_view(data, size)) {
        if (c == '\r' || c == '\n') {
            if (!is_no_word_ && !word_.empty()) {
                port_.send("\r\n");
                if (word_ == "log") send_all();
                else obey(word_);
            }
            word_.clear();
            is_no_word_ = false;
        } else if (c == '@' || word_.size() > LONGEST_WORD) {
            is_no_word_ = true;
        } else if (!is_no_word_ && c >= ' ' && c <= '~') {
            word_ += c;
            port_.send(std::string(1, c));  // a terminal does not show by itself what is typed
        }
    }
}
