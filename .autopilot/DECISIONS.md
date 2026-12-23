# Decisions

Install command (Linux): apt-get install -y libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3 &&
  python3 -m venv .venv && .venv/bin/python -m pip install -r requirements-dev.txt
Start command: Windows: run.bat; Linux: .venv/bin/python -m lorasim window
Lint command: .venv/bin/python -m ruff check .
Test command: QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q (100 s; split the files over parallel runs)
