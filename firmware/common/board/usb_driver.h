// The USB side of the board, on TinyUSB of the Arduino core: the disk, what the computer does with it, and the serial
// port. Both go through the same cable.
#pragma once

#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/semphr.h>

#include "disk_session.h"
#include "serial_files.h"
#include "usb_events.h"

// There is one object, and it must be global: the core starts the USB before `setup`, and the disk must have been
// announced by then. A program without it has only the serial port.
class UsbDriver : public DiskDriver {
public:
    UsbDriver();

    // Before the first `show_disk`: the image the computer sees.
    void set_image(uint8_t* image, uint32_t size);

    // What has happened, the oldest event first, with its time in microseconds since power-up. False when there is
    // nothing more. To be called often.
    bool take(UsbEvent::Kind& kind, int64_t& time);

    void show_disk() override;
    void hide_disk() override;
    void hold_writes(bool held) override;
    bool has_new_writes() override;
    void leave_bus() override;
    void join_bus() override;
    void saved(const std::vector<std::string>&) override {}  // whoever uses the driver tells the person
    void failed(Status) override {}

    // For TinyUSB, from its task and, only `on_event`, from its interrupt.
    static constexpr uint32_t SECTOR_BYTES = 512;
    int32_t read(uint32_t sector, uint32_t offset, void* data, uint32_t size);
    int32_t write(uint32_t sector, uint32_t offset, const void* data, uint32_t size);
    bool is_present() const { return present_; }
    uint32_t sectors() const { return size_ / SECTOR_BYTES; }
    void eject();
    template <typename Report>
    void on_event(Report report);

private:
    bool is_inside(uint32_t sector, uint32_t offset, uint32_t size) const;

    uint8_t* image_ = nullptr;
    uint32_t size_ = 0;

    // Held for each access of the computer to the image, and to change the two flags.
    StaticSemaphore_t image_lock_space_;
    SemaphoreHandle_t image_lock_;
    volatile bool present_ = false;
    volatile bool held_ = false;

    portMUX_TYPE events_lock_ = portMUX_INITIALIZER_UNLOCKED;
    UsbEvents events_;
};

// The serial port of the USB cable. `Serial` can be used for other text too.
class UsbSerial : public SerialPort {
public:
    void begin();  // first of all in `setup`
    void send(const std::string& bytes) override;
    uint32_t receive(void* data, uint32_t size);  // what has arrived, without waiting
};

// Tells a device all that the computer has done since the last call.
template <typename Device>
void tell(Device& device, UsbDriver& usb, UsbSerial& port) {
    UsbEvent::Kind kind;
    int64_t time;
    while (usb.take(kind, time)) device.happened(kind, time);
    static char data[1024];
    while (const uint32_t size = port.receive(data, sizeof data)) {
        device.wrote(std::string(data, size), esp_timer_get_time());
    }
}
