// What all trial programs do at the serial port of the USB cable.
#pragma once

#include <functional>

#include "board/usb_driver.h"
#include "trial_text.h"

const char* start_reason();  // why the chip has started, for a person

// To be called often. Sends the new lines, or all when somebody has just opened a terminal, and reads what is typed.
// `others` gets everything that has arrived before the words in it are obeyed. A computer that does not read holds each
// call up for a second.
void serve_terminal(UsbSerial& port, TrialText& text, const TrialText::Obey& obey,
                    const std::function<void(const char* data, uint32_t size)>& others = {});
