#include "transmitter_player.h"

#include <algorithm>

#include "device_events.h"
#include "fake_usb.h"
#include "littlefs_files.h"
#include "played_board.h"
#include "site_commands.h"
#include "station_device.h"
#include "usb_disk.h"

namespace {

class PrintingUsb : public FakeUsb {
public:
    explicit PrintingUsb(PlayedBoard& board) : board_(board) {}

    void show_disk() override {
        FakeUsb::show_disk();
        board_.say("disk-on");
    }
    void hide_disk() override {
        FakeUsb::hide_disk();
        board_.say("disk-off");
    }
    void saved(const std::vector<std::string>& kept) override {
        FakeUsb::saved(kept);
        board_.say("saved");
    }
    void failed(Status status) override {
        FakeUsb::failed(status);
        board_.say("failed");
    }

private:
    PlayedBoard& board_;
};

class PrintingSerial : public SerialPort {
public:
    explicit PrintingSerial(PlayedBoard& board) : board_(board) {}
    void send(const std::string& bytes) override {
        board_.say("serial", reinterpret_cast<const uint8_t*>(bytes.data()), bytes.size());
    }

private:
    PlayedBoard& board_;
};

// The stations around follow the plan that is in the flash.
std::optional<RadioSettings> air_of(Store& store) {
    StationFiles files;
    return read_station_files(store, files).empty() ? std::optional(files.plan.radio) : std::nullopt;
}

}  // namespace

int play_transmitter(SimulatedFlash& flash, const std::vector<std::string>& options, std::istream& events) {
    if (!flash.load()) return refuse("the file of the flash cannot be read");
    PlayedBoard board(flash);
    const std::string problem = board.read_options(options, events);
    if (!problem.empty()) return refuse(problem);
    flash.set_timer(&board);

    Light light;
    board.power_on(&light);
    StationRadio radio(board);
    PatientFlash patient(flash, radio, board);
    LittlefsFiles files(patient);
    const bool is_mounted = flash.size() % BLOCK_BYTES == 0 && files.mount() == Status::ok;
    if (board.is_off()) return 0;
    if (!is_mounted) return refuse("this flash is not formatted");
    Store store(files);
    std::vector<uint8_t> disk(flash.size() + DISK_EXTRA_BYTES);
    PrintingUsb usb(board);
    PrintingSerial port(board);
    StationDevice device(board, radio, store, light, usb, port, disk.data(), disk.size());

    board.set_air(air_of(store));
    uint32_t changes = store.changes();
    while (!board.is_off()) {
        DeviceEvent event;
        if (board.take(event)) {
            if (const auto kind = read_usb(event.word)) {
                device.happened(*kind, event.time);
            } else if (const auto change = read_disk_change(event.word)) {
                if (!usb.is_visible()) return refuse("no disk is visible for " + event.word);
                if (!carry_out(*change, disk.data(), disk.size())) return refuse("impossible: " + event.word);
                device.happened(UsbEvent::written, event.time);
            } else {
                device.receive(event.bytes.data(), event.bytes.size());
            }
        }
        radio.run();
        device.run();
        if (!board.is_off() && store.changes() != changes) {
            changes = store.changes();
            board.set_air(air_of(store));
        }
        if (!board.has_events()) board.sleep_until(std::min(radio.wake_at(), device.wake_at()));
    }
    return 0;
}
