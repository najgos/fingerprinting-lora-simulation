// A whole station but its radio and the hardware: it reads its files, gives them to a computer over USB, takes over
// what the computer has changed, and tells by its light how it is.
#pragma once

#include "battery.h"
#include "disk_session.h"
#include "light.h"
#include "serial_files.h"
#include "station_radio.h"

// Its calls may take as long as writing the whole flash. They come from one task, that of the files. The flash of
// `store` must be a `PatientFlash` with the same radio, so that the station goes on sending meanwhile.
//
// The light, at most a second after each change:
//  - steady: the USB disk holds something that is not saved yet, so the cable must not be pulled
//  - fast: files are missing or wrong, or could not be saved, or the radio does not answer
//  - otherwise it blinks the number of the station
class StationDevice : private DiskDriver {
public:
    // The image of the USB disk is made in `disk`.
    StationDevice(Hardware& hardware, StationRadio& radio, Store& store, Light& light, DiskDriver& usb,
                  SerialPort& port, uint8_t* disk, uint32_t disk_bytes);

    void happened(UsbEvent::Kind kind, int64_t time);  // see `DiskSession`
    void receive(const void* data, uint32_t size);     // from the serial port

    void run();  // to be called at `wake_at()` and after every event. The first call begins everything
    int64_t wake_at() const;

private:
    void making_disk() override { usb_.making_disk(); }
    void show_disk() override;
    void hide_disk() override;
    void hold_writes(bool held) override;
    bool has_new_writes() override { return usb_.has_new_writes(); }
    void leave_bus() override { usb_.leave_bus(); }
    void join_bus() override { usb_.join_bus(); }
    void saved(const std::vector<std::string>& kept) override;
    void failed(Status status) override;

    void read_files();
    void show_state();

    Hardware& hardware_;
    StationRadio& radio_;
    Store& store_;
    Light& light_;
    DiskDriver& usb_;
    DiskSession session_;
    SerialFiles serial_;
    Battery battery_;
    int64_t measure_at_ = 0;  // the battery

    bool has_begun_ = false;
    uint32_t changes_ = 0;  // of the store, when the files were read
    uint8_t number_ = 0;    // of the station, 0 without good files

    bool is_visible_ = false;     // the disk
    bool is_saving_ = false;      // its changes
    bool is_used_ = false;        // the computer has written to this disk, or ejected it
    bool has_lost_copy_ = false;  // changes were not saved, and no used disk was saved since
    bool has_no_disk_ = false;    // the latest one could not be made
};
