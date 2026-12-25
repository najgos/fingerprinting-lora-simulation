#include "hand_player.h"

#include <algorithm>
#include <fstream>
#include <iostream>
#include <iterator>
#include <sstream>

#include "fat_volume.h"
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

std::optional<UsbEvent::Kind> read_usb(const std::string& text) {
    if (text == "connect") return UsbEvent::connected;
    if (text == "eject") return UsbEvent::ejected;
    if (text == "suspend") return UsbEvent::suspended;
    if (text == "resume") return UsbEvent::resumed;
    return {};
}

// `copy NAME FILE` or `delete NAME`: the name of the file on the disk may have spaces.
struct DiskChange {
    std::string name;
    std::string file;  // of this computer, to be copied; empty for `delete`
};

std::optional<DiskChange> read_disk_change(const std::string& text) {
    const std::string copy = "copy ", remove = "delete ";
    if (text.rfind(remove, 0) == 0) return DiskChange{text.substr(remove.size()), ""};
    const size_t space = text.rfind(' ');
    if (text.rfind(copy, 0) != 0 || space <= copy.size()) return {};
    return DiskChange{text.substr(copy.size(), space - copy.size()), text.substr(space + 1)};
}

bool carry_out(const DiskChange& change, uint8_t* image, uint32_t size) {
    FatVolume disk(image, size);  // the drive 0 of FatFs
    const std::string path = "0:/" + change.name;
    if (change.file.empty()) return f_unlink(path.c_str()) == FR_OK;
    std::ifstream from(change.file, std::ios::binary);
    if (!from) return false;
    const std::vector<char> content(std::istreambuf_iterator<char>(from), {});
    FIL file;
    if (f_open(&file, path.c_str(), FA_WRITE | FA_CREATE_ALWAYS) != FR_OK) return false;
    UINT written = 0;
    const bool is_written = f_write(&file, content.data(), content.size(), &written) == FR_OK;
    return f_close(&file) == FR_OK && is_written && written == content.size();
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
    return is_question(text) || read_command(text) || read_usb(text) || read_disk_change(text);
}

int HandPlayer::play(Store& store, uint32_t flash_size) {
    disk_bytes_ = flash_size + DISK_EXTRA_BYTES;
    std::vector<float> memory(std::max(LARGEST_MAP_MEMORY, disk_bytes_) / sizeof(float));
    disk_ = reinterpret_cast<uint8_t*>(memory.data());
    const ReceiverMemory shared = {memory.data(), LARGEST_MAP_MEMORY, disk_bytes_};
    receiver_.emplace(store, *this, calculation_, usb_, shared, seed_);
    receiver_->run(own_time());  // the first screen comes before any event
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
    const std::optional<int64_t> ready = calculation_.ready_at();
    return ready ? std::min(receiver_->wake_at(), clock_.shown_at(*ready)) : receiver_->wake_at();
}

void HandPlayer::run(int64_t now) {
    const std::optional<int64_t> ready = calculation_.ready_at();
    if (ready && now >= clock_.shown_at(*ready)) receiver_->calculated(calculation_.take(), now);
    else receiver_->run(now);
}

void HandPlayer::received(int64_t end, const std::vector<uint8_t>& bytes, bool intact, Signal signal) {
    receiver_->received(end, bytes.data(), bytes.size(), intact, signal);
}

void HandPlayer::press(int64_t now, const std::string& text) {
    if (const auto kind = read_usb(text)) return receiver_->happened(*kind, now);
    if (read_disk_change(text)) return change_disk(now, text);
    const Command command = *read_command(text);
    if (command.is_battery) receiver_->measured_battery(command.millivolts, now);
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

int64_t HandPlayer::show(const Screen& screen) {
    if (is_off()) return own_time();
    std::string text = text_form(screen);
    if (text != shown_) std::cout << now_ << " screen " << text << "\n";
    shown_ = std::move(text);
    screen_ = screen;
    return own_time();
}
