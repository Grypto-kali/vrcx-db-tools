"""
Merge two or more VRCX databases (same VRChat account) into a new file.

Usage:
    python3 vrcx_merge.py FIRST.sqlite3 SECOND.sqlite3 [MORE.sqlite3 ...] [OUTPUT.sqlite3]

Any number of databases can be given. The first one is the base. If the last
argument is a file that does not exist yet, the result is written there;
otherwise it goes to merged/VRCX.sqlite3, ready to put in VRCX's folder.

Rows from the other databases are added when they do not already exist,
judged by each table's natural key (time + who/what), not by the numeric id.
No input file is modified.
"""

import sqlite3
import sys
from pathlib import Path


def q(name):
    return '"' + name.replace('"', '""') + '"'


def columns(con, schema, table):
    return [r[1] for r in con.execute(f"PRAGMA {schema}.table_info({q(table)})")]


# Natural keys for log tables that have an auto-increment "id".
# Suffix match, so per-user tables (usr<id>_feed_gps etc.) are covered.
LOG_KEYS = {
    "gamelog_event": ["created_at", "data"],
    "gamelog_external": ["created_at", "message"],
    "gamelog_join_leave": ["created_at", "type", "display_name"],
    "gamelog_location": ["created_at", "location"],
    "gamelog_portal_spawn": ["created_at", "display_name"],
    "gamelog_resource_load": ["created_at", "resource_url"],
    "gamelog_video_play": ["created_at", "video_url"],
    "_feed_avatar": ["created_at", "user_id"],
    "_feed_bio": ["created_at", "user_id"],
    "_feed_gps": ["created_at", "user_id"],
    "_feed_online_offline": ["created_at", "user_id", "type"],
    "_feed_status": ["created_at", "user_id"],
    "_friend_log_history": ["created_at", "user_id", "type"],
    "favorite_avatar": ["avatar_id", "group_name"],
    "favorite_world": ["world_id", "group_name"],
    "favorite_friend": ["user_id", "group_name"],
}

# Log tables where the same row can exist in both with a different duration.
# The larger "time" wins (the other copy was saved before the visit ended).
TIME_FIX = ("gamelog_location", "gamelog_join_leave", "_feed_gps", "_feed_online_offline")

# Keyed tables: when the key exists in both, keep the row with the newer value
# in this column. Tables not listed here keep MAIN's row and only add new keys.
NEWER_WINS = {
    "cache_avatar": "updated_at",
    "cache_world": "updated_at",
    "_avatar_history": "created_at",
    "_user_profile": "updated_at",
    "_notifications_v2": "updated_at",
    "_notes": "created_at",
    "memos": "edited_at",
    "world_memos": "edited_at",
    "avatar_memos": "edited_at",
}

# Kept exactly as in MAIN (machine-specific settings, login, derived caches).
KEEP_MAIN = (
    "configs", "cookies", "sqlite_sequence", "sqlite_stat1", "sqlite_stat4",
    "_activity_bucket_cache_v2", "_activity_sessions_v2", "_activity_sync_state_v2",
    "_friend_log_current",
)


def match(table, mapping):
    for suffix, value in mapping.items():
        if table == suffix or table.endswith(suffix):
            return value
    return None


def is_in(table, names):
    return any(table == n or table.endswith(n) for n in names)


def merge_log_table(con, t, key):
    cols = [c for c in columns(con, "main", t) if c != "id"]
    cl = ", ".join(q(c) for c in cols)
    kl = ", ".join(q(c) for c in key)
    has_time = "time" in cols and is_in(t, TIME_FIX)
    # key -> (rowid, time) for rows already in MAIN
    tcol = "time" if has_time else "NULL"
    existing = {}
    for r in con.execute(f"SELECT rowid, {tcol}, {kl} FROM main.{q(t)}"):
        existing[tuple(r[2:])] = (r[0], r[1])
    key_idx = [cols.index(k) for k in key]
    time_idx = cols.index("time") if has_time else None
    added = fixed = 0
    rows = con.execute(f"SELECT {cl} FROM other.{q(t)}").fetchall()
    ins = f"INSERT INTO main.{q(t)} ({cl}) VALUES ({', '.join('?' * len(cols))})"
    to_insert, to_update = [], []
    # A new friend is logged by each computer when VRCX next starts there, so the
    # same friendship can have different times. Match "Friend" rows by the friend
    # number instead, and keep the earliest time.
    friend_seen = {}
    is_friend_log = t.endswith("_friend_log_history") and "friend_number" in cols
    if is_friend_log:
        for r in con.execute(
            f"SELECT rowid, created_at, user_id, friend_number FROM main.{q(t)} "
            "WHERE type = 'Friend' AND friend_number > 0"
        ):
            friend_seen[(r[2], r[3])] = (r[0], r[1])
        i_user, i_type, i_num, i_time = (cols.index(c) for c in ("user_id", "type", "friend_number", "created_at"))
    for row in rows:
        if is_friend_log and row[i_type] == "Friend" and row[i_num]:
            fk = (row[i_user], row[i_num])
            if fk in friend_seen:
                rowid, cur = friend_seen[fk]
                if rowid is not None and row[i_time] < cur:
                    con.execute(f"UPDATE main.{q(t)} SET created_at = ? WHERE rowid = ?", (row[i_time], rowid))
                    friend_seen[fk] = (rowid, row[i_time])
                continue
            friend_seen[fk] = (None, row[i_time])
        k = tuple(row[i] for i in key_idx)
        if k not in existing:
            to_insert.append(row)
            existing[k] = (None, None)
        elif has_time and row[time_idx]:
            rowid, cur_time = existing[k]
            if rowid is not None and (cur_time is None or cur_time < row[time_idx]):
                to_update.append((row[time_idx], rowid))
    con.executemany(ins, to_insert)
    if to_update:
        con.executemany(f"UPDATE main.{q(t)} SET time = ? WHERE rowid = ?", to_update)
    added, fixed = len(to_insert), len(to_update)
    return added, fixed


def renumber(con, t):
    """Reassign ids so they follow created_at order, like a single install."""
    cols = [c for c in columns(con, "main", t) if c != "id"]
    cl = ", ".join(q(c) for c in cols)
    con.execute(f"CREATE TEMP TABLE _tmp AS SELECT id AS _old, {cl} FROM main.{q(t)}")
    con.execute(f"DELETE FROM main.{q(t)}")
    con.execute(
        f"INSERT INTO main.{q(t)} ({cl}) SELECT {cl} FROM _tmp ORDER BY created_at, _old"
    )
    con.execute("DROP TABLE _tmp")


def merge_keyed_table(con, t):
    cols = columns(con, "main", t)
    other_cols = set(columns(con, "other", t))
    common = [c for c in cols if c in other_cols]
    cl = ", ".join(q(c) for c in common)
    newer = match(t, NEWER_WINS)
    before = con.total_changes
    if newer and newer in common:
        pk = [r[1] for r in con.execute(f"PRAGMA main.table_info({q(t)})") if r[5] > 0]
        cond = " AND ".join(f"m.{q(k)} = o.{q(k)}" for k in pk)
        # Replace MAIN rows where OTHER has a newer version
        con.execute(
            f"INSERT OR REPLACE INTO main.{q(t)} ({cl}) SELECT {', '.join('o.' + q(c) for c in common)} "
            f"FROM other.{q(t)} o JOIN main.{q(t)} m ON {cond} "
            f"WHERE o.{q(newer)} > m.{q(newer)}"
        )
    # Rows with an empty (NULL) key cannot be matched, so only MAIN's copies are kept.
    pk = [r[1] for r in con.execute(f"PRAGMA main.table_info({q(t)})") if r[5] > 0]
    not_null = " AND ".join(f"{q(k)} IS NOT NULL" for k in pk) or "1"
    con.execute(
        f"INSERT OR IGNORE INTO main.{q(t)} ({cl}) SELECT {cl} FROM other.{q(t)} WHERE {not_null}"
    )
    return con.total_changes - before


def merge_one(con, other_path, changed):
    """Merge one more database into the open output database."""
    con.execute("ATTACH DATABASE ? AS other", (str(other_path),))
    main_tables = {r[0] for r in con.execute("SELECT name FROM main.sqlite_master WHERE type='table'")}
    other_tables = [r[0] for r in con.execute("SELECT name FROM other.sqlite_master WHERE type='table' ORDER BY name")]

    for t in other_tables:
        if t not in main_tables:
            if t.startswith("sqlite_"):
                continue
            sql = con.execute("SELECT sql FROM other.sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()[0]
            con.execute(sql)
            con.execute(f"INSERT INTO main.{q(t)} SELECT * FROM other.{q(t)}")
            print(f"  {t}: new table copied")
            continue
        if is_in(t, KEEP_MAIN):
            continue
        key = match(t, LOG_KEYS)
        if key:
            added, fixed = merge_log_table(con, t, key)
            if added and "created_at" in columns(con, "main", t):
                changed.add(t)
            if added or fixed:
                print(f"  {t}: +{added} rows" + (f", {fixed} durations updated" if fixed else ""))
        else:
            n = merge_keyed_table(con, t)
            if n:
                print(f"  {t}: {n} rows added/updated")

    con.commit()
    con.execute("DETACH DATABASE other")


def main(main_path, other_paths, out_path):
    if Path(out_path).exists():
        sys.exit(f"Output file already exists: {out_path}")
    src = sqlite3.connect(main_path)
    con = sqlite3.connect(out_path)
    src.backup(con)
    src.close()

    changed = set()
    for other_path in other_paths:
        print(f"Merging {other_path} ...")
        merge_one(con, other_path, changed)

    # Put ids back in time order once, after all merges
    for t in sorted(changed):
        renumber(con, t)
    con.commit()

    con.execute("ANALYZE")
    con.execute("VACUUM")
    ok = con.execute("PRAGMA integrity_check").fetchone()[0]
    con.close()
    print(f"\nIntegrity check: {ok}\nWritten: {out_path}")


if __name__ == "__main__":
    args = sys.argv[1:]
    # The last argument is the output file if it does not exist yet.
    # Otherwise all arguments are inputs and the result goes to merged/VRCX.sqlite3,
    # already named the way VRCX expects.
    if len(args) >= 2 and not Path(args[-1]).exists():
        inputs, out = args[:-1], args[-1]
    else:
        inputs, out = args, str(Path("merged") / "VRCX.sqlite3")
        Path("merged").mkdir(exist_ok=True)
    if len(inputs) < 2:
        sys.exit(
            "Usage: python3 vrcx_merge.py FIRST.sqlite3 SECOND.sqlite3 [MORE.sqlite3 ...] [OUTPUT.sqlite3]\n"
            "Without OUTPUT the result is written to merged/VRCX.sqlite3."
        )
    for path in inputs:
        if not Path(path).exists():
            sys.exit(f"Input file not found: {path}")
    main(inputs[0], inputs[1:], out)
