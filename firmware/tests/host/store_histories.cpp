// store_histories SIZE LOOKAHEAD CUTS FIRST COUNT STEPS: uses the store in COUNT random ways, each on a flash of its
// own, and compares all files byte by byte after every step.
//
// LOOKAHEAD: how many bytes littlefs has for the search for free blocks, see littlefs_files.h. CUTS: the power is to
// fail in one of so many steps, 0 for never. FIRST: the number of the first history. The last line says what has
// happened. The first mistake ends the program with `history N, step N: ...` and exit code 1.
#include <algorithm>
#include <cstdlib>
#include <iostream>
#include <map>
#include <optional>
#include <random>
#include <set>

#include "littlefs_files.h"
#include "simulated_flash.h"
#include "store.h"

namespace {

using Bytes = std::vector<uint8_t>;
using Files = std::map<std::string, std::shared_ptr<const Bytes>>;  // with their exact names

struct Counts {
    uint32_t steps = 0, cuts = 0, full = 0, pairs = 0;
};

// The names are spread over the whole order of littlefs, also before `.new`. Only the internal ones begin with a dot.
// The long ones make the folder grow.
std::vector<std::string> make_names() {
    std::vector<std::string> names = {"(2).csv", "-3.txt",       "a.csv",       "map.bin",
                                      "plan.csv", "zz.csv", "station.txt", ".skipped-1", ".skipped-2"};
    for (const char* start : {"#", "Route ", "route-", "scan-00", "walk-00",
                              "a long name, so that the folder has more blocks and divides them more often, ",
                              "the long name of a file at the end, "}) {
        for (int i = 1; i <= 12; i++) names.push_back(start + std::to_string(i) + ".csv");
    }
    return names;
}
const std::string AFTER_NEW = ".next";  // it follows `.new` in the folder, and gets the largest content

class History {
public:
    History(uint32_t size, uint32_t lookahead, uint32_t cuts, uint32_t seed, Counts& counts)
        : flash_("", 0), lookahead_(lookahead), cuts_(cuts), random_(seed), counts_(counts) {
        flash_.create(size);
        LittlefsFiles files(flash_, lookahead_);
        if (files.format() != Status::ok) mistake_ = "format";
        // Few names give many replacements, many a large folder.
        std::shuffle(names_.begin(), names_.end(), random_);
        names_.resize(3 + one_of(names_.size() - 3));
    }

    // The mistake, or empty.
    std::string play(uint32_t steps) {
        const uint32_t blocks = flash_.size() / BLOCK_BYTES;
        // Free blocks to aim at: almost full, half full, almost empty.
        const uint32_t target = one_of(3) == 0 ? blocks : one_of(2) == 0 ? blocks / 2 : 5 + one_of(12);
        power_on(0);
        for (step_ = 0; step_ < steps && mistake_.empty(); step_++) {
            counts_.steps++;
            if (one_of(4) != 0) power_on(0);  // the first allocation after it searches for free blocks
            flash_.power_on(cuts_ > 0 && one_of(cuts_) == 0 ? 1 + one_of(1 << one_of(8)) : 0);
            uint32_t free = 0;
            files_->free_blocks(free);
            do_something(free > target ? (free - target) * (BLOCK_BYTES - 8) : 0);
            if (flash_.is_off()) restart_after_cut();
            else check(stored_, "after the step");
        }
        return mistake_.empty() ? "" : "step " + std::to_string(step_) + ": " + mistake_;
    }

private:
    uint32_t one_of(uint32_t count) { return random_() % count; }

    void power_on(uint32_t cut_at) {
        writer_.reset();
        store_.reset();
        files_.reset();
        flash_.power_on(cut_at);
        files_.emplace(flash_, lookahead_);
        if (files_->mount() != Status::ok && !flash_.is_off()) mistake_ = "mount";
        store_.emplace(*files_);
    }

    void restart_after_cut() {
        counts_.cuts++;
        while (one_of(3) == 0) power_on(1 + one_of(8));  // the power fails again while everything is tidied up
        writer_.reset();
        store_.reset();
        files_.reset();
        flash_.power_on(0);
        if (!is_one_of_two()) return;
        power_on(0);
        check(stored_, "after the restart");
    }

    bool is_one_of_two() {
        const Files found = read_all();
        if (!mistake_.empty()) return false;
        if (found != stored_) {
            const std::string difference = compare(stored_, found);
            if (compare(changed_, found) == "") stored_ = changed_;
            else if (difference != "") mistake_ = doing_ + ", then a power cut: " + difference;
        }
        return mistake_.empty();
    }

    void check(const Files& expected, const std::string& when) {
        const Files found = read_all();
        if (mistake_.empty()) mistake_ = compare(expected, found);
        if (!mistake_.empty()) mistake_ = doing_ + ", " + when + ": " + mistake_;
    }

    static std::string compare(const Files& expected, const Files& found) {
        for (const auto& [name, data] : expected) {
            const auto it = found.find(name);
            if (it == found.end()) return name + " is missing";
            if (*it->second != *data) return name + " has other content";
        }
        return found.size() == expected.size() ? "" : "there is a file too many";
    }

    // With a file system of its own, so everything comes from the flash. No block may belong to two files.
    Files read_all() {
        Files found;
        LittlefsFiles files(flash_, lookahead_);
        std::vector<FileInfo> infos;
        if (files.mount() != Status::ok || files.list(infos) != Status::ok) {
            mistake_ = doing_ + ": the folder cannot be read";
            return found;
        }
        for (const FileInfo& info : infos) {
            std::unique_ptr<OpenFile> file;
            Bytes data(info.size + 1);
            if (files.open(info.name, OpenMode::read, file) != Status::ok ||
                file->read(data.data(), data.size()) != static_cast<int32_t>(info.size)) {
                mistake_ = doing_ + ": " + info.name + " cannot be read";
                return found;
            }
            data.pop_back();
            if (info.name != ".new") found[info.name] = std::make_shared<const Bytes>(std::move(data));
        }
        check_blocks();
        return found;
    }

    void check_blocks() {
        const lfs_config config = littlefs_config(flash_);
        lfs_t lfs;
        std::vector<int> uses(flash_.size() / BLOCK_BYTES, 0);
        lfs_mount(&lfs, &config);
        const auto count = [](void* data, lfs_block_t block) {
            (*static_cast<std::vector<int>*>(data))[block]++;
            return 0;
        };
        const int result = lfs_fs_traverse(&lfs, count, &uses);
        lfs_dir_t folder;
        lfs_info info;
        std::set<std::pair<lfs_block_t, lfs_block_t>> found;
        lfs_dir_open(&lfs, &folder, "/");
        while (lfs_dir_read(&lfs, &folder, &info) > 0) {
            found.insert(std::minmax(folder.m.pair[0], folder.m.pair[1]));
        }
        lfs_dir_close(&lfs, &folder);
        lfs_unmount(&lfs);
        counts_.pairs = std::max<uint32_t>(counts_.pairs, found.size());
        if (result != 0) mistake_ = doing_ + ": the blocks cannot be counted";
        for (size_t block = 0; block < uses.size(); block++) {
            if (uses[block] > 1) mistake_ = doing_ + ": block " + std::to_string(block) + " belongs to two files";
        }
    }

    std::shared_ptr<const Bytes> content(uint32_t room) {
        const uint32_t kind = one_of(10);
        const uint32_t size = room > 0 ? room : kind == 0 ? one_of(30'000) : kind < 4 ? one_of(520) : 300 + one_of(213);
        auto data = std::make_shared<Bytes>(size);
        // The bytes repeat after 1021, a prime number: so no block is like another.
        for (uint32_t i = 0; i < size; i++) (*data)[i] = i < 1021 ? random_() : (*data)[i - 1021];
        return data;
    }

    std::string any_name() { return names_[one_of(names_.size())]; }

    // `room`: a file of this size makes the flash as full as wanted.
    void do_something(uint32_t room) {
        changed_ = stored_;
        const bool fills = room > 0 && (step_ == 0 || one_of(4) == 0);
        const std::string name = fills && (step_ == 0 || one_of(2) == 0) ? AFTER_NEW : any_name(), other = any_name();
        if (writer_ && (name == appended_ || other == appended_)) return append();
        const uint32_t kind = fills ? 0 : one_of(10);
        const bool internal = name[0] == '.';
        Status status;
        if (kind < 4) {
            const auto data = content(fills ? room : 0);
            doing_ = "put " + name + " " + std::to_string(data->size());
            changed_[name] = data;
            std::unique_ptr<Writer> writer;
            status = internal ? store_->replace_internal(name, writer) : store_->replace(name, writer);
            if (status == Status::ok) status = writer->write(data->data(), data->size());
            if (status == Status::ok) status = writer->commit();
        } else if (kind < 7 && stored_.count(name) && !internal && other[0] != '.') {
            doing_ = "rename " + name + " " + other;
            changed_.erase(name);
            changed_[other] = stored_[name];
            status = store_->rename(name, other);
        } else if (kind < 8 && stored_.count(name)) {
            doing_ = "remove " + name;
            changed_.erase(name);
            status = internal ? store_->remove_internal(name) : store_->remove(name);
        } else {
            return append();
        }
        finish(status);
    }

    // One writer appends for many steps, while other files are replaced.
    void append() {
        Status status = Status::ok;
        if (!writer_ || one_of(20) == 0) {
            writer_.reset();
            appended_ = any_name();
            if (appended_[0] == '.') appended_ = "scan-001.csv";
            doing_ = "append to " + appended_;
            if (!changed_.count(appended_)) changed_[appended_] = std::make_shared<const Bytes>();
            status = store_->append(appended_, writer_);
            if (status == Status::ok && one_of(2) == 0) status = writer_->prepare_room();
        } else {
            doing_ = "append more to " + appended_;
            Bytes data = *stored_.at(appended_);
            const size_t before = data.size();
            data.resize(before + 1 + one_of(one_of(3) == 0 ? 9000 : 300));
            for (size_t i = before; i < data.size(); i++) data[i] = random_();
            status = writer_->write(&data[before], data.size() - before);
            if (status == Status::ok) status = writer_->commit();
            changed_[appended_] = std::make_shared<const Bytes>(std::move(data));
        }
        if (status != Status::ok) writer_.reset();
        finish(status);
    }

    void finish(Status status) {
        if (flash_.is_off()) return;
        if (status == Status::ok) {
            stored_ = changed_;
        } else if (status == Status::no_space) {
            counts_.full++;
        } else {
            mistake_ = doing_ + " failed";
        }
    }

    SimulatedFlash flash_;
    const uint32_t lookahead_, cuts_;
    std::mt19937 random_;
    std::vector<std::string> names_ = make_names();
    Counts& counts_;
    std::optional<LittlefsFiles> files_;
    std::optional<Store> store_;
    std::unique_ptr<Writer> writer_;
    std::string appended_;    // the file of the writer
    Files stored_, changed_;  // what must be in the flash; what will be when the step is done
    std::string doing_, mistake_;
    uint32_t step_ = 0;
};

}  // namespace

int main(int count, char** values) {
    if (count != 7) return 2;
    uint32_t numbers[6];
    for (int i = 0; i < 6; i++) numbers[i] = std::strtoul(values[i + 1], nullptr, 10);
    const auto [size, lookahead, cuts, first, histories, steps] = numbers;
    Counts counts;
    for (uint32_t seed = first; seed < first + histories; seed++) {
        const std::string mistake = History(size, lookahead, cuts, seed, counts).play(steps);
        if (mistake.empty()) continue;
        std::cout << "history " << seed << ", " << mistake << "\n";
        return 1;
    }
    std::cout << "steps " << counts.steps << ", power cuts " << counts.cuts << ", without room " << counts.full
              << ", at most " << counts.pairs << " pairs of blocks in the folder\n";
}
