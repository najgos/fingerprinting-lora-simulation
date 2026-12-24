// The files in the flash of the board: littlefs of the Arduino core, through its POSIX calls. Its classes `File` and
// `FS` hide errors.
#pragma once

#include "file_system.h"

class FlashFiles : public FileSystem {
public:
    enum class Start {
        ok,
        formatted,     // ok too: the partition was new, or held something else
        no_partition,  // there is no partition "files": another partition table is in the flash
        unreadable,    // there are files, but littlefs cannot read them. Only `format` helps, and it deletes them
        failed,        // the flash itself does not work
    };
    Start start();
    bool format();  // deletes all files; after Start::unreadable

    uint32_t size() const { return size_; }  // of the partition, in bytes

    Status list(std::vector<FileInfo>& found) override;
    Status open(const std::string& name, OpenMode mode, std::unique_ptr<OpenFile>& file) override;
    Status rename(const std::string& from, const std::string& to) override;
    Status remove(const std::string& name) override;
    Status free_blocks(uint32_t& blocks) override;

private:
    uint32_t size_ = 0;
};
