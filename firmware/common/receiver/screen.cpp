#include "screen.h"

#include <cstdio>

namespace {

constexpr size_t LONGEST_NAME = 18, NAME_END = 6;

// One character for each of the UTF-8 text, `?` for those the font does not have.
std::string printable(const std::string& text) {
    std::string result;
    for (const char c : text) {
        if ((c & 0xC0) == 0x80) continue;  // belongs to the character before
        result += c >= ' ' && c <= '~' ? c : '?';
    }
    return result;
}

}  // namespace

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
    const std::string whole = printable(name);
    if (whole.size() <= LONGEST_NAME) return whole;
    const std::string dots = "...";
    return whole.substr(0, LONGEST_NAME - NAME_END - dots.size()) + dots + whole.substr(whole.size() - NAME_END);
}
