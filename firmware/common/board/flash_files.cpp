#include "board/flash_files.h"

#include <cstring>

bool Partition::find(const char* label) {
    partition_ = esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_ANY, label);
    return partition_ != nullptr;
}

bool Partition::check(esp_err_t error) {
    has_failed_ = has_failed_ || error != ESP_OK;
    return !has_failed_;
}

bool Partition::read(uint32_t address, void* data, uint32_t size) {
    return !has_failed_ && check(esp_partition_read(partition_, address, data, size));
}

bool Partition::program(uint32_t address, const void* data, uint32_t size) {
    return !has_failed_ && check(esp_partition_write(partition_, address, data, size));
}

bool Partition::erase(uint32_t address) {
    return !has_failed_ && check(esp_partition_erase_range(partition_, address, BLOCK_BYTES));
}

FlashFiles::Start FlashFiles::start() {
    if (!find("files")) return Start::no_partition;
    if (mount() == Status::ok) return Start::ok;
    // Never format on its own what could be recordings, and never advise it when the files may be good.
    const bool has_files = has_littlefs();
    if (has_failed()) return Start::failed;
    if (has_files) return Start::unreadable;
    return format() ? Start::formatted : Start::failed;
}

bool FlashFiles::format() {
    return LittlefsFiles::format() == Status::ok && mount() == Status::ok;
}

// Every littlefs begins with this word in one of its first two blocks (SPEC.md of littlefs, "superblock").
bool FlashFiles::has_littlefs() {
    for (uint32_t block = 0; block < 2; block++) {
        char word[8];
        if (!read(block * BLOCK_BYTES + 8, word, sizeof word)) return true;
        if (std::memcmp(word, "littlefs", sizeof word) == 0) return true;
    }
    return false;
}
