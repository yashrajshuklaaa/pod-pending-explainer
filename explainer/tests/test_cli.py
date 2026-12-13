import pathlib
import subprocess
import sys

CLI = pathlib.Path(__file__).resolve().parents[1] / "cli.py"


def test_cli_help():
    r = subprocess.run([sys.executable, str(CLI), "--help"], capture_output=True, text=True)
    assert r.returncode == 0 and "why-pending" in r.stdout
