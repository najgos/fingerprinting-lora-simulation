#include "chips_player.h"

#include <SPI.h>

#include <algorithm>
#include <iostream>

#include "device_events.h"
#include "fake_calculation.h"
#include "fake_usb.h"
#include "littlefs_files.h"
#include "played_arduino.h"
#include "played_board.h"
#include "printing_serial.h"
#include "receiver/receiver_device.h"
#include "shot.h"
#include "site_commands.h"
#include "text.h"
#include "usb_disk.h"

namespace {

// Does what the tasks of the board do, one after the other, and prints the screens when they are whole.
class ChipsPlayer : public Flash {
public:
    ChipsPlayer(SimulatedFlash& flash, PlayedBoard& board)
        : board_(board), painter_(board, bus_, [this](const Screen& screen) { show(screen); }), flash_(flash, painter_, board),
          calculation_(board.world_time(), board.clock()) {}

    // Takes out those that are not for the board. False when one of them is wrong.
    bool read_options(std::vector<std::string>& options);

    int play();  // the exit code

private:
    uint32_t size() const override { return flash_.size(); }
    bool read(uint32_t address, void* data, uint32_t size) override { return flash_.read(address, data, size); }
    bool program(uint32_t address, const void* data, uint32_t size) override {
        return with_radio([&] { return flash_.program(address, data, size); });
    }
    bool erase(uint32_t address) override {
        return with_radio([&] { return flash_.erase(address); });
    }
    template <typename Operation>
    bool with_radio(const Operation& operation);

    void tell_device();
    void show(const Screen& screen);
    void answer(const DeviceEvent& question);

    PlayedBoard& board_;
    SPIClass bus_;
    ScreenPainter painter_;
    ReceiverFlash flash_;
    FakeCalculation calculation_;
    FakeUsb usb_;
    PrintingSerial port_{board_};
    uint32_t seed_ = 0;
    std::string shots_;  // the folder for pictures
    std::vector<float> memory_;
    uint32_t disk_bytes_ = 0;
    std::optional<ReceiverDevice> device_;
    Screen screen_;  // what the person sees, and its text form
    std::string shown_ = text_form(screen_);
};

bool ChipsPlayer::read_options(std::vector<std::string>& options) {
    std::vector<std::string> others;
    for (size_t i = 0; i < options.size(); i += 2) {
        const std::string &name = options[i], value = i + 1 < options.size() ? options[i + 1] : "";
        if (name == "--shots" && !value.empty()) {
            shots_ = value;
        } else if (name == "--calculate") {
            if (!calculation_.read_option(name, value)) return false;
        } else {
            if (name == "--seed" && !read_number(value, seed_)) return false;
            others.insert(others.end(), {name, value});
        }
    }
    options = std::move(others);
    board_.meanwhile([this] { return painter_.run(); });
    board_.expect_person([this](const DeviceEvent& question) { answer(question); });
    return true;
}

// The chip stands still during the operation. Before the next one the more important task of the radio has its turn.
template <typename Operation>
bool ChipsPlayer::with_radio(const Operation& operation) {
    const int64_t start = board_.world_time();
    const bool good = operation();
    calculation_.stood_still_since(start);
    if (device_ && !board_.is_off()) device_->run_radio();
    return good;
}

int ChipsPlayer::play() {
    LittlefsFiles files(*this);
    const bool is_mounted = flash_.size() % BLOCK_BYTES == 0 && files.mount() == Status::ok;
    if (board_.is_off()) return board_.problem().empty() ? 0 : refuse(board_.problem());
    if (!is_mounted) return refuse("this flash is not formatted");
    Store store(files);
    disk_bytes_ = flash_.size() + DISK_EXTRA_BYTES;
    memory_.resize(std::max(LARGEST_MAP_MEMORY, disk_bytes_) / sizeof(float));
    device_.emplace(board_, painter_, flash_, store, calculation_, usb_, port_,
                    ReceiverMemory{memory_.data(), LARGEST_MAP_MEMORY, disk_bytes_}, seed_);
    while (!board_.is_off()) {
        tell_device();
        device_->run();
        board_.set_air(device_->radio());  // the stations around are those of the plan or map in use
        if (painter_.is_busy()) {
            painter_.run();
        } else if (!board_.has_events()) {
            board_.sleep_until(std::min({device_->wake_at(), device_->radio_wake_at(), calculation_.wake_at()}));
        }
    }
    device_.reset();
    return board_.problem().empty() ? 0 : refuse(board_.problem());
}

void ChipsPlayer::tell_device() {
    DeviceEvent event;
    while (board_.take(event)) {
        if (event.word == "serial") {
            device_->wrote({event.bytes.begin(), event.bytes.end()}, event.time);
            continue;
        }
        const auto change = read_disk_change(event.word);
        if (!change) {
            if (const auto kind = read_usb(event.word)) device_->happened(*kind, event.time);
            continue;
        }
        if (!usb_.is_visible()) device_->run();  // first what has come before it
        if (!usb_.is_visible()) return board_.stop("no disk is visible for " + event.word);
        if (!carry_out(*change, reinterpret_cast<uint8_t*>(memory_.data()), disk_bytes_)) {
            return board_.stop("impossible on the disk: " + event.word);
        }
        device_->happened(UsbEvent::written, event.time);
    }
    if (calculation_.wake_at() <= board_.now()) {
        const int64_t time = calculation_.wake_at();
        device_->calculated(calculation_.take(), time);
    }
}

void ChipsPlayer::show(const Screen& screen) {
    std::string text = text_form(screen);
    if (text != shown_) board_.say("screen " + text);
    shown_ = std::move(text);
    screen_ = screen;
}

void ChipsPlayer::answer(const DeviceEvent& question) {
    if (question.word == "look") {
        std::cout << question.time << " look " << shown_ << std::endl;
        return;
    }
    const std::string name = question.word.substr(question.word.find(' ') + 1);
    if (shots_.empty() || !take_shot(screen_, shots_ + "/" + name)) {
        board_.stop("the picture cannot be written: " + question.word);
    }
}

}  // namespace

int play_receiver_on_chips(SimulatedFlash& flash, const std::vector<std::string>& options, std::istream& events) {
    if (!flash.load()) return refuse("the file of the flash cannot be read");
    PlayedBoard board(flash);
    ChipsPlayer player(flash, board);
    std::vector<std::string> for_board = options;
    if (!player.read_options(for_board)) return refuse("wrong option of receiver");
    const std::string problem = board.read_options(for_board, events);
    if (!problem.empty()) return refuse(problem);
    flash.set_timer(&board);
    play_arduino_on(board);
    board.power_on();
    return player.play();
}
