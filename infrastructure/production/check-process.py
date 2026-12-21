"""Liveness only; avoiding Celery ping false negatives during solo work."""
import os
import sys
from pathlib import Path

for proc in Path("/proc").iterdir():
    if not proc.name.isdigit() or int(proc.name) in (1, os.getpid()):
        continue
    try:
        command = (proc / "cmdline").read_bytes().split(b"\0")
    except OSError:
        continue
    if sys.argv[1].encode() in b" ".join(command) and b"/app/check-process.py" not in command:
        sys.exit(0)
sys.exit(1)
