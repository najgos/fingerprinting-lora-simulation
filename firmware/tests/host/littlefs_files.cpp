#include "littlefs_files.h"

namespace {

Status status_of(int result) {
    if (result >= 0) return Status::ok;
    if (result == LFS_ERR_NOENT) return Status::not_found;
    if (result == LFS_ERR_NOSPC) return Status::no_space;
    return Status::failed;
}

SimulatedFlash& flash_of(const lfs_config* config) {
    return *static_cast<SimulatedFlash*>(config->context);
}

class LittlefsFile : public OpenFile {
public:
    LittlefsFile(lfs_t& lfs, std::multiset<std::string>& all_open) : lfs_(lfs), all_open_(all_open) {}
    ~LittlefsFile() override {
        if (!open_) return;
        lfs_file_close(&lfs_, &file_);
        all_open_.erase(all_open_.find(name_));
    }
    LittlefsFile(const LittlefsFile&) = delete;
    LittlefsFile& operator=(const LittlefsFile&) = delete;

    Status open(const std::string& name, int flags) {
        const int result = lfs_file_open(&lfs_, &file_, name.c_str(), flags);
        open_ = result == 0;
        if (open_) name_ = *all_open_.insert(name);
        return status_of(result);
    }
    int32_t read(void* data, uint32_t size) override { return lfs_file_read(&lfs_, &file_, data, size); }
    Status seek(uint32_t position) override {
        return status_of(lfs_file_seek(&lfs_, &file_, position, LFS_SEEK_SET));
    }
    Status write(const void* data, uint32_t size) override {
        return status_of(lfs_file_write(&lfs_, &file_, data, size));
    }
    Status sync() override { return status_of(lfs_file_sync(&lfs_, &file_)); }

private:
    lfs_t& lfs_;
    std::multiset<std::string>& all_open_;
    std::string name_;
    lfs_file_t file_{};
    bool open_ = false;
};

}  // namespace

LittlefsFiles::LittlefsFiles(SimulatedFlash& flash) {
    config_.context = &flash;
    config_.read = [](const lfs_config* c, lfs_block_t block, lfs_off_t offset, void* data, lfs_size_t size) {
        flash_of(c).read(block * c->block_size + offset, data, size);
        return 0;
    };
    config_.prog = [](const lfs_config* c, lfs_block_t block, lfs_off_t offset, const void* data, lfs_size_t size) {
        flash_of(c).program(block * c->block_size + offset, data, size);
        return 0;
    };
    config_.erase = [](const lfs_config* c, lfs_block_t block) {
        flash_of(c).erase(block * c->block_size);
        return 0;
    };
    config_.sync = [](const lfs_config*) { return 0; };
    // The values of the ESP32-S3 in the Arduino core 3.3.13 (sdkconfig, CONFIG_LITTLEFS_...).
    config_.read_size = 128;
    config_.prog_size = 128;
    config_.cache_size = 512;
    config_.lookahead_size = 128;
    config_.block_cycles = 512;
    config_.block_size = BLOCK_BYTES;
    config_.block_count = flash.size() / BLOCK_BYTES;
}

LittlefsFiles::~LittlefsFiles() {
    if (mounted_) lfs_unmount(&lfs_);
}

Status LittlefsFiles::format() {
    return status_of(lfs_format(&lfs_, &config_));
}

Status LittlefsFiles::mount() {
    const Status status = status_of(lfs_mount(&lfs_, &config_));
    mounted_ = status == Status::ok;
    return status;
}

Status LittlefsFiles::list(std::vector<FileInfo>& found) {
    found.clear();
    lfs_dir_t folder;
    int result = lfs_dir_open(&lfs_, &folder, "/");
    if (result < 0) return status_of(result);
    lfs_info info;
    while ((result = lfs_dir_read(&lfs_, &folder, &info)) > 0) {
        if (info.type == LFS_TYPE_REG) found.push_back({info.name, info.size});
    }
    lfs_dir_close(&lfs_, &folder);
    return status_of(result);
}

Status LittlefsFiles::open(const std::string& name, OpenMode mode, std::unique_ptr<OpenFile>& file) {
    const int flags = mode == OpenMode::read     ? LFS_O_RDONLY
                      : mode == OpenMode::append ? LFS_O_WRONLY | LFS_O_CREAT | LFS_O_APPEND
                                                 : LFS_O_WRONLY | LFS_O_CREAT | LFS_O_TRUNC;
    auto opened = std::make_unique<LittlefsFile>(lfs_, open_);
    const Status status = opened->open(name, flags);
    if (status == Status::ok) file = std::move(opened);
    return status;
}

// The board refuses to rename, replace and remove open files (EBUSY of esp_littlefs), littlefs itself does not.
Status LittlefsFiles::rename(const std::string& from, const std::string& to) {
    if (open_.count(from) + open_.count(to) > 0) return Status::failed;
    return status_of(lfs_rename(&lfs_, from.c_str(), to.c_str()));
}

Status LittlefsFiles::remove(const std::string& name) {
    if (open_.count(name) > 0) return Status::failed;
    lfs_info info;  // the board looks for the file first, and calls `lfs_remove` only when there is one
    const int found = lfs_stat(&lfs_, name.c_str(), &info);
    if (found < 0) return status_of(found);
    return status_of(lfs_remove(&lfs_, name.c_str()));
}

Status LittlefsFiles::free_blocks(uint32_t& blocks) {
    const lfs_ssize_t used = lfs_fs_size(&lfs_);
    const uint32_t all = config_.block_count;
    blocks = used >= 0 && static_cast<uint32_t>(used) < all ? all - used : 0;  // blocks may be counted twice
    return status_of(used);
}
