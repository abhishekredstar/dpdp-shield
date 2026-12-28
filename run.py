"""Start DPDP Shield locally:  python3 run.py

Creates a virtual environment on the first run, installs the requirements,
then serves http://localhost:8000.
"""
import os
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

if sys.version_info < (3, 9):
    sys.exit("DPDP Shield needs Python 3.9 or newer.")

if not PYTHON.exists():
    print("First run: creating .venv and installing packages (about a minute)...")
    venv.create(VENV, with_pip=True)

# Install only when requirements.txt has changed since the last start.
wanted, stamp = (ROOT / "requirements.txt").read_text(), VENV / "installed.txt"
if not stamp.exists() or stamp.read_text() != wanted:
    subprocess.check_call([str(PYTHON), "-m", "pip", "install", "-q", "--disable-pip-version-check",
                           "-r", str(ROOT / "requirements.txt")])
    stamp.write_text(wanted)

if not (ROOT / ".env").exists() and not os.getenv("GEMINI_API_KEY"):
    print("Note: no GEMINI_API_KEY found. Copy .env.example to .env and add your key.")

port = os.getenv("PORT", "8000")
print(f"\n  DPDP Shield is running at http://localhost:{port}   (Ctrl+C to stop)\n")
try:
    subprocess.call([str(PYTHON), "-W", "ignore", "-m", "uvicorn", "main:app", "--port", port,
                     "--log-level", "warning"], cwd=ROOT)
except KeyboardInterrupt:
    pass
