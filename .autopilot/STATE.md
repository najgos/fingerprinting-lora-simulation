> After a break or compaction: read the autopilot skill's SKILL.md and the files in contract/, then continue from "Now".

Program folder: repository root
Branch: claude/eager-rubin-72mxgf
Push: yes
Conversation language: Polish
Phase: interview
Stage: none
Iteration: 0 / 8
No progress: 0 / 2
Passing: none
Running: none
Lock: cse_01YBX8EeGLkXehdB18gRbnXh, since 2026-12-24 14:47
Waiting for: interview round 1, eight questions

## Now
Interview, round 1 asked (QUESTIONS.md). The user's full request is in the first message of the session; its rules:
- docs/device-files.md is binding; the desktop program and that document are not changed without asking.
- Only firmware/ and a GitHub Actions workflow (contents: read) are new. PlatformIO sites stay blocked in the cloud; compile in GitHub Actions and check the result after every push. No secrets in the repository.
- No branch but this one may be pushed. The user stopped general-purpose agents once, while sending the drawings.

## Facts found (move to DECISIONS.md / GOAL.md)
- Survey: Python 3.13 venv in .venv; ruff check . clean; pytest 1169 passed, 3 skipped, 1 failed here only because of root (test_window.py::test_save_figures_checks_every_target_before_writing_any, read-only file); the same commit passes in GitHub Actions. Suite takes 8.5 min in one process, 4 cores: run it in parts.
- User's drawings: transmitter and receiver agree with the pins in the request. Divider 330+330 ohm on D0 (5.6 mA all the time), LED1 on 3V3 always lit (not controllable), BLK on 3V3 (backlight always on), switch in the battery line: the battery charges only with the switch on. Antenna 868 MHz 3 dBi.
- Radio pins agree with the Meshtastic variant seeed_xiao_s3 (SCK 7, MISO 8, MOSI 9, NSS 41, DIO1 39, BUSY 40, RESET 42, RXEN 38, DIO2 as the TX switch, TCXO 1.8 V, button GPIO21, LED 48). Seeed's own schematic PDF not read yet: files.seeedstudio.com is blocked.
- Platform: pioarduino 55.03.313 (Arduino 3.3.13, IDF 5.5.6, Apache-2.0), every package from GitHub releases by exact URL. The official platform now has Arduino 2.0.17 in 6.x/7.x and 4.x in 8.x/9.x.
- Libraries: RadioLib 7.8.1 or 8.0.0 (new API, MIT), Adafruit ST7735/ST7789 1.12.0 (depends on GFX, seesaw, SD), GFX 1.13.0 (BSD), BusIO 1.17.4, TFT_eSPI 2.5.33.
- Arduino core: wear levelling sectors default to 4096 bytes, so FAT on flash has 4096-byte sectors; a cut during the erase of a directory sector can lose the file list.
- Proposed storage: LittleFS in flash; on USB a FAT image with 512-byte sectors in PSRAM, changes copied back to flash. Fallback: serial transfer.
- Period: 100 or 10 x airtime; the least free time in a quarter is 30.9 ms (869.4-869.65, 250 kHz, SF7, 10 bytes, period 206 ms).

## Tasks

## What failed
