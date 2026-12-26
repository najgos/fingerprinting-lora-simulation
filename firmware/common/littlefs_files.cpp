#include "littlefs_files.h"

namespace {

Status status_of(int result) {
    if (result >= 0) return Status::ok;
    if (result == LFS_ERR_NOENT) return Status::not_found;
    if (result == LFS_ERR_NOSPC) return Status::no_space;
    return Status::failed;
}

Flash& flash_of(const lfs_config* config) {
    return *static_cast<Flash*>(config->context);
}

int result_of(bool good) {
    return good ? LFS_ERR_OK : LFS_ERR_IO;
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
    Status leave_folder() override {
        // A write lets the file go when it is longer than `inline_max`.
        const lfs_size_t longest = lfs_.inline_max;
        lfs_.inline_max = 0;
        const Status status = write("", 0);
        lfs_.inline_max = longest;
        return status == Status::ok ? sync() : status;
    }

private:
    lfs_t& lfs_;
    std::multiset<std::string>& all_open_;
    std::string name_;
    lfs_file_t file_{};
    bool open_ = false;
};

}  // namespace

lfs_config littlefs_config(Flash& flash, uint32_t lookahead_bytes) {
    lfs_config config{};
    config.context = &flash;
    config.read = [](const lfs_config* c, lfs_block_t block, lfs_off_t offset, void* data, lfs_size_t size) {
        return result_of(flash_of(c).read(block * c->block_size + offset, data, size));
    };
    config.prog = [](const lfs_config* c, lfs_block_t block, lfs_off_t offset, const void* data, lfs_size_t size) {
        return result_of(flash_of(c).program(block * c->block_size + offset, data, size));
    };
    config.erase = [](const lfs_config* c, lfs_block_t block) {
        return result_of(flash_of(c).erase(block * c->block_size));
    };
    config.sync = [](const lfs_config*) { return 0; };
    // The values of the Arduino core 3.3.13 for the ESP32-S3, with which the first flashes were written.
    config.read_size = 128;
    config.prog_size = 128;
    config.cache_size = SMALL_FILE_BYTES;  // littlefs takes it for the largest file in the folder
    config.lookahead_size = lookahead_bytes;
    config.block_cycles = 512;
    config.compact_thresh = BLOCK_BYTES / 2;  // for `arrange_folder`
    config.block_size = BLOCK_BYTES;
    config.block_count = flash.size() / BLOCK_BYTES;
    return config;
}

void LittlefsFiles::unmount() {
    if (mounted_) lfs_unmount(&lfs_);
    mounted_ = false;
}

Status LittlefsFiles::format() {
    unmount();
    config_ = littlefs_config(flash_, lookahead_bytes_);
    return status_of(lfs_format(&lfs_, &config_));
}

Status LittlefsFiles::mount() {
    unmount();
    config_ = littlefs_config(flash_, lookahead_bytes_);
    const Status status = status_of(lfs_mount(&lfs_, &config_));
    mounted_ = status == Status::ok;
    // Finishes a rename that a power cut has interrupted: until then littlefs hides another file (its issue 1227).
    // After an error in this the next calls report it.
    if (mounted_) lfs_fs_mkconsistent(&lfs_);
    return status;
}

Status LittlefsFiles::list(std::vector<FileInfo>& found) {
    found.clear();
    if (!mounted_) return Status::failed;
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
    if (!mounted_) return Status::failed;
    const int flags = mode == OpenMode::read     ? LFS_O_RDONLY
                      : mode == OpenMode::append ? LFS_O_WRONLY | LFS_O_CREAT | LFS_O_APPEND
                                                 : LFS_O_WRONLY | LFS_O_CREAT | LFS_O_TRUNC;
    auto opened = std::make_unique<LittlefsFile>(lfs_, open_);
    const Status status = opened->open(name, flags);
    if (status == Status::ok) file = std::move(opened);
    return status;
}

// littlefs itself does not refuse this for open files.
Status LittlefsFiles::rename(const std::string& from, const std::string& to) {
    if (!mounted_ || open_.count(from) + open_.count(to) > 0) return Status::failed;
    return status_of(lfs_rename(&lfs_, from.c_str(), to.c_str()));
}

Status LittlefsFiles::remove(const std::string& name) {
    if (!mounted_ || open_.count(name) > 0) return Status::failed;
    return status_of(lfs_remove(&lfs_, name.c_str()));
}

Status LittlefsFiles::free_blocks(uint32_t& blocks) {
    if (!mounted_) return Status::failed;
    const lfs_ssize_t used = lfs_fs_size(&lfs_);
    const uint32_t all = config_.block_count;
    blocks = used >= 0 && static_cast<uint32_t>(used) < all ? all - used : 0;  // blocks may be counted twice
    return status_of(used);
}

// littlefs writes a pair of blocks of the folder anew when it is full, and divides it if more than half a block is
// still valid. `lfs_fs_gc` does it now, with every pair of which more than half a block is written.
Status LittlefsFiles::arrange_folder() {
    if (!mounted_) return Status::failed;
    return status_of(lfs_fs_gc(&lfs_));
}
