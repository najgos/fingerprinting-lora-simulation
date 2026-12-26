#include "screen.h"

#include <algorithm>
#include <cstdio>
#include <set>

namespace {

const std::string DOTS = "...";
constexpr size_t LONGEST_NAME = 18, NAME_END = 6;
const size_t LONGEST_END = LONGEST_NAME - DOTS.size() - 1;  // one character of the beginning stays

// One character for each of the UTF-8 text, `?` for those the font does not have.
std::string printable(const std::string& text) {
    std::string result;
    for (const char c : text) {
        if ((c & 0xC0) == 0x80) continue;  // belongs to the character before
        result += c >= ' ' && c <= '~' ? c : '?';
    }
    return result;
}

size_t common_start(const std::string& a, const std::string& b) {
    return std::mismatch(a.begin(), a.end(), b.begin(), b.end()).first - a.begin();
}

// `end`: so many characters behind the dots.
std::string shortened(const std::string& text, size_t longest, size_t end) {
    if (text.size() <= longest) return text;
    return text.substr(0, longest - end - DOTS.size()) + DOTS + text.substr(text.size() - end);
}

// The beginning, and behind dots the part from where the names that look like this one begin to differ from it, as far
// as there is room for it. `first`: where the first of them does, `last`: where the last one does.
std::string cut_once(const std::string& text, size_t first, size_t) {
    return shortened(text, LONGEST_NAME, std::clamp(text.size() - first, NAME_END, LONGEST_END));
}

// One character of the beginning, some from `first` on, and the end, if there is room from `last` on.
std::string cut_twice(const std::string& text, size_t first, size_t last) {
    const size_t room = LONGEST_NAME - 1 - 2 * DOTS.size(), rest = text.size() - last;
    const size_t end = rest < room ? std::max(rest, NAME_END) : NAME_END, middle = room - end;
    if (text.size() <= LONGEST_NAME || first + middle >= text.size() - end) return cut_once(text, first, last);
    return text.substr(0, 1) + DOTS + text.substr(first, middle) + DOTS + text.substr(text.size() - end);
}

// With one decimal, half of the last place away from 0.
std::string tenths(int32_t millimetres) {
    return metres((millimetres + (millimetres < 0 ? -50 : 50)) / 100 * 100);
}

}  // namespace

void Screen::add_place(const Point& place, Tone tone, Column column) {
    texts.push_back({"x " + tenths(place.x), tone, Form::normal, false, column});
    texts.push_back({"y " + tenths(place.y), tone, Form::normal, column == Column::whole, column});
}

void Screen::add_long(const std::string& text, Tone tone) {
    std::string rest = printable(text);
    while (rest.size() > CHARACTERS) {
        const size_t space = rest.rfind(' ', CHARACTERS);
        const bool has_space = space != std::string::npos && space > 0;
        add(rest.substr(0, has_space ? space : CHARACTERS), tone);
        rest.erase(0, has_space ? space + 1 : CHARACTERS);
    }
    if (!rest.empty()) add(rest, tone);
}

std::string text_form(const Screen& screen) {
    std::string all = screen.title + "|" + voltage(screen.battery);
    for (const Text& text : screen.texts) {
        all += text.form == Form::chosen ? "|[" + text.text + "]" : "|" + text.text;
    }
    for (const std::string& button : screen.buttons) all += "|" + button;
    return all;
}

std::string volts(uint32_t millivolts) {
    char text[16];
    std::snprintf(text, sizeof text, "%lu.%02lu", static_cast<unsigned long>(millivolts / 1000),
                  static_cast<unsigned long>(millivolts % 1000 / 10));
    return text;
}

std::string voltage(uint32_t millivolts) {
    return volts(millivolts) + "V";
}

std::string shown_name(const std::string& name) {
    return shortened(printable(name), LONGEST_NAME, NAME_END);
}

std::vector<std::string> shown_names(const std::vector<std::string>& names, const std::vector<std::string>& others) {
    std::vector<std::string> lines, texts;
    for (const std::string& name : names) {
        texts.push_back(printable(name));
        lines.push_back(shown_name(name));
    }
    // Which lines still have to change. A name that stands there whole does not, unless it looks like one of `others`.
    const auto doubles = [&] {
        std::vector<bool> result;
        for (size_t i = 0; i < names.size(); i++) {
            const bool is_other = std::count(others.begin(), others.end(), lines[i]) > 0;
            const bool is_like_another = std::count(lines.begin(), lines.end(), lines[i]) > 1;
            result.push_back(is_other || (is_like_another && lines[i] != names[i]));
        }
        return result;
    };
    const std::vector<std::string> before = lines;
    for (const auto cut : {cut_once, cut_twice}) {
        const std::vector<bool> is_double = doubles();
        for (size_t i = 0; i < names.size(); i++) {
            if (!is_double[i]) continue;
            size_t first = texts[i].size(), last = 0;
            for (size_t j = 0; j < names.size(); j++) {
                if (j == i || before[j] != before[i]) continue;
                const size_t same = common_start(texts[i], texts[j]);
                first = std::min(first, same);
                last = std::max(last, same);
            }
            lines[i] = cut(texts[i], first, last);
        }
    }
    // What is still double gets the first number with which it looks like no line at all.
    std::set<std::string> taken(lines.begin(), lines.end());
    taken.insert(others.begin(), others.end());
    std::vector<bool> is_double = doubles();
    for (size_t i = 0; i < names.size(); i++) {
        for (uint32_t number = 1; is_double[i]; number++) {
            const std::string end = " " + std::to_string(number);
            lines[i] = shortened(texts[i], LONGEST_NAME - end.size(), NAME_END) + end;
            is_double[i] = !taken.insert(lines[i]).second;
        }
    }
    return lines;
}
