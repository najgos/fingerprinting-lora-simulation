# The host program, from the same sources as the firmware. Built by firmware/tests/build_host.py.
cmake_minimum_required(VERSION 3.16)
project(fwhost C CXX)

set(FIRMWARE ${CMAKE_CURRENT_SOURCE_DIR}/../..)
set(DEPS ${FIRMWARE}/.deps)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
add_compile_options(-O2 -g)  # no build type: those define NDEBUG, and the checks inside littlefs must stay on

add_library(littlefs STATIC ${FIRMWARE}/common/littlefs/lfs.c ${FIRMWARE}/common/littlefs/lfs_util.c)
target_compile_definitions(littlefs PRIVATE LFS_NO_DEBUG LFS_NO_WARN LFS_NO_ERROR)  # they would print on stdout

set(FATFS ${DEPS}/esp-idf/components/fatfs)
add_library(fatfs STATIC
    ${FATFS}/src/ff.c
    ${FATFS}/src/ffunicode.c
    ${FATFS}/diskio/diskio.c
    ${FATFS}/port/linux/ffsystem.c)
target_include_directories(fatfs SYSTEM PUBLIC ${FATFS}/src ${FATFS}/diskio esp-idf)

set(GFX ${DEPS}/adafruit-gfx)
set(ST7789 ${DEPS}/adafruit-st7789)
add_library(gfx STATIC
    ${GFX}/Adafruit_GFX.cpp
    ${GFX}/Adafruit_SPITFT.cpp
    ${ST7789}/Adafruit_ST7789.cpp
    ${ST7789}/Adafruit_ST77xx.cpp)
target_include_directories(gfx SYSTEM PUBLIC ${GFX} ${ST7789} arduino)
target_compile_definitions(gfx PUBLIC ARDUINO=10800)

# Apart from the program: with the definitions of `gfx` it would look for the Arduino core.
set(RADIOLIB ${DEPS}/radiolib/src)
add_library(radio STATIC
    ${FIRMWARE}/common/radio.cpp
    ${RADIOLIB}/Hal.cpp
    ${RADIOLIB}/Module.cpp
    ${RADIOLIB}/modules/SX126x/SX1262.cpp
    ${RADIOLIB}/modules/SX126x/SX126x.cpp
    ${RADIOLIB}/modules/SX126x/SX126x_LR_FHSS.cpp
    ${RADIOLIB}/modules/SX126x/SX126x_commands.cpp
    ${RADIOLIB}/modules/SX126x/SX126x_config.cpp
    ${RADIOLIB}/protocols/PhysicalLayer/PhysicalLayer.cpp
    ${RADIOLIB}/utils/CRC.cpp
    ${RADIOLIB}/utils/ConvCode.cpp
    ${RADIOLIB}/utils/Utils.cpp)
target_include_directories(radio PRIVATE ${FIRMWARE}/common)
target_include_directories(radio SYSTEM PRIVATE ${RADIOLIB})
set_source_files_properties(${FIRMWARE}/common/radio.cpp PROPERTIES COMPILE_OPTIONS "-Wall;-Wextra")

add_executable(fwhost
    main.cpp
    chips_player.cpp
    device_events.cpp
    hand_player.cpp
    played_arduino.cpp
    played_board.cpp
    played_radio.cpp
    position_command.cpp
    receiver_player.cpp
    scan_player.cpp
    session_player.cpp
    shot.cpp
    simulated_flash.cpp
    site_commands.cpp
    station_player.cpp
    transmitter_player.cpp
    trial_player.cpp
    walk_player.cpp
    ${FIRMWARE}/common/battery.cpp
    ${FIRMWARE}/common/crc32.cpp
    ${FIRMWARE}/common/cycle_clock.cpp
    ${FIRMWARE}/common/disk_session.cpp
    ${FIRMWARE}/common/fat_volume.cpp
    ${FIRMWARE}/common/frame.cpp
    ${FIRMWARE}/common/light.cpp
    ${FIRMWARE}/common/littlefs_files.cpp
    ${FIRMWARE}/common/live_position.cpp
    ${FIRMWARE}/common/map.cpp
    ${FIRMWARE}/common/measurements.cpp
    ${FIRMWARE}/common/plan.cpp
    ${FIRMWARE}/common/radio_settings.cpp
    ${FIRMWARE}/common/random_numbers.cpp
    ${FIRMWARE}/common/receiver/buttons.cpp
    ${FIRMWARE}/common/receiver/draw.cpp
    ${FIRMWARE}/common/receiver/heard_stations.cpp
    ${FIRMWARE}/common/receiver/layout.cpp
    ${FIRMWARE}/common/receiver/page.cpp
    ${FIRMWARE}/common/receiver/panel.cpp
    ${FIRMWARE}/common/receiver/receiver.cpp
    ${FIRMWARE}/common/receiver/receiver_device.cpp
    ${FIRMWARE}/common/receiver/receiver_flash.cpp
    ${FIRMWARE}/common/receiver/receiver_radio.cpp
    ${FIRMWARE}/common/receiver/scan_by_hand.cpp
    ${FIRMWARE}/common/receiver/screen.cpp
    ${FIRMWARE}/common/receiver/screen_painter.cpp
    ${FIRMWARE}/common/receiver/site_files.cpp
    ${FIRMWARE}/common/receiver/usb_disk_by_hand.cpp
    ${FIRMWARE}/common/receiver/walk_by_hand.cpp
    ${FIRMWARE}/common/recording.cpp
    ${FIRMWARE}/common/route.cpp
    ${FIRMWARE}/common/scan.cpp
    ${FIRMWARE}/common/scan_files.cpp
    ${FIRMWARE}/common/serial_files.cpp
    ${FIRMWARE}/common/station.cpp
    ${FIRMWARE}/common/station_device.cpp
    ${FIRMWARE}/common/station_files.cpp
    ${FIRMWARE}/common/station_radio.cpp
    ${FIRMWARE}/common/store.cpp
    ${FIRMWARE}/common/text.cpp
    ${FIRMWARE}/common/trial_text.cpp
    ${FIRMWARE}/common/usb_disk.cpp
    ${FIRMWARE}/common/usb_events.cpp
    ${FIRMWARE}/common/walk.cpp
    ${FIRMWARE}/common/walk_files.cpp
    ${FIRMWARE}/bringup/buttons_trial/buttons_trial.cpp
    ${FIRMWARE}/bringup/radio_trial/radio_trial.cpp
    ${FIRMWARE}/bringup/screen_trial/screen_trial.cpp)
target_include_directories(fwhost PRIVATE ${FIRMWARE}/common ${FIRMWARE}/bringup)
target_compile_options(fwhost PRIVATE -Wall -Wextra)
# The chip has no hardware for double.
set_source_files_properties(${FIRMWARE}/common/live_position.cpp ${FIRMWARE}/common/random_numbers.cpp
    PROPERTIES COMPILE_OPTIONS -Werror=double-promotion)
target_link_libraries(fwhost PRIVATE littlefs fatfs gfx radio)

# Random use of the store, see test_histories.py.
add_executable(store_histories
    store_histories.cpp
    simulated_flash.cpp
    ${FIRMWARE}/common/littlefs_files.cpp
    ${FIRMWARE}/common/store.cpp)
target_include_directories(store_histories PRIVATE ${FIRMWARE}/common)
target_compile_options(store_histories PRIVATE -Wall -Wextra)
target_link_libraries(store_histories PRIVATE littlefs fatfs)

# The start of the flash as on the board, see test_store.py.
add_executable(flash_start
    flash_start.cpp
    simulated_flash.cpp
    ${FIRMWARE}/common/board/flash_files.cpp
    ${FIRMWARE}/common/littlefs_files.cpp)
target_include_directories(flash_start PRIVATE ${FIRMWARE}/common esp-idf)
target_compile_options(flash_start PRIVATE -Wall -Wextra)
target_link_libraries(flash_start PRIVATE littlefs)
