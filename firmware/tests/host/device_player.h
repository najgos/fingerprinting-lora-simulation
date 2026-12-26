// What the players of the two whole devices have in common: the computer at the other end of the cable.
#pragma once

#include "device_events.h"
#include "fake_usb.h"
#include "played_board.h"

// Tells the device what has happened there. The computer changes the image of the disk directly, and only while there
// is one: otherwise the board stops.
template <typename Device>
void tell(Device& device, const DeviceEvent& event, PlayedBoard& board, const FakeUsb& usb, uint8_t* disk,
          uint32_t disk_bytes) {
    if (event.word == "serial") return device.wrote({event.bytes.begin(), event.bytes.end()}, event.time);
    if (const auto kind = read_usb(event.word)) return device.happened(*kind, event.time);
    if (!usb.is_visible()) device.run();  // first what has come before it
    if (!usb.is_visible()) return board.stop("no disk is visible for " + event.word);
    if (!carry_out(*read_disk_change(event.word), disk, disk_bytes)) {
        return board.stop("impossible on the disk: " + event.word);
    }
    device.happened(UsbEvent::written, event.time);
}
