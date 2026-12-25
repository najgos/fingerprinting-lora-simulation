// The files of a device: recordings, plan, routes and map. Names are compared without regard to case, with the table of
// FatFs, so that two files never have the same name on the USB disk. Names that begin with a dot are internal: they are
// never shown and are refused, so nothing from outside reaches those files. The firmware uses the calls for internal
// files.
#pragma once

#include "file_system.h"

class Store;

bool is_possible_name(const std::string& name);  // of a file of the user: Windows must be able to show it
bool same_name(const std::string& a, const std::string& b);

// A file is a recording if its name or its first bytes say so.
bool is_recording_name(const std::string& name);
bool is_recording_start(const void* data, uint32_t size);

// Writes one file. After an error nothing more is written, and every further call returns that error.
class Writer {
public:
    ~Writer();  // what was not committed may be lost
    Writer(const Writer&) = delete;
    Writer& operator=(const Writer&) = delete;

    Status write(const void* data, uint32_t size);

    // When it returns ok, everything written so far survives a power cut. An appended file can be committed again and
    // again. A replaced file is complete with it: only now the new content takes the place of the old one.
    Status commit();

    // For a recording that is not empty, before its room is calculated: from now on only its content takes free
    // blocks, as long as no other file is written.
    Status prepare_room();

private:
    friend class Store;
    Writer(Store& store, std::unique_ptr<OpenFile> file, std::string replaces);
    void drop();  // a replacement that is not committed

    Store& store_;
    std::unique_ptr<OpenFile> file_;
    std::string replaces_;  // the file whose place the temporary one takes, empty when appending
    Status status_ = Status::ok;
};

class Store {
public:
    explicit Store(FileSystem& files);  // cleans up after a power cut; an error shows in the next call

    Status list(std::vector<FileInfo>& found);
    Status open(const std::string& name, std::unique_ptr<OpenFile>& file);

    // At any time there may be one writer that appends, beside it one that replaces another file. A second replacement
    // fails.
    Status append(const std::string& name, std::unique_ptr<Writer>& writer);
    Status replace(const std::string& name, std::unique_ptr<Writer>& writer);

    // Files of the firmware itself, e.g. the marks of skipped measurements. The name begins with a dot.
    Status open_internal(const std::string& name, std::unique_ptr<OpenFile>& file);
    Status replace_internal(const std::string& name, std::unique_ptr<Writer>& writer);
    Status remove_internal(const std::string& name);

    // Gives up a replacement that is under way, for one who needs the place of the writer: what it has written is gone,
    // the old file stays, and its writer returns Status::failed from now on.
    void drop_replacement();

    Status rename(const std::string& from, const std::string& to);  // replaces an existing `to` at once
    Status remove(const std::string& name);

    // Whether the file is a recording, by its name or its first line. Only the user may delete one, and nothing from
    // outside may change it.
    Status is_recording(const std::string& name, bool& answer);

    // Blocks for new files, below 0 when a part of the reserve is used. A file takes a little more than its size.
    Status free_blocks(int32_t& blocks);

    // The folder takes the blocks now that it would take one day because of what is in it.
    Status arrange_folder() { return files_.arrange_folder(); }

    // Counts how often a file was replaced, renamed or removed. While it stays the same, files have only grown.
    uint32_t changes() const { return changes_; }

private:
    friend class Writer;
    Status find(const std::string& name, std::string& stored);
    Status find_or_new(const std::string& name, std::string& stored);
    Status start_replacement(const std::string& stored, std::unique_ptr<Writer>& writer);
    Status check_reserve();
    Status move(const std::string& from, const std::string& to);
    bool has_name(const std::string& name) const;
    void add_name(const std::string& name);
    void remove_name(const std::string& name);

    FileSystem& files_;
    // The names in the flash without the internal ones: listing the folder for every file would be slow.
    std::vector<std::string> names_;
    bool names_known_ = false;
    Writer* replacing_ = nullptr;  // the one that has the temporary file
    uint32_t changes_ = 0;
};

// The result is why the file cannot be opened, in words for the user, or empty.
std::string open_to_read(Store& store, const std::string& name, std::unique_ptr<OpenFile>& file);
