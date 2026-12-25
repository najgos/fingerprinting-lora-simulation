#include "screen.h"

#include <algorithm>
#include <cstdio>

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

// With one decimal, half of the last place away from 0.
std::string tenths(int32_t millimetres) {
    return metres((millimetres + (millimetres < 0 ? -50 : 50)) / 100 * 100);
}

}  // namespace

void Screen::add_place(const Point& place) {
    add("x " + tenths(place.x));
    add_beside("y " + tenths(place.y));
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

std::string voltage(uint32_t millivolts) {
    char text[16];
    std::snprintf(text, sizeof text, "%lu.%02luV", static_cast<unsigned long>(millivolts / 1000),
                  static_cast<unsigned long>(millivolts % 1000 / 10));
    return text;
}

std::string shown_name(const std::string& name) {
    return shortened(printable(name), LONGEST_NAME, NAME_END);
}

std::vector<std::string> shown_names(const std::vector<std::string>& names) {
    std::vector<std::string> shown;
    for (const std::string& name : names) shown.push_back(shown_name(name));
    const auto is_double = [&](size_t i) { return std::count(shown.begin(), shown.end(), shown[i]) > 1; };
    // Behind the dots comes the part from where they begin to differ, as far as there is room for it.
    std::vector<std::string> cut = shown;
    for (size_t i = 0; i < names.size(); i++) {
        if (!is_double(i)) continue;
        const std::string text = printable(names[i]);
        size_t same = text.size();
        for (size_t j = 0; j < names.size(); j++) {
            if (j != i && shown[j] == shown[i]) same = std::min(same, common_start(text, printable(names[j])));
        }
        cut[i] = shortened(text, LONGEST_NAME, std::clamp(text.size() - same, NAME_END, LONGEST_END));
    }
    shown = std::move(cut);
    std::vector<std::string> numbered = shown;
    for (size_t i = 0; i < names.size(); i++) {
        if (!is_double(i)) continue;
        const std::string number = " " + std::to_string(std::count(shown.begin(), shown.begin() + i, shown[i]) + 1);
        numbered[i] = shortened(printable(names[i]), LONGEST_NAME - number.size(), NAME_END) + number;
    }
    return numbered;
}
