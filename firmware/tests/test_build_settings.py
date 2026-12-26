"""The build for the board: only what is pinned, one image for each program. It runs itself in GitHub Actions."""
import configparser
import json
import re

from conftest import TESTS

FIRMWARE = TESTS.parent


def settings():
    ini = configparser.ConfigParser()
    ini.read(FIRMWARE / "platformio.ini")
    return ini


def test_every_library_has_a_fixed_version():
    """PlatformIO takes a library that another one names from its registry, unless one of that name is there already."""
    workflow = (FIRMWARE.parent / ".github/workflows/firmware.yml").read_text()
    before = [re.findall(r" -l file://(stubs/\w+)", job[:job.index("platformio run")])
              for job in workflow.split("  devices:\n")]
    assert len(before) == 2 and before[0] == before[1]
    there = {json.loads((FIRMWARE / stub / "library.json").read_text())["name"] for stub in before[0]}
    pinned = settings()["env"]["lib_deps"].split()
    assert len(pinned) == 4
    for library in pinned:
        name = re.fullmatch(r"https://github\.com/\w+/([\w-]+)\.git#[0-9a-f]{40}", library)[1]
        folder = {"Adafruit-GFX-Library": "adafruit-gfx", "Adafruit-ST7735-Library": "adafruit-st7789"}.get(name)
        if folder:
            properties = (FIRMWARE / ".deps" / folder / "library.properties").read_text()
            needed = set(re.search(r"^depends=(.*)$", properties, re.M)[1].split(", "))
            assert needed <= there, f"{name} would fetch {needed - there}"
        there.add(re.sub("[-_]", " ", name))


def test_no_library_is_ignored():
    """pioarduino also takes the include paths of ESP-IDF away for names in lib_ignore: for SD those of FatFs."""
    ini = settings()
    assert not [section for section in ini.sections() if "lib_ignore" in ini[section]]


def test_each_program_has_an_image_of_its_own():
    """The images of GitHub Actions are named one by one, so that whatever else is compiled for tests stays out."""
    ini = settings()
    workflow = (FIRMWARE.parent / ".github/workflows/firmware.yml").read_text()
    names = ini["platformio"]["default_envs"].split(", ")
    everything = [section[4:] for section in ini.sections() if section.startswith("env:")]
    assert names == ["transmitter", "receiver", "usb-disk", "radio-trial", "screen-trial", "buttons-trial"]
    assert everything == [*names, "transmitter-emulator", "receiver-emulator"]
    assert f"for name in {' '.join(names)}; do" in workflow
    assert workflow.count("images/") == 2  # what this loop copies, and what is uploaded
    for name in names:
        everything, common, own = ini[f"env:{name}"]["build_src_filter"].split()
        assert (everything, common) == ("-<*>", "+<common/>")
        source = FIRMWARE / own[2:-1]
        assert "void setup()" in (source / "main.cpp" if source.is_dir() else source).read_text()
        assert "extends" not in ini[f"env:{name}"] and len(ini.options(f"env:{name}")) == 1
