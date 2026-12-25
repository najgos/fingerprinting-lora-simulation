# littlefs 2.11.3 with one change

`lfs.c`, `lfs.h`, `lfs_util.c` and `lfs_util.h` are those of [littlefs](https://github.com/littlefs-project/littlefs) at commit `6cb4e86540eca0d9ba62500a298385c9d863c8be` (v2.11.3), licence BSD-3-Clause, see `LICENSE.md`. The board and the tests compile them; the copy inside the Arduino core is not used. What is stored in the flash has not changed.

The change is in `lfs_alloc_scan` in `lfs.c`, marked with `CHANGED`. It is about a file that is renamed from one part of the folder to another (from one pair of blocks to another). littlefs first writes the new name, with a note that the old one is no longer valid, and then removes the old one. As long as the note is there, the file that follows the old name is hidden: issue [1227](https://github.com/littlefs-project/littlefs/issues/1227), here since v2.9.1. When the pair is divided while the old name is removed, littlefs may have to search for free blocks, always for the first ones after it was started. Then the blocks of the hidden file counted as free and were **overwritten**. The issue does not tell of this damage.

Now the search goes by what is stored, without regard to the note: the blocks of every name in the folder count as used. This holds also for the renamed file itself, which was left out of the search while the pair with its new name was divided, before the new name was complete. The pull requests [1232](https://github.com/littlefs-project/littlefs/pull/1232) and [1233](https://github.com/littlefs-project/littlefs/pull/1233), open in December 2026, repair only the hiding of the next file.

`firmware/tests/test_histories.py` fails without the change. A newer littlefs may take this place only with it, or with one that does the same.
