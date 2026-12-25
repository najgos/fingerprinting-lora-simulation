#include "hand_player.h"

#include <iostream>
#include <sstream>

#include "site_commands.h"
#include "text.h"

namespace {

// What happens at the receiver itself: `low up`, `high middle`, `battery 3900`.
struct Command {
    bool is_battery = false, is_low = false;
    Button button = Button::up;
    uint32_t millivolts = 0;
};

std::optional<Command> read_command(const std::string& text) {
    std::istringstream words(text);
    std::string word, value, more;
    if (!(words >> word >> value) || words >> more) return {};
    Command command;
    command.is_battery = word == "battery";
    if (command.is_battery) {
        const bool is_good = read_number(value, command.millivolts) && command.millivolts <= 9999;
        return is_good ? std::optional(command) : std::nullopt;
    }
    command.is_low = word == "low";
    if (!command.is_low && word != "high") return {};
    const char* const names[BUTTONS] = {"up", "middle", "down"};
    for (uint8_t i = 0; i < BUTTONS; i++) {
        command.button = static_cast<Button>(i);
        if (value == names[i]) return command;
    }
    return {};
}

}  // namespace

bool HandPlayer::read_option(const std::string& name, const std::string& value) {
    return name == "--seed" && read_number(value, seed_);
}

bool HandPlayer::is_command(const std::string& text) const {
    return is_question(text) || read_command(text);
}

int HandPlayer::play(Store& store) {
    std::vector<float> memory(LARGEST_MAP_MEMORY / sizeof(float));
    receiver_.emplace(store, *this, *this, memory.data(), LARGEST_MAP_MEMORY, seed_);
    receiver_->run(own_time());  // the first screen comes before any event
    play_events();
    receiver_.reset();
    return problem().empty() ? 0 : refuse(problem());
}

void HandPlayer::received(int64_t end, const std::vector<uint8_t>& bytes, bool intact, Signal signal) {
    receiver_->received(end, bytes.data(), bytes.size(), intact, signal);
}

void HandPlayer::press(int64_t now, const std::string& text) {
    const Command command = *read_command(text);
    if (command.is_battery) receiver_->measured_battery(command.millivolts, now);
    else receiver_->changed(command.button, command.is_low, now);
}

void HandPlayer::answer(int64_t time) {
    std::cout << time << " look " << shown_ << std::endl;
}

int64_t HandPlayer::show(const Screen& screen) {
    if (is_off()) return own_time();
    std::string text = text_form(screen);
    if (text != shown_) std::cout << now_ << " screen " << text << "\n";
    shown_ = std::move(text);
    return own_time();
}
