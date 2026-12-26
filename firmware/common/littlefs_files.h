// The files in a flash: littlefs, with the version in the folder `littlefs`.
#pragma once

#include <set>

#include "file_system.h"
#include "flash.h"
#include "littlefs/lfs.h"

// `lookahead_bytes`: free blocks are searched in parts of 8 times as many blocks. Smaller parts are for tests: more
// searches, so rare cases become frequent ones.
constexpr uint32_t LOOKAHEAD_BYTES = 128;
lfs_config littlefs_config(Flash& flash, uint32_t lookahead_bytes = LOOKAHEAD_BYTES);

// While nothing is mounted every call returns Status::failed.
class LittlefsFiles : public FileSystem {
public:
    // The flash is used from `format` or `mount` on.
    explicit LittlefsFiles(Flash& flash, uint32_t lookahead_bytes = LOOKAHEAD_BYTES)
        : flash_(flash), lookahead_bytes_(lookahead_bytes) {}
    ~LittlefsFiles() override { unmount(); }
    LittlefsFiles(const LittlefsFiles&) = delete;
    LittlefsFiles& operator=(const LittlefsFiles&) = delete;

    Status format();  // deletes all files; then `mount`
    Status mount();

    Status list(std::vector<FileInfo>& found) override;
    Status open(const std::string& name, OpenMode mode, std::unique_ptr<OpenFile>& file) override;
    Status rename(const std::string& from, const std::string& to) override;
    Status remove(const std::string& name) override;
    Status free_blocks(uint32_t& blocks) override;
    Status arrange_folder() override;

private:
    void unmount();

    Flash& flash_;
    uint32_t lookahead_bytes_;
    lfs_config config_{};
    lfs_t lfs_{};
    std::multiset<std::string> open_;  // the names of the open files
    bool mounted_ = false;
};
