// littlefs on the simulated flash, with the version and the settings of the Arduino core.
#pragma once

#include <set>

#include "file_system.h"
#include "lfs.h"
#include "simulated_flash.h"

class LittlefsFiles : public FileSystem {
public:
    explicit LittlefsFiles(SimulatedFlash& flash);
    ~LittlefsFiles() override;
    LittlefsFiles(const LittlefsFiles&) = delete;
    LittlefsFiles& operator=(const LittlefsFiles&) = delete;

    Status format();
    Status mount();

    Status list(std::vector<FileInfo>& found) override;
    Status open(const std::string& name, OpenMode mode, std::unique_ptr<OpenFile>& file) override;
    Status rename(const std::string& from, const std::string& to) override;
    Status remove(const std::string& name) override;
    Status free_blocks(uint32_t& blocks) override;

private:
    lfs_config config_{};
    lfs_t lfs_{};
    std::multiset<std::string> open_;  // the names of the open files
    bool mounted_ = false;
};
