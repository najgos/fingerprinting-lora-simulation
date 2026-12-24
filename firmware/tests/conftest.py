"""The host program for the tests, built once."""
import pathlib
import re
import subprocess
import sys

import pytest

TESTS = pathlib.Path(__file__).resolve().parent


class Host:
    """fwhost and one flash."""

    def __init__(self, program, flash):
        self.program, self.flash = program, flash

    def run(self, command, *args, options=(), data=b""):
        return subprocess.run([self.program, *map(str, options), command, self.flash, *args], input=data,
                              capture_output=True, timeout=60)

    def ok(self, command, *args, data=b""):
        r = self.run(command, *args, data=data)
        assert r.returncode == 0, (command, args, r.stdout[-200:], r.stderr)
        return r.stdout

    def refused(self, command, *args, data=b""):
        r = self.run(command, *args, data=data)
        assert r.returncode == 1, (command, args, r)
        return r.stdout.decode()

    def operations(self, command, *args, data=b""):
        r = self.run(command, *args, options=["--count"], data=data)
        assert r.returncode == 0
        return int(re.fullmatch(r"operations (\d+)\n", r.stderr.decode())[1])

    def files(self):
        """{name: content}; the sizes in the list agree with the contents."""
        found = {}
        for line in self.ok("list").decode().splitlines():
            size, name = line.split(" ", 1)
            found[name] = self.ok("get", name)
            assert len(found[name]) == int(size)
        return found


@pytest.fixture(scope="session")
def fwhost(tmp_path_factory):
    out = tmp_path_factory.mktemp("fwhost")
    r = subprocess.run([sys.executable, TESTS / "build_host.py", "--out", out], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout.splitlines()[-1]


@pytest.fixture
def host(fwhost, tmp_path):
    """An empty flash of 128 kB."""
    host = Host(fwhost, tmp_path / "flash.bin")
    host.ok("format", str(128 * 1024))
    return host
