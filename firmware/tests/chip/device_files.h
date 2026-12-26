// What the played world has to know from the files in the flash. They are read before the device begins: after that the
// flash belongs to it alone.
#pragma once

#include "board/flash_files.h"
#include "board/tasks.h"
#include "map.h"
#include "route.h"
#include "station_files.h"
#include "store.h"

// Stops everything for ever, with this in the log.
[[noreturn]] inline void give_up(const std::string& reason) {
    while (!write_line(("gives up: " + reason).substr(0, 124).c_str())) vTaskDelay(1);
    for (;;) vTaskDelay(1000);
}

inline void say(const std::string& line) {
    while (!write_line(line.c_str())) vTaskDelay(1);
}

class DeviceFiles {
public:
    DeviceFiles() {
        if (files_.start() != FlashFiles::Start::ok) give_up("there are no files in the flash");
        store_.emplace(files_);
    }

    Store& store() { return *store_; }

    // `read`: gives the reason why the file is refused, or nothing.
    template <typename Read>
    void read(const char* name, const Read& read) {
        std::unique_ptr<OpenFile> file;
        std::string problem = open_to_read(*store_, name, file);
        if (problem.empty()) problem = read(*file);
        if (!problem.empty()) give_up(name + (": " + problem));
    }

private:
    Partition partition_;
    FlashFiles files_{partition_, partition_};
    std::optional<Store> store_;
};
