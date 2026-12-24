#include "board/usb_driver.h"

#include <Arduino.h>
#include <esp32-hal-tinyusb.h>

#include <algorithm>
#include <cstring>

#include "device/dcd.h"
#include "device/usbd_pvt.h"

// The core has a class for USB disks, USBMSC, but it answers every access to a disk that has gone with "busy": then the
// task of the USB asks for ever. So the callbacks of TinyUSB are here, and USBMSC must not be used beside them.

namespace {

constexpr uint32_t REQUEST_BYTES = 5000;  // more than the longest request of the serial fallback
constexpr uint32_t SEND_MS = 1000;        // the longest wait for a computer that does not take its answer
constexpr uint32_t AWAY_MS = 100;         // so long the computer surely notices that the device is gone

UsbDriver* driver = nullptr;

uint16_t describe_disk(uint8_t* to, uint8_t* interface_number) {
    const uint8_t name = tinyusb_add_string_descriptor("LoRa files");
    const uint8_t endpoint = tinyusb_get_free_duplex_endpoint();
    if (endpoint == 0) return 0;
    const uint8_t descriptor[TUD_MSC_DESC_LEN] = {
        TUD_MSC_DESCRIPTOR(*interface_number, name, endpoint, static_cast<uint8_t>(0x80 | endpoint), 64)};
    std::memcpy(to, descriptor, sizeof descriptor);
    *interface_number += 1;
    return sizeof descriptor;
}

void set_text(uint8_t* to, size_t size, const char* text) {
    std::memset(to, ' ', size);
    std::memcpy(to, text, std::min(size, std::strlen(text)));
}

}  // namespace

UsbDriver::UsbDriver() : image_lock_(xSemaphoreCreateMutexStatic(&image_lock_space_)) {
    driver = this;
    tinyusb_enable_interface(USB_INTERFACE_MSC, TUD_MSC_DESC_LEN, describe_disk);
}

void UsbDriver::set_image(uint8_t* image, uint32_t size) {
    image_ = image;
    size_ = size;
}

template <typename Report>
void UsbDriver::on_event(Report report) {
    portENTER_CRITICAL_SAFE(&events_lock_);
    report(events_, millis());
    portEXIT_CRITICAL_SAFE(&events_lock_);
}

void UsbDriver::run(DiskSession& session) {
    for (;;) {
        UsbEvent event{};
        bool found = false;
        uint32_t now = 0;
        on_event([&](UsbEvents& events, uint32_t time) {
            found = events.take(event);
            now = time;
        });
        if (!found) {
            session.run(now);  // everything before `now` has been told, nothing after it
            break;
        }
        happened(event);
        switch (event.kind) {
            case UsbEvent::connected: session.connected(event.time); break;
            case UsbEvent::suspended: session.suspended(event.time); break;
            case UsbEvent::resumed: session.resumed(event.time); break;
            case UsbEvent::written: session.written(event.time); break;
            case UsbEvent::ejected: session.ejected(event.time); break;
        }
    }
}

void UsbDriver::show_disk() {
    xSemaphoreTake(image_lock_, portMAX_DELAY);
    held_ = false;
    present_ = true;
    xSemaphoreGive(image_lock_);
}

void UsbDriver::hide_disk() {
    xSemaphoreTake(image_lock_, portMAX_DELAY);
    present_ = false;
    xSemaphoreGive(image_lock_);
}

void UsbDriver::hold_writes(bool held) {
    xSemaphoreTake(image_lock_, portMAX_DELAY);
    held_ = held;
    xSemaphoreGive(image_lock_);
}

bool UsbDriver::has_new_writes() {
    bool answer = false;
    on_event([&](UsbEvents& events, uint32_t) { answer = events.has_writes(); });
    return answer;
}

void UsbDriver::leave_bus() {
    tud_disconnect();
}

void UsbDriver::join_bus() {
    delay(AWAY_MS);
    tud_connect();
}

bool UsbDriver::is_inside(uint32_t sector, uint32_t offset, uint32_t size) const {
    return uint64_t{sector} * SECTOR_BYTES + offset + size <= size_;
}

int32_t UsbDriver::read(uint32_t sector, uint32_t offset, void* data, uint32_t size) {
    int32_t result = TUD_MSC_RET_ERROR;
    xSemaphoreTake(image_lock_, portMAX_DELAY);
    if (present_ && is_inside(sector, offset, size)) {
        std::memcpy(data, image_ + sector * SECTOR_BYTES + offset, size);
        result = size;
    }
    xSemaphoreGive(image_lock_);
    return result;
}

int32_t UsbDriver::write(uint32_t sector, uint32_t offset, const void* data, uint32_t size) {
    int32_t result = TUD_MSC_RET_ERROR;
    xSemaphoreTake(image_lock_, portMAX_DELAY);
    if (present_ && is_inside(sector, offset, size)) {
        if (held_) {
            result = TUD_MSC_RET_BUSY;
        } else {
            std::memcpy(image_ + sector * SECTOR_BYTES + offset, data, size);
            on_event([](UsbEvents& events, uint32_t now) { events.write(now); });
            result = size;
        }
    }
    xSemaphoreGive(image_lock_);
    // TinyUSB asks again at once. Its task comes before all others, which would never run without a pause.
    if (result == TUD_MSC_RET_BUSY) vTaskDelay(1);
    return result;
}

void UsbDriver::eject() {
    xSemaphoreTake(image_lock_, portMAX_DELAY);
    const bool was_present = present_;
    present_ = false;  // at once: a computer that still finds a disk after the eject shows it again
    xSemaphoreGive(image_lock_);
    if (was_present) on_event([](UsbEvents& events, uint32_t now) { events.eject(now); });
}

// --- the callbacks of TinyUSB ----------------------------------------------------------------------------------------

extern "C" {

void tud_msc_inquiry_cb(uint8_t, uint8_t vendor[8], uint8_t product[16], uint8_t revision[4]) {
    set_text(vendor, 8, "LoRa");
    set_text(product, 16, "Files");
    set_text(revision, 4, "1");
}

bool tud_msc_test_unit_ready_cb(uint8_t) {
    return driver->is_present();
}

void tud_msc_capacity_cb(uint8_t, uint32_t* sectors, uint16_t* sector_bytes) {
    *sectors = driver->is_present() ? driver->sectors() : 0;
    *sector_bytes = driver->is_present() ? UsbDriver::SECTOR_BYTES : 0;
}

int32_t tud_msc_read10_cb(uint8_t, uint32_t sector, uint32_t offset, void* data, uint32_t size) {
    return driver->read(sector, offset, data, size);
}

int32_t tud_msc_write10_cb(uint8_t, uint32_t sector, uint32_t offset, uint8_t* data, uint32_t size) {
    return driver->write(sector, offset, data, size);
}

bool tud_msc_start_stop_cb(uint8_t, uint8_t, bool start, bool load_eject) {
    if (!start && load_eject) driver->eject();
    return true;
}

// The bus. The core reports it too, but late, through another task.
void tud_event_hook_cb(uint8_t, uint32_t event, bool) {
    if (driver == nullptr) return;
    if (event == DCD_EVENT_SUSPEND) driver->on_event([](UsbEvents& events, uint32_t now) { events.sleep(now); });
    if (event == DCD_EVENT_RESUME) driver->on_event([](UsbEvents& events, uint32_t now) { events.wake(now); });
}

// A driver that takes no part of the device, but hears when the device is reset (also by configuration 0) and set up,
// in the right order between the accesses to the disk.
const usbd_class_driver_t* usbd_app_driver_get_cb(uint8_t* count) {
    static const usbd_class_driver_t listener = [] {
        usbd_class_driver_t it = {};
        it.name = "listener";
        it.init = [] {};
        it.deinit = [] { return true; };
        it.reset = [](uint8_t) { driver->on_event([](UsbEvents& events, uint32_t now) { events.reset(now); }); };
        it.open = [](uint8_t, const tusb_desc_interface_t*, uint16_t) -> uint16_t {
            driver->on_event([](UsbEvents& events, uint32_t now) { events.set_up(now); });
            return 0;  // not mine: TinyUSB asks the next driver
        };
        return it;
    }();
    *count = 1;
    return &listener;
}

}  // extern "C"

// --- the serial port -------------------------------------------------------------------------------------------------

void UsbSerial::begin() {
    Serial.setRxBufferSize(REQUEST_BYTES);  // the 256 bytes of the core are too few
    Serial.setTxTimeoutMs(SEND_MS);
    // Otherwise a program that opens and closes the port in a certain way sends the chip into its boot loader.
    Serial.enableReboot(false);
}

void UsbSerial::send(const std::string& bytes) {
    Serial.write(reinterpret_cast<const uint8_t*>(bytes.data()), bytes.size());
}

uint32_t UsbSerial::receive(void* data, uint32_t size) {
    return Serial.available() > 0 ? Serial.read(static_cast<uint8_t*>(data), size) : 0;
}
