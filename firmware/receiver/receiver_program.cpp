#include "receiver_program.h"

#include <esp_heap_caps.h>

#include <algorithm>
#include <atomic>
#include <optional>

#include "board/flash_files.h"
#include "board/tasks.h"
#include "board/usb_driver.h"
#include "receiver/receiver_device.h"
#include "usb_disk.h"

namespace {

// The screen shows what the receiver itself says about it.
class Usb : public UsbDriver {
    void saved(const std::vector<std::string>&) override {}
    void failed(Status) override {}
};

// The positions of a walk. One task asks, the one of lowest priority calculates.
class Calculation : public PositionTask {
public:
    void calculate(const UpdateRequest& request) override {
        request_ = request;
        state_ = State::asked;
    }

    void run(Hardware& hardware) {
        if (state_ != State::asked) return;
        result_ = positions_.calculate(request_);
        time_ = hardware.now();
        state_ = State::ready;
    }

    bool take(Position& result, int64_t& time) {
        if (state_ != State::ready) return false;
        result = result_;
        time = time_;
        state_ = State::idle;
        return true;
    }

private:
    enum class State : uint8_t { idle, asked, ready };  // it also tells which of the two tasks may use the others

    std::atomic<State> state_{State::idle};
    UpdateRequest request_{};
    Position result_{};
    int64_t time_ = 0;
    WalkPositions positions_;
};

Usb usb;  // see `UsbDriver`: it must be there before `setup`
UsbSerial port;
Partition partition;
Calculation calculation;
SPIClass screen_bus(HSPI);  // the radio has the other one
std::optional<ScreenPainter> painter;
std::optional<ReceiverFlash> flash;
std::optional<FlashFiles> files;
std::optional<Store> store;
std::optional<ReceiverDevice> device;

void run_radio(Board& board) {
    device->run_radio();
    board.rest(device->radio_wake_at());
}

void run_files(Board& board) {
    UsbEvent::Kind kind;
    int64_t time;
    while (usb.take(kind, time)) device->happened(kind, time);
    static char data[1024];
    while (const uint32_t size = port.receive(data, sizeof data)) device->wrote(std::string(data, size), board.now());
    Position position;
    if (calculation.take(position, time)) device->calculated(position, time);
    device->run();
    tell_alive();
    board.rest(device->wake_at());
}

void run_display(Board& board) {
    if (!painter->run()) board.rest(NEVER);
}

void run_calculation(Board& board) {
    calculation.run(board);
    board.rest(NEVER);
}

// Most of the PSRAM, taken once: later there might be no such piece any more. Without it there is no disk and no map,
// but a scan goes on as usual.
ReceiverMemory reserve_memory() {
    ReceiverMemory memory = {nullptr, LARGEST_MAP_MEMORY, partition.size() + DISK_EXTRA_BYTES};
    memory.bytes = heap_caps_malloc(std::max(memory.map_bytes, memory.disk_bytes),
                                           MALLOC_CAP_SPIRAM);
    if (memory.bytes == nullptr) memory.map_bytes = memory.disk_bytes = 0;
    return memory;
}

}  // namespace

void start_receiver(Board& board, ScreenPainter::Watcher watcher) {
    port.begin();
    painter.emplace(board, screen_bus, std::move(watcher));
    start_task("display", 8192, DISPLAY_PRIORITY, FILES_CORE, [&board] { run_display(board); });
    flash.emplace(partition, *painter, board);
    files.emplace(partition, *flash);
    files->start();  // when it fails nothing can be read, and the receiver says so
    store.emplace(*files);
    const ReceiverMemory memory = reserve_memory();
    usb.set_image(static_cast<uint8_t*>(memory.bytes), memory.disk_bytes);
    device.emplace(board, *painter, *flash, *store, calculation, usb, port, memory, board.random());

    const auto radio_task = start_task("radio", 8192, RADIO_PRIORITY, RADIO_CORE, [&board] { run_radio(board); });
    board.set_radio_task(radio_task);
    start_task("files", 16384, FILES_PRIORITY, FILES_CORE, [&board] { run_files(board); });
    start_task("calculation", 8192, CALCULATION_PRIORITY, RADIO_CORE, [&board] { run_calculation(board); });
}
