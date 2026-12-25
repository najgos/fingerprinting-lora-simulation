// A file on the computer, for the code that reads files of the flash.
#pragma once

#include <fstream>
#include <string>

#include "file_system.h"

class LocalFile : public OpenFile {
public:
    explicit LocalFile(const std::string& path) : file_(path, std::ios::binary) {}
    bool is_open() const { return file_.is_open(); }
    int32_t read(void* data, uint32_t size) override {
        file_.read(static_cast<char*>(data), size);
        return file_.bad() ? -1 : static_cast<int32_t>(file_.gcount());
    }
    Status seek(uint32_t position) override {
        file_.clear();
        return file_.seekg(position) ? Status::ok : Status::failed;
    }
    Status write(const void*, uint32_t) override { return Status::failed; }
    Status sync() override { return Status::failed; }
    Status leave_folder() override { return Status::failed; }

private:
    std::ifstream file_;
};
