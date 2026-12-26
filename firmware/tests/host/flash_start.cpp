// flash_start FLASH GOOD: what a board does with this content of its partition `files` when it is switched on. The
// flash works for GOOD operations, reading ones too, and fails in every one after them. Prints the answer of
// FlashFiles::start, how many operations have written or erased, and whether the files can be listed then. The file
// FLASH is not changed.
#include <cstdlib>
#include <iostream>

#include "board/flash_files.h"
#include "board/watchdog.h"
#include "simulated_flash.h"

namespace {

SimulatedFlash* flash;
esp_partition_t partition;
uint32_t good;

// Whether the next operation works.
bool works() {
    if (good == 0) return false;
    good--;
    return true;
}

}  // namespace

const esp_partition_t* esp_partition_find_first(esp_partition_type_t, esp_partition_subtype_t, const char*) {
    return &partition;
}

esp_err_t esp_partition_read(const esp_partition_t*, size_t offset, void* data, size_t size) {
    return works() && flash->read(offset, data, size) ? ESP_OK : ESP_FAIL;
}

esp_err_t esp_partition_write(const esp_partition_t*, size_t offset, const void* data, size_t size) {
    return works() && flash->program(offset, data, size) ? ESP_OK : ESP_FAIL;
}

esp_err_t esp_partition_erase_range(const esp_partition_t*, size_t offset, size_t) {
    return works() && flash->erase(offset) ? ESP_OK : ESP_FAIL;
}

void still_alive() {}

int main(int count, char** values) {
    if (count != 3) return 2;
    SimulatedFlash simulated(values[1], 0);
    if (!simulated.load()) return 2;
    flash = &simulated;
    partition.size = simulated.size();
    good = std::strtoul(values[2], nullptr, 10);
    const char* const words[] = {"ok", "formatted", "no_partition", "unreadable", "failed"};
    Partition found;
    FlashFiles files(found, found);
    std::cout << words[static_cast<int>(files.start())] << " " << simulated.operations();
    good = 1000;
    std::vector<FileInfo> names;
    std::cout << (files.list(names) == Status::ok ? " listed\n" : " refused\n");
}
