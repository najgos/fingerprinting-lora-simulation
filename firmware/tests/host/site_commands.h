// The commands of fwhost about the files of a site and the radio. Their result is the exit code.
#pragma once

#include <string>
#include <vector>

#include "store.h"

int refuse(const std::string& reason);  // prints why a command is refused; in main.cpp

bool read_bytes(const std::string& text, std::vector<uint8_t>& bytes);  // two hex digits each

int show_plan(OpenFile& file, const std::vector<std::string>& nodes);
int show_station(Store& store);
int show_map(Store& store, OpenFile& file, const std::vector<std::string>& options);
int show_route(OpenFile& file, const std::string& site);

// Reads lines, one question each, and prints the answers. HEX: the bytes of a frame.
//   make SITE STATION COUNTER BATTERY PAYLOAD   HEX
//   read SITE HEX                               STATION COUNTER BATTERY, or `none`
//   air SF BANDWIDTH PAYLOAD                    US on `on` or `off`: the low data rate optimisation
//   turn STATION PERIOD                         US, when the frame ends
//   clock PERIOD US                             begins a clock of cycles; no answer
//   heard US STATION COUNTER                    CYCLE BEGIN of the running cycle, CYCLE of the frame, `jumped`
//                                               or `follows`
//   cycle US                                    CYCLE BEGIN of the running cycle, CYCLE of the next one
int radio();
