# vrcx-db-tools

Small Python scripts for looking after a [VRCX](https://github.com/vrcx-team/VRCX) database (`VRCX.sqlite3`), especially when you use VRCX on more than one computer.

- **`vrcx_flush.py`** writes the pending `-wal` file into the main database, so `VRCX.sqlite3` can be copied on its own.
- **`vrcx_merge.py`** merges two or more VRCX databases from the same VRChat account into one, without duplicates.

The scripts need only Python 3.8 or newer. They use the standard library alone, so there is nothing to install.

> **Not affiliated with VRCX or VRChat.** These scripts read and write VRCX's database directly. Always keep a backup.

---

## Before you start

**Close VRCX completely** (also from the system tray) before running any of these scripts.

**Keep backups.** Copy `VRCX.sqlite3` somewhere safe before changing it.

**Never delete `VRCX.sqlite3-wal` from a database you keep using.** SQLite writes new data to the `-wal` file first and moves it into `VRCX.sqlite3` later. Until that happens, the newest data exists only in `-wal`. Deleting it loses that data and can leave the database damaged. Run `vrcx_flush.py` instead, and the `-wal` and `-shm` files go away on their own.

### Where the database is

| System | Default location |
|---|---|
| Linux | `~/.config/VRCX/VRCX.sqlite3` |
| Windows | `%AppData%\VRCX\VRCX.sqlite3` |

A custom location can be set with `VRCX_DatabaseLocation` in `VRCX.json`.

---

## vrcx_flush.py

Writes everything from `VRCX.sqlite3-wal` into `VRCX.sqlite3`, then checks the database.

```bash
python3 vrcx_flush.py                                 # finds the database in the default location
python3 vrcx_flush.py /path/to/VRCX.sqlite3           # or give the path
python3 vrcx_flush.py /path/to/VRCX.sqlite3 /media/usb/   # also write a complete copy there
```

Example output:

```
Database: /home/user/.config/VRCX/VRCX.sqlite3
  before: main 248 860 672 bytes, -wal 3 946 992 bytes, -shm 32 768 bytes
  after:  main 249 008 128 bytes, -wal missing, -shm missing
Integrity check: ok
Done. VRCX.sqlite3 now holds everything and can be copied on its own.
```

It refuses to run while VRCX is open, and stops without changing anything if another program still holds the database.

---

## vrcx_merge.py

Merges any number of VRCX databases into a **new** file. The input files are not changed.

```bash
python3 vrcx_merge.py FIRST.sqlite3 SECOND.sqlite3 [MORE.sqlite3 ...]
```

The first file is the base. The result is written to **`merged/VRCX.sqlite3`**, already named the way VRCX expects, so it can go straight into VRCX's folder.

To write the result somewhere else, add a file name that does not exist yet as the last argument:

```bash
python3 vrcx_merge.py FIRST.sqlite3 SECOND.sqlite3 result.sqlite3
```

The script never overwrites an existing file. Running the same merge twice adds nothing the second time.

### Typical use with two computers

1. On both computers: close VRCX and run `vrcx_flush.py`.
2. Copy both `VRCX.sqlite3` files to one place, for example as `windows.sqlite3` and `linux.sqlite3`.
3. Merge them:
   ```bash
   python3 vrcx_merge.py windows.sqlite3 linux.sqlite3
   ```
4. With VRCX closed on both computers, move the old `VRCX.sqlite3` (and any `-wal` / `-shm` next to it) away, and copy `merged/VRCX.sqlite3` in its place.

Both computers then start from the same data, and the next merge only has the new sessions to combine.

### How rows are matched

Rows are matched by what they describe, not by their numeric id, because each computer numbers its rows separately.

| Data | Treated as the same when |
|---|---|
| Game log (locations, joins/leaves, videos, events, resources) | same time and same world / player / URL |
| Friend feeds (GPS, online/offline, status, bio, avatar) | same time, same friend (and same type) |
| Friend log | same time, friend and type; a **new friend** is matched by VRChat's friend number, because each computer logs it when VRCX next starts there. The earliest time is kept. |
| Caches, profiles, notes, memos, notifications, favorites | same id; caches, profiles, notes, memos and new-style notifications keep the newer copy, the rest keep the first database's copy |

When the same visit was saved on both computers with a different duration (one copy saved before the visit ended), the longer duration is kept. After the merge, row ids are renumbered in time order, as if the data came from one install.

### What comes from the first database only

Settings, login cookies, the current friend list and the activity statistics cache are kept from the first file, because they belong to one computer. Put the database whose settings you want to keep first.

### Limits

- All databases must be from the **same VRChat account**. VRCX names many tables after the account id, so data from different accounts ends up in separate tables.
- Rows with an empty id (VRCX itself sometimes stores a few) cannot be matched, so only the first database's copies are kept.
- If VRCX's avatar auto-cleanup is on, it deletes older avatar history from the merged database the next time it runs.

---

## Do not commit your database

`VRCX.sqlite3` contains your saved login data and cookies, as well as your friends' activity. Never upload it to GitHub. The included `.gitignore` keeps database files out of the repository.
