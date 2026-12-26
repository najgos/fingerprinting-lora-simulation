"""The build for the board fetches and compiles only what is pinned. The compilation itself runs in GitHub Actions."""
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
    there = set()
    for stub in re.findall(r" -l file://(stubs/\w+)", workflow[:workflow.index("platformio run")]):
        there.add(json.loads((FIRMWARE / stub / "library.json").read_text())["name"])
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
