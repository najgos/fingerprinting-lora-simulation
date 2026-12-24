// The files of a device: recordings, plan, routes and map. Names are compared without regard to case (A to Z), as
// Windows does. Names that begin with a dot are internal: they are never shown and cannot be used from outside.
#pragma once

#include "file_system.h"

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

private:
    friend class Store;
    Writer(FileSystem& files, std::unique_ptr<OpenFile> file, std::string replaces);

    FileSystem& files_;
    std::unique_ptr<OpenFile> file_;
    std::string replaces_;  // the file whose place the temporary one takes, empty when appending
    Status status_ = Status::ok;
};

class Store {
public:
    explicit Store(FileSystem& files) : files_(files) {}

    Status list(std::vector<FileInfo>& found);
    Status open(const std::string& name, std::unique_ptr<OpenFile>& file);

    // Only one writer at a time.
    Status append(const std::string& name, std::unique_ptr<Writer>& writer);
    Status replace(const std::string& name, std::unique_ptr<Writer>& writer);

    // Space for new files. A file takes whole blocks, and a little more than its size.
    Status free_bytes(uint32_t& bytes);

private:
    Status find(const std::string& name, std::string& stored);
    Status prepare_writing(const std::string& name, std::string& stored);

    FileSystem& files_;
};
