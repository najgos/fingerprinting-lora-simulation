#include "board/flash_files.h"

#include <LittleFS.h>
#include <dirent.h>
#include <esp_littlefs.h>
#include <esp_partition.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include <cerrno>
#include <cstring>

namespace {

const char LABEL[] = "files";
const char FOLDER[] = "/files";
constexpr uint8_t OPEN_FILES = 10;  // not used by littlefs

std::string path_of(const std::string& name) {
    return std::string(FOLDER) + "/" + name;
}

Status status_of(int result) {
    if (result >= 0) return Status::ok;
    if (errno == ENOENT) return Status::not_found;
    if (errno == ENOSPC) return Status::no_space;
    return Status::failed;
}

class PosixFile : public OpenFile {
public:
    explicit PosixFile(int number) : number_(number) {}
    ~PosixFile() override { ::close(number_); }
    PosixFile(const PosixFile&) = delete;
    PosixFile& operator=(const PosixFile&) = delete;

    int32_t read(void* data, uint32_t size) override { return ::read(number_, data, size); }
    Status seek(uint32_t position) override { return status_of(::lseek(number_, position, SEEK_SET)); }
    Status write(const void* data, uint32_t size) override {
        const ssize_t written = ::write(number_, data, size);
        if (written < 0) return status_of(written);
        return static_cast<uint32_t>(written) == size ? Status::ok : Status::failed;
    }
    Status sync() override { return status_of(::fsync(number_)); }

private:
    int number_;
};

// Every littlefs begins with this word in one of its first two blocks (SPEC.md of littlefs, "superblock").
bool has_littlefs(const esp_partition_t* partition) {
    for (uint32_t block = 0; block < 2; block++) {
        char word[8];
        if (esp_partition_read(partition, block * BLOCK_BYTES + 8, word, sizeof word) != ESP_OK) return true;
        if (std::memcmp(word, "littlefs", sizeof word) == 0) return true;
    }
    return false;
}

}  // namespace

FlashFiles::Start FlashFiles::start() {
    const esp_partition_t* partition =
        esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_ANY, LABEL);
    if (partition == nullptr) return Start::no_partition;
    size_ = partition->size;
    if (LittleFS.begin(false, FOLDER, OPEN_FILES, LABEL)) return Start::ok;
    // Never format on its own what could be recordings.
    if (has_littlefs(partition)) return Start::unreadable;
    return format() ? Start::formatted : Start::failed;
}

bool FlashFiles::format() {
    return LittleFS.format() && LittleFS.begin(false, FOLDER, OPEN_FILES, LABEL);
}

Status FlashFiles::list(std::vector<FileInfo>& found) {
    found.clear();
    DIR* folder = ::opendir(FOLDER);
    if (folder == nullptr) return Status::failed;
    Status status = Status::ok;
    errno = 0;  // `readdir` gives nullptr at the end and after an error
    while (const dirent* entry = ::readdir(folder)) {
        if (entry->d_type == DT_REG) {
            struct stat info;
            const std::string name = entry->d_name;
            if (::stat(path_of(name).c_str(), &info) != 0) break;
            found.push_back({name, static_cast<uint32_t>(info.st_size)});
        }
        errno = 0;
    }
    if (errno != 0) status = Status::failed;
    ::closedir(folder);
    return status;
}

Status FlashFiles::open(const std::string& name, OpenMode mode, std::unique_ptr<OpenFile>& file) {
    const int flags = mode == OpenMode::read     ? O_RDONLY
                      : mode == OpenMode::append ? O_WRONLY | O_CREAT | O_APPEND
                                                 : O_WRONLY | O_CREAT | O_TRUNC;
    const int number = ::open(path_of(name).c_str(), flags, 0666);
    if (number >= 0) file = std::make_unique<PosixFile>(number);
    return status_of(number);
}

Status FlashFiles::rename(const std::string& from, const std::string& to) {
    return status_of(::rename(path_of(from).c_str(), path_of(to).c_str()));
}

Status FlashFiles::remove(const std::string& name) {
    return status_of(::unlink(path_of(name).c_str()));
}

Status FlashFiles::free_blocks(uint32_t& blocks) {
    size_t total = 0, used = 0;
    if (esp_littlefs_info(LABEL, &total, &used) != ESP_OK) return Status::failed;
    blocks = used < total ? (total - used) / BLOCK_BYTES : 0;  // blocks may be counted twice
    return Status::ok;
}
