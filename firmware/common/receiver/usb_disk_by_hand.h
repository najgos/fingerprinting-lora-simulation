// The cable as the person sees it: the USB disk with its screen, the message when it has gone, and the files through
// the serial port.
#pragma once

#include "disk_session.h"
#include "page.h"
#include "serial_files.h"
#include "usb_events.h"

// Shows what `DiskSession` does, and passes everything on to the driver of the USB. Every time is in microseconds of
// the receiver's own clock.
class UsbDiskByHand : private DiskDriver {
public:
    UsbDiskByHand(Store& store, DiskDriver& usb, SerialPort& port, uint8_t* image, uint32_t size,
                  ScreenKeeper& keeper)
        : usb_(usb), keeper_(keeper), session_(store, *this, image, size), serial_(store, port, &session_) {}

    void happened(UsbEvent::Kind kind, int64_t time);
    void receive(const std::string& bytes, int64_t time);  // from the serial port
    int64_t wake_at() const;
    void run(int64_t now);

    // Between the two no disk appears, and nothing is changed through the serial port. `keep_away` is false when the
    // disk is there already.
    bool keep_away(int64_t now);
    void let_come(int64_t now);
    bool is_kept_away() const { return session_.is_measuring(); }

    // Then nothing else is shown.
    bool is_on_screen() const { return state_ != State::gone; }
    View view() const;

private:
    enum class State : uint8_t { gone, making, there, leaving };  // `leaving`: its changes are being taken over

    void making_disk() override;
    void show_disk() override;
    void hide_disk() override;
    void hold_writes(bool held) override;
    bool has_new_writes() override { return usb_.has_new_writes(); }
    void leave_bus() override { usb_.leave_bus(); }
    void join_bus() override { usb_.join_bus(); }
    void saved(const std::vector<std::string>& kept) override;
    void failed(Status status) override;
    void show_result(std::vector<Text> result);
    void tell(Message message);

    DiskDriver& usb_;
    ScreenKeeper& keeper_;
    State state_ = State::gone;
    bool is_saving_ = false;         // while the disk stays
    std::vector<Text> result_;       // of the latest take-over, until the computer writes again
    bool comes_after_loss_ = false;  // this disk: what was written to an earlier one is lost
    int64_t now_ = 0;                // of the latest call
    DiskSession session_;
    SerialFiles serial_;
};
