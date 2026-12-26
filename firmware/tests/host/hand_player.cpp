#include "hand_player.h"

#include <algorithm>
#include <iostream>
#include <sstream>

#include "device_events.h"
#include "shot.h"
#include "site_commands.h"
#include "text.h"
#include "usb_disk.h"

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

// Its chip answers or not.
bool is_radio(const std::string& text) {
    return text == "radio on" || text == "radio off";
}

}  // namespace

bool HandPlayer::read_option(const std::string& name, const std::string& value) {
    if (name == "--shots") {
        shots_ = value;
        return !value.empty();
    }
    return calculation_.read_option(name, value) || (name == "--seed" && read_number(value, seed_));
}

bool HandPlayer::is_command(const std::string& text) const {
    return is_question(text) || is_radio(text) || read_command(text) || read_usb(text) || read_disk_change(text);
}

int HandPlayer::play(Store& store, uint32_t flash_size) {
    disk_bytes_ = flash_size + DISK_EXTRA_BYTES;
    std::vector<float> memory(std::max(LARGEST_MAP_MEMORY, disk_bytes_) / sizeof(float));
    disk_ = reinterpret_cast<uint8_t*>(memory.data());
    const ReceiverMemory shared = {memory.data(), LARGEST_MAP_MEMORY, disk_bytes_};
    receiver_.emplace(store, *this, calculation_, usb_, *this, shared, seed_);
    silent_ = true;  // no time goes by, so the person sees only the screen after `READING`
    receiver_->begin(3900);
    silent_ = false;
    print_screen();
    play_events();
    receiver_.reset();
    return problem().empty() ? 0 : refuse(problem());
}

void HandPlayer::before(FlashOperation operation) {
    const int64_t start = now_;
    ReceiverPlayer::before(operation);
    calculation_.stood_still_since(start);
}

int64_t HandPlayer::wake_at() const {
    return std::min(receiver_->wake_at(), calculation_.wake_at());
}

void HandPlayer::run(int64_t now) {
    if (calculation_.wake_at() <= now) receiver_->calculated(calculation_.take(), now);
    else receiver_->run(now);
}

void HandPlayer::received(int64_t end, const std::vector<uint8_t>& bytes, bool intact, Signal signal) {
    receiver_->received(end, bytes.data(), bytes.size(), intact, signal);
}

void HandPlayer::press(int64_t now, const std::string& text) {
    if (const auto kind = read_usb(text)) return receiver_->happened(*kind, now);
    if (read_disk_change(text)) return change_disk(now, text);
    if (is_radio(text)) return receiver_->radio_changed(text == "radio on", now);
    const Command command = *read_command(text);
    if (command.is_battery) receiver_->measured_battery(command.millivolts, true, now);
    else receiver_->changed(command.button, command.is_low, now);
}

void HandPlayer::change_disk(int64_t now, const std::string& command) {
    if (!usb_.is_visible()) return stop("no disk is visible for " + command);
    if (!carry_out(*read_disk_change(command), disk_, disk_bytes_)) return stop("impossible on the disk: " + command);
    receiver_->happened(UsbEvent::written, now);
}

std::string HandPlayer::shot_name(const std::string& event) {
    const std::string shot = "shot ";
    const bool is_shot = event.rfind(shot, 0) == 0 && event.find('/') == std::string::npos;
    return is_shot ? event.substr(shot.size()) : "";
}

void HandPlayer::answer(int64_t time, const std::string& question) {
    if (question == "look") {
        std::cout << time << " look " << shown_ << std::endl;
    } else if (shots_.empty() || !take_shot(screen_, shots_ + "/" + shot_name(question))) {
        stop("the picture cannot be written: " + question);
    }
}

void HandPlayer::show(const Screen& screen, uint32_t number) {
    receiver_->appeared(number, own_time());
    if (is_off()) return;
    std::string text = text_form(screen);
    const bool is_new = text != shown_;
    shown_ = std::move(text);
    screen_ = screen;
    if (is_new && !silent_) print_screen();
}

void HandPlayer::print_screen() const {
    std::cout << now_ << " screen " << shown_ << "\n";
}
