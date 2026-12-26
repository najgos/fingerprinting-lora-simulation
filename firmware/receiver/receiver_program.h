// The program of the receiver on the board.
#pragma once

#include "board/board.h"
#include "receiver/screen_painter.h"

// Begins everything and returns: the tasks go on. `board` has begun and stays for ever. To be called once, in `setup`.
// `watcher`, for tests: gets every screen when the person sees it, from the task of the display.
void start_receiver(Board& board, ScreenPainter::Watcher watcher = nullptr);
