"""Builds the host program fwhost and prints its path as the last line.

build_host.py --out DIR
"""
import argparse
import pathlib
import subprocess
import sys

TESTS = pathlib.Path(__file__).resolve().parent


def build(out):
    sources = "esp-idf", "adafruit-gfx", "adafruit-st7789", "radiolib"
    if not all((TESTS.parent / ".deps" / name).is_dir() for name in sources):
        sys.exit("sources are missing in firmware/.deps: run  sh firmware/tests/setup.sh")
    for command in (["cmake", "-S", TESTS / "host", "-B", out], ["cmake", "--build", out, "--parallel", "4"]):
        done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if done.returncode != 0:
            sys.exit(done.stdout)
        print(done.stdout, end="")
    return out / "fwhost"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build the host program fwhost.")
    parser.add_argument("--out", type=pathlib.Path, required=True, metavar="DIR", help="folder of the build")
    print(build(parser.parse_args().out.resolve()))
