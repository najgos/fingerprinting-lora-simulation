// The program of a station on the board.
#pragma once

#include "board/board.h"

// Begins everything and returns: the tasks go on. `board` has begun and stays for ever. To be called once, in `setup`.
void start_transmitter(Board& board);
