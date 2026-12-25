// What the store needs from the file system below it, which is littlefs (littlefs_files.h).
#pragma once

#include <cstdint>
#include <memory>
#include <string>
#include <vector>

#include "flash.h"

// `interrupted`: the computer has not finished copying to the USB disk.
enum class Status { ok, not_found, no_space, bad_name, damaged_disk, interrupted, failed };

// Why a file is refused when reading it fails, in words for the user.
constexpr const char* UNREADABLE = "the flash could not be read";

enum class OpenMode { read, append, create };  // append creates a missing file, create empties an existing one

constexpr uint32_t SMALL_FILE_BYTES = 512;  // up to this size a file has no block of its own, it lies in the folder

struct FileInfo {
    std::string name;
    uint32_t size;
};

// Closed by its destructor.
class OpenFile {
public:
    virtual ~OpenFile() = default;
    virtual int32_t read(void* data, uint32_t size) = 0;  // number of bytes, 0 at the end, below 0 after an error
    virtual Status seek(uint32_t position) = 0;  // where the next `read` begins; behind the end it reads nothing
    virtual Status write(const void* data, uint32_t size) = 0;
    virtual Status sync() = 0;  // when it returns ok, everything written so far survives a power cut
    virtual Status leave_folder() = 0;  // a file that is not empty, opened to append: it has blocks of its own then
};

// Files in one folder, with their exact names. The folder has blocks too, and the content of small files is in them.
// A power cut leaves each operation done or not done, never half done.
// An open file cannot be renamed, replaced or removed: close it first.
class FileSystem {
public:
    virtual ~FileSystem() = default;
    virtual Status list(std::vector<FileInfo>& found) = 0;
    virtual Status open(const std::string& name, OpenMode mode, std::unique_ptr<OpenFile>& file) = 0;
    virtual Status rename(const std::string& from, const std::string& to) = 0;  // replaces an existing `to` at once
    virtual Status remove(const std::string& name) = 0;
    virtual Status free_blocks(uint32_t& blocks) = 0;  // of BLOCK_BYTES each

    // The folder takes the blocks now that it would take one day because of what is in it. Afterwards it only grows
    // with new names and with files in it that get longer.
    virtual Status arrange_folder() = 0;
};
