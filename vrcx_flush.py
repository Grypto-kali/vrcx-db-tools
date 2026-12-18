"""
Write everything from VRCX.sqlite3-wal into VRCX.sqlite3, so the database is
a single complete file that is safe to copy or move.

Usage:
    python3 vrcx_flush.py [VRCX.sqlite3] [COPY_TO]

- With no path, the usual VRCX locations are tried
  (Linux: ~/.config/VRCX, Windows: %AppData%\\VRCX).
- COPY_TO (optional): also write a complete copy of the database there,
  for example a USB stick or a folder you send to the other computer.

Close VRCX before running this. The script refuses to run while VRCX is open.
"""

import os
import platform
import sqlite3
import subprocess
import sys
from pathlib import Path


def find_database():
    candidates = []
    if os.environ.get("APPDATA"):
        candidates.append(Path(os.environ["APPDATA"]) / "VRCX" / "VRCX.sqlite3")
    home = Path.home()
    candidates += [
        home / ".config" / "VRCX" / "VRCX.sqlite3",
        home / ".var" / "app" / "app.vrcx.VRCX" / "config" / "VRCX" / "VRCX.sqlite3",
    ]
    for path in candidates:
        if path.exists():
            return path
    return None


def vrcx_is_running():
    """Look for a running program whose name contains VRCX."""
    try:
        if platform.system() == "Windows":
            out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True).stdout
            names = [line.split(",")[0].strip('"') for line in out.splitlines()]
        else:
            out = subprocess.run(["ps", "-eo", "comm="], capture_output=True, text=True).stdout
            names = out.split()
    except OSError:
        return False  # cannot check; the checkpoint result below is the real test
    return any("vrcx" in n.lower() for n in names)


def size_text(path):
    return f"{path.stat().st_size:,} bytes".replace(",", " ") if path.exists() else "missing"


def main():
    db = Path(sys.argv[1]) if len(sys.argv) > 1 else find_database()
    copy_to = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    if db is None or not db.exists():
        sys.exit("VRCX.sqlite3 was not found. Give its path: python3 vrcx_flush.py /path/to/VRCX.sqlite3")

    wal = db.with_name(db.name + "-wal")
    shm = db.with_name(db.name + "-shm")
    print(f"Database: {db}")
    print(f"  before: main {size_text(db)}, -wal {size_text(wal)}, -shm {size_text(shm)}")

    if vrcx_is_running():
        sys.exit("VRCX is still running. Close it completely (also from the tray) and run this again.")

    con = sqlite3.connect(db, timeout=10)
    busy, _, _ = con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    if busy:
        con.close()
        sys.exit("Another program still has the database open, so nothing was moved. Close VRCX and try again.")

    ok = con.execute("PRAGMA integrity_check").fetchone()[0]
    if copy_to is not None:
        if copy_to.is_dir():
            copy_to = copy_to / db.name
        if copy_to.exists():
            con.close()
            sys.exit(f"{copy_to} already exists. Move it away or give another name.")
        out = sqlite3.connect(copy_to)
        con.backup(out)
        out.close()  # closing removes the copy's -wal and -shm
    con.close()  # closing the last connection removes an empty -wal and the -shm

    print(f"  after:  main {size_text(db)}, -wal {size_text(wal)}, -shm {size_text(shm)}")
    print(f"Integrity check: {ok}")
    if ok != "ok":
        print("WARNING: the database has errors. Do not replace other copies with it; ask for help first.")
    if copy_to is not None:
        print(f"Complete copy written to: {copy_to} ({size_text(copy_to)})")
    print("Done. VRCX.sqlite3 now holds everything and can be copied on its own.")


if __name__ == "__main__":
    main()
