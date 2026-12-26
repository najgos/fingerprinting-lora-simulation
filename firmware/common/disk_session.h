// When the USB disk appears, when its changes are taken over into the flash, and when it goes.
//  - It appears when a computer has set the device up, but never during a measurement: then at its end, or when the
//    computer wakes up after it.
//  - 5 s after the computer has last written, the changes are taken over without deletions. The disk stays visible.
//  - After an eject they are taken over with deletions. The disk stays away until a computer sets the device up anew.
//  - A pulled cable and a sleeping computer look alike: the USB bus sleeps. After 3 s of it the device leaves the bus,
//    takes the changes over without deletions and joins the bus again, for the computer to set it up anew.
//  - A shorter sleep changes nothing, also when the device is set up anew after it: like any USB disk that is pulled
//    out and plugged in again, it still holds what was written to it.
//  - A write during the sleep only starts the 3 s again: it may have been held back.
//  - A copy is interrupted when the sleep begins less than 500 ms after a write, or when a write comes during it. Then
//    nothing is taken over (Status::interrupted) until the computer, awake again, writes once more: half a plan must
//    not replace a whole one.
#pragma once

#include <optional>

#include "store.h"
#include "usb_events.h"

// What the session needs from the USB driver and the display.
class DiskDriver {
public:
    virtual ~DiskDriver() = default;
    virtual void making_disk() {}  // the image is about to be made, which takes a while: for a log
    virtual void show_disk() = 0;  // from now on the computer reads and writes the image
    virtual void hide_disk() = 0;  // when it returns, the computer no longer does
    // While held, the writes of the computer wait. When hold_writes(true) returns, none is under way.
    virtual void hold_writes(bool held) = 0;
    // Whether the computer has changed the image and `DiskSession::written` has not been told yet.
    virtual bool has_new_writes() = 0;
    virtual void leave_bus() = 0;
    virtual void join_bus() = 0;

    // The changes are in the flash. `kept` as from `take_over`.
    virtual void saved(const std::vector<std::string>& kept) = 0;
    // The changes could not be taken over, or, when the disk should appear, it could not be made. The next write, eject
    // or setting up of the device tries again (after Status::interrupted: not the eject).
    virtual void failed(Status status) = 0;
};

// Gets every event together with the time when it happened, in milliseconds that may overflow, in the order of the
// events. They must not come from an interrupt or another task: a call can take as long as writing the whole flash.
//
// What the board must report:
//  - `connected` when the computer has set the device up (a configuration other than 0 is chosen), again after a reset.
//  - `suspended` whenever the device is "not mounted or asleep": when the bus sleeps, and also when the computer drops
//    the device without that, by a bus reset or by choosing configuration 0. `resumed` when it wakes up set up as
//    before.
//  - `written` for every write to the image, also one that was held back, with the time when it was done.
//  - `ejected` only for the SCSI command START STOP UNIT with `start == 0 && load_eject`. With other values it only
//    switches the motor of a disk, e.g. before a sleep, and the user has not finished.
class DiskSession {
public:
    // The driver shows the disk of `size` bytes at `image`, which the computer changes directly.
    DiskSession(Store& store, DiskDriver& driver, uint8_t* image, uint32_t size)
        : store_(store), driver_(driver), image_(image), size_(size) {}

    void run(uint32_t now);  // to be called often, after the events that happened before `now`
    std::optional<uint32_t> wake_at() const;  // or when this time comes; none while nothing is due by itself

    void happened(UsbEvent::Kind kind, uint32_t now);  // calls the one of these that belongs to it
    void connected(uint32_t now);  // the computer has set the device up
    void written(uint32_t now);    // the computer has changed the image
    void ejected(uint32_t now);
    void suspended(uint32_t now);  // the bus begins to sleep
    void resumed(uint32_t now);

    bool start_measurement(uint32_t now);  // false while the disk is visible: no measurement may start
    void finish_measurement(uint32_t now);

    // Before the serial fallback changes a file. A visible disk would not show the change, and an eject would undo it.
    // So its changes are taken over without deletions, and it goes until the computer sets the device up anew, while
    // the device stays on the bus. Unless the result is ok, the file must not be changed. Status::interrupted: the
    // computer is copying to the disk, which stays.
    Status hide_for_serial(uint32_t now);
    bool is_visible() const { return visible_; }
    bool is_measuring() const { return measuring_; }
    bool is_unsaved() const { return save_waits_; }  // the computer has written to the visible disk

    // Changes were not saved. That ends when what is on the same disk is saved after all. When the disk has gone, it
    // ends when a new one brings files or is ejected; a write alone says nothing, as Windows makes folders of its own
    // on every new disk.
    bool has_lost_copy() const { return has_failed_ || has_lost_copy_; }
    void file_came_otherwise() { has_failed_ = has_lost_copy_ = false; }  // through the serial port

private:
    bool is_copying(uint32_t now) const;
    void show_if_possible();
    void hide();
    Status save(bool deletions);

    Store& store_;
    DiskDriver& driver_;
    uint8_t* image_;
    uint32_t size_;

    bool wanted_ = false;         // a computer has set the device up, and neither ejected the disk nor gone since
    bool asleep_ = false;         // the bus
    bool measuring_ = false;
    bool visible_ = false;        // only when wanted and not measuring
    bool save_waits_ = false;     // something was written and not saved yet
    bool interrupted_ = false;    // the last copy of the computer
    bool has_failed_ = false;     // saving this disk, or the latest one if there is none
    bool has_lost_copy_ = false;  // from an earlier one
    uint32_t last_write_ = 0;     // when `save_waits_`
    uint32_t leave_at_ = 0;       // when asleep
};

// For a clock in microseconds that does not overflow.
uint32_t session_time(int64_t now);
int64_t wake_at(const DiskSession& session, int64_t now);  // or NEVER
