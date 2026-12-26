#include "transmitter_program.h"

#include <esp_heap_caps.h>

#include <optional>

#include "board/flash_files.h"
#include "board/led.h"
#include "board/tasks.h"
#include "board/usb_driver.h"
#include "pins.h"
#include "station_device.h"
#include "usb_disk.h"

namespace {

// The light tells everything that is to be told.
class Usb : public UsbDriver {
    void saved(const std::vector<std::string>&) override {}
    void failed(Status) override {}
};

Usb usb;  // see `UsbDriver`: it must be there before `setup`
UsbSerial port;
Led light;
Partition partition;
std::optional<StationRadio> radio;
std::optional<PatientFlash> flash;
std::optional<FlashFiles> files;
std::optional<Store> store;
std::optional<StationDevice> device;

void run_radio(Board& board) {
    radio->run();
    board.rest(radio->wake_at());
}

void run_files(Board& board) {
    UsbEvent::Kind kind;
    int64_t time;
    while (usb.take(kind, time)) device->happened(kind, time);
    static char data[1024];
    while (const uint32_t size = port.receive(data, sizeof data)) device->receive(data, size);
    device->run();
    tell_alive();
    board.rest(device->wake_at());
}

}  // namespace

void start_transmitter(Board& board) {
    port.begin();
    light.begin(pins::LIGHT);
    radio.emplace(board);
    flash.emplace(partition, *radio, board);
    files.emplace(partition, *flash);
    files->start();  // when it fails nothing can be read: the light says so, and bringup/usb_disk_trial.cpp more
    store.emplace(*files);

    // The disk takes most of the PSRAM. Without it there is none, but the station sends.
    uint32_t disk_bytes = partition.size() + DISK_EXTRA_BYTES;
    auto* const disk = static_cast<uint8_t*>(heap_caps_malloc(disk_bytes, MALLOC_CAP_SPIRAM));
    if (disk == nullptr) disk_bytes = 0;
    usb.set_image(disk, disk_bytes);
    device.emplace(board, *radio, *store, light, usb, port, disk, disk_bytes);

    const auto radio_task = start_task("radio", 8192, RADIO_PRIORITY, RADIO_CORE, [&board] { run_radio(board); });
    board.set_radio_task(radio_task);
    start_task("files", 16384, FILES_PRIORITY, FILES_CORE, [&board] { run_files(board); });
}
