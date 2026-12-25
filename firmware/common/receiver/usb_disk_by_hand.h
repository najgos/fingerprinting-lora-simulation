// The USB disk as the person sees it: its screen, and the message when it has gone.
#pragma once

#include "disk_session.h"
#include "page.h"
#include "usb_events.h"

// Shows what `DiskSession` does, and passes everything on to the driver of the USB. Every time is in microseconds of
// the receiver's own clock.
class UsbDiskByHand : private DiskDriver {
public:
    UsbDiskByHand(Store& store, DiskDriver& usb, uint8_t* image, uint32_t size, ScreenKeeper& keeper)
        : usb_(usb), keeper_(keeper), session_(store, *this, image, size) {}

    void happened(UsbEvent::Kind kind, int64_t time);
    int64_t wake_at() const;
    void run(int64_t now);

    // Between the two no disk appears. `keep_away` is false when it is there already.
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
    bool is_saving_ = false;     // while the disk stays
    std::vector<Text> result_;   // of the latest take-over, until the computer writes again
    bool is_used_ = false;       // the computer has written to this disk, or ejected it
    bool has_lost_copy_ = false;  // a disk has gone without being saved, and no used one was saved since
    int64_t now_ = 0;            // of the latest call
    DiskSession session_;
};
