# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source.
"""Backup Guard — "muhafiz". Zaroori folders ka versioned auto-backup.

- :func:`backup_now` — folders → timestamped copy (zip optional)
- :func:`restore` — wapas lao (sirf explicit confirmation par)
- :func:`backup_status` — Roman Urdu haal
- v6 scheduler par ``daily@02:00`` job (config se on/off)

SOURCE ko kabhi haath nahi lagta — sirf copies banti/mit-ti hain.
"""

from __future__ import annotations

import datetime
import fnmatch
import os
import shutil
import sqlite3
import zipfile

from core.config import get

_DEFAULT_EXCLUDES = ["node_modules", ".git", "__pycache__", "*.tmp", "*.log",
                     "Thumbs.db", ".DS_Store"]


def _db_path(config: dict) -> str:
    base = os.path.expanduser(get(config, "paths.data_dir", "~/.stonic") or "~/.stonic")
    os.makedirs(base, exist_ok=True)
    return os.path.join(base, "mba-jinn.db")


def _table(config: dict) -> None:
    con = sqlite3.connect(_db_path(config))
    try:
        con.execute(
            "CREATE TABLE IF NOT EXISTS backups("
            "id INTEGER PRIMARY KEY, created TEXT, name TEXT, path TEXT, "
            "size_bytes INTEGER, kind TEXT)"
        )
        con.commit()
    finally:
        con.close()


def _dest_dir(config: dict) -> str:
    dest = os.path.expanduser(
        get(config, "backup.destination", "~/MBA-JINN-Backups") or "~/MBA-JINN-Backups")
    os.makedirs(dest, exist_ok=True)
    return dest


def _should_skip(rel: str, excludes: list) -> bool:
    parts = rel.replace("\\", "/").split("/")
    for pat in excludes:
        for p in parts:
            if fnmatch.fnmatch(p, pat):
                return True
    return False


def _copy_tree(src: str, dst: str, excludes: list) -> int:
    """Folder copy (excludes ke saath). Returns bytes copied."""
    total = 0
    for root, dirs, files in os.walk(src):
        rel_root = os.path.relpath(root, src)
        # prune excluded dirs early
        dirs[:] = [d for d in dirs
                   if not _should_skip(os.path.join(rel_root, d), excludes)]
        for f in files:
            rel = os.path.normpath(os.path.join(rel_root, f))
            if _should_skip(rel, excludes):
                continue
            s = os.path.join(root, f)
            d = os.path.join(dst, rel)
            try:
                os.makedirs(os.path.dirname(d), exist_ok=True)
                shutil.copy2(s, d)
                total += os.path.getsize(s)
            except OSError:
                continue
    return total


def _zip_dir(src: str, zip_path: str, excludes: list) -> int:
    total = 0
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(src):
            rel_root = os.path.relpath(root, src)
            dirs[:] = [d for d in dirs
                       if not _should_skip(os.path.join(rel_root, d), excludes)]
            for f in files:
                rel = os.path.normpath(os.path.join(rel_root, f))
                if _should_skip(rel, excludes):
                    continue
                s = os.path.join(root, f)
                try:
                    zf.write(s, rel)
                    total += os.path.getsize(s)
                except OSError:
                    continue
    return total


def backup_now(config: dict | None = None) -> str:
    """Configured folders ka backup lo. Trigger: 'backup lo'."""
    config = config or {}
    _table(config)
    folders = get(config, "backup.folders", []) or []
    folders = [os.path.expanduser(str(f)) for f in folders if str(f).strip()]
    if not folders:
        return ("Backup ke liye koi folder set nahi. config.yaml me "
                "`backup.folders` me apne zaroori folders likho (misal: Documents).")
    missing = [f for f in folders if not os.path.isdir(f)]
    if missing:
        return f"Ye folders nahi mile, backup nahi liya: {', '.join(missing)}"
    dest = _dest_dir(config)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    compress = bool(get(config, "backup.compress", True))
    excludes = list(get(config, "backup.exclude", _DEFAULT_EXCLUDES) or _DEFAULT_EXCLUDES)
    keep = int(get(config, "backup.keep_versions", 7) or 7)

    _table(config)
    con = sqlite3.connect(_db_path(config))
    done, grand = [], 0
    try:
        for src in folders:
            name = f"{os.path.basename(src.rstrip(os.sep))}-{stamp}"
            if compress:
                target = os.path.join(dest, name + ".zip")
                size = _zip_dir(src, target, excludes)
            else:
                target = os.path.join(dest, name)
                size = _copy_tree(src, target, excludes)
            grand += size
            con.execute(
                "INSERT INTO backups(created, name, path, size_bytes, kind) "
                "VALUES(?,?,?,?,?)",
                (stamp, name, target, size, "zip" if compress else "dir"),
            )
            done.append(name)
        con.commit()
    finally:
        con.close()
    pruned = _prune(config, keep)
    mb = grand / (1024 * 1024)
    msg = (f"Backup ho gaya ✅ — {len(done)} folder(s), {mb:.1f} MB, "
           f"destination: {dest}")
    if pruned:
        msg += f" (purani {pruned} copy(s) saaf kar di)"
    return msg


def _prune(config: dict, keep: int) -> int:
    """Sirf backup COPIES delete karo — source ko kabhi haath nahi."""
    con = sqlite3.connect(_db_path(config))
    try:
        rows = con.execute(
            "SELECT id, path FROM backups ORDER BY created DESC").fetchall()
        victims = rows[keep:]
        n = 0
        for vid, vpath in victims:
            try:
                if os.path.isdir(vpath):
                    shutil.rmtree(vpath, ignore_errors=True)
                elif os.path.isfile(vpath):
                    os.remove(vpath)
                con.execute("DELETE FROM backups WHERE id=?", (vid,))
                n += 1
            except OSError:
                continue
        con.commit()
        return n
    finally:
        con.close()


def list_backups(config: dict | None = None) -> str:
    config = config or {}
    _table(config)
    con = sqlite3.connect(_db_path(config))
    try:
        rows = con.execute(
            "SELECT created, name, size_bytes FROM backups "
            "ORDER BY created DESC LIMIT 20").fetchall()
    finally:
        con.close()
    if not rows:
        return "Abhi tak koi backup nahi liya."
    lines = ["Backups:"]
    for created, name, size in rows:
        lines.append(f"  • {created} — {name} ({(size or 0)/(1024*1024):.1f} MB)")
    return "\n".join(lines)


def restore(name_or_stamp: str, dest: str, config: dict | None = None,
            confirmed: bool = False) -> str:
    """Backup wapas lao. SIRF explicit confirmation par. Trigger: 'backup wapas lao'."""
    config = config or {}
    name_or_stamp = (name_or_stamp or "").strip()
    dest = os.path.expanduser((dest or "").strip())
    if not name_or_stamp or not dest:
        return ("Konsa backup aur kahan restore karna hai? "
                "Misal: restore('20260927-020000', '~/restore-test', confirmed=True). "
                + list_backups(config))
    if not confirmed:
        return ("⚠️ Restore tumhare bataye folder me files likhega. "
                "Agar pakka hai to 'haan wapas lao' kaho.")
    _table(config)
    con = sqlite3.connect(_db_path(config))
    try:
        row = con.execute(
            "SELECT path, kind FROM backups WHERE name=? OR created=? "
            "ORDER BY created DESC LIMIT 1",
            (name_or_stamp, name_or_stamp)).fetchone()
    finally:
        con.close()
    if not row:
        return f"Backup nahi mila: {name_or_stamp}\n" + list_backups(config)
    path, kind = row
    if not os.path.exists(path):
        return f"Backup file nahi mili (shayad prune ho gayi): {path}"
    try:
        os.makedirs(dest, exist_ok=True)
        if kind == "zip":
            with zipfile.ZipFile(path) as zf:
                zf.extractall(dest)
        else:
            for item in os.listdir(path):
                s = os.path.join(path, item)
                d = os.path.join(dest, item)
                if os.path.isdir(s):
                    shutil.copytree(s, d, dirs_exist_ok=True)
                else:
                    shutil.copy2(s, d)
    except OSError as exc:
        return f"Restore me masla: {exc}"
    return f"Restore ho gaya ✅ — {name_or_stamp} → {dest}"


def backup_status(config: dict | None = None) -> str:
    """Backup ka haal — Roman Urdu. Trigger: 'backup ka haal batao'."""
    config = config or {}
    _table(config)
    con = sqlite3.connect(_db_path(config))
    try:
        row = con.execute(
            "SELECT created, name, size_bytes FROM backups "
            "ORDER BY created DESC LIMIT 1").fetchone()
        count = con.execute("SELECT COUNT(*) FROM backups").fetchone()[0]
        total = con.execute("SELECT COALESCE(SUM(size_bytes),0) FROM backups").fetchone()[0]
    finally:
        con.close()
    dest = get(config, "backup.destination", "~/MBA-JINN-Backups")
    sched = "on (roz raat 2 baje)" if get(config, "backup.schedule", True) else "off"
    if not row:
        return (f"Abhi tak koi backup nahi. Destination: {dest}. "
                f"Schedule: {sched}. 'backup lo' kaho to abhi le lun?")
    created, name, size = row
    return (f"Backup Guard: ✅\n"
            f"  • Aakhri backup: {created} ({(size or 0)/(1024*1024):.1f} MB)\n"
            f"  • Mehfooz copies: {count} (kul {(total or 0)/(1024*1024):.1f} MB)\n"
            f"  • Destination: {dest}\n"
            f"  • Roz ka schedule: {sched}")


def register_scheduler_tasks(config: dict | None = None) -> str:
    """v6 scheduler par daily backup job lagao (config backup.schedule)."""
    config = config or {}
    if not get(config, "backup.schedule", True):
        return "Backup schedule off hai (backup.schedule: false)."
    try:
        from core import scheduler
        scheduler.register_task("backup.daily", lambda: backup_now(config))
        scheduler.schedule("backup.daily", "daily@02:00", "backup.daily")
        return "Roz raat 2 baje ka backup schedule lag gaya ✅"
    except Exception as exc:
        return f"Scheduler par nahi lag saka: {exc}"
