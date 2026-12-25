// The files in the flash of the board, in the partition `files`.
#pragma once

#include <esp_partition.h>

#include "littlefs_files.h"

class Partition : public Flash {
public:
    bool find(const char* label);  // to be called first; false when there is none

    uint32_t size() const override { return partition_->size; }
    bool read(uint32_t address, void* data, uint32_t size) override;
    bool program(uint32_t address, const void* data, uint32_t size) override;
    bool erase(uint32_t address) override;
    bool has_failed() const { return has_failed_; }  // since the start

private:
    bool check(esp_err_t error);

    const esp_partition_t* partition_ = nullptr;
    bool has_failed_ = false;
};

// All calls come from one task: nothing here has a lock.
class FlashFiles : private Partition, public LittlefsFiles {
public:
    FlashFiles() : LittlefsFiles(static_cast<Partition&>(*this)) {}

    enum class Start {
        ok,
        formatted,     // ok too: the partition was new, or held something else
        no_partition,  // there is no partition "files": another partition table is in the flash
        unreadable,    // there are files, but littlefs cannot read them. Only `format` helps, and it deletes them
        failed,        // the flash itself does not work: it could not be read or written
    };
    Start start();
    bool format();  // deletes all files; after Start::unreadable

    using Partition::size;  // in bytes

private:
    bool has_littlefs();
};
