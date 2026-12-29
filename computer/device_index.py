"""Local, metadata-only catalogue of ALFRED's accessible files and apps.

The index stores paths and basic filesystem metadata. It never reads file
contents, follows symbolic links, or changes the files it discovers.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import stat
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable


@dataclass(frozen=True)
class ScanSummary:
    """Counts and status for one indexing pass."""

    scan_id: str
    status: str
    roots: tuple[str, ...]
    files: int
    folders: int
    applications: int
    errors: int
    stale_entries_removed: int
    database_path: str
    duration_seconds: float


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _normal_path(path: Path) -> str:
    """Return a resolved path without changing its display casing."""
    return str(path.resolve(strict=False))


def _path_key(path: Path) -> str:
    """Return a case-normalized key for path comparisons on this OS."""
    return os.path.normcase(_normal_path(path))


def _is_link_or_junction(path: Path) -> bool:
    """Return True for symlinks and Windows junctions/reparse points."""
    try:
        if path.is_symlink():
            return True
        is_junction = getattr(path, "is_junction", None)
        return bool(is_junction and is_junction())
    except OSError:
        return True


def _is_sensitive_name(name: str) -> bool:
    """Reuse ALFRED's established sensitive-name policy."""
    try:
        from computer.file_access import _is_sensitive_name as check_name

        return check_name(name)
    except (ImportError, AttributeError):
        lowered = name.casefold()
        return any(
            marker in lowered
            for marker in (
                ".env", "password", "credential", "secret", "token",
                "private_key", "id_rsa", "id_ed25519",
            )
        )


def _is_excluded_directory(name: str) -> bool:
    """Reuse the existing protected-directory policy."""
    try:
        from computer.file_access import _is_excluded_directory as check_directory

        return check_directory(name)
    except (ImportError, AttributeError):
        return name.startswith(".") or _is_sensitive_name(name) or name.casefold() in {
            "$recycle.bin", "system volume information", "windows",
            "program files", "program files (x86)", "programdata", "appdata",
            ".git", ".venv", "venv", "node_modules", "__pycache__",
            ".ssh", ".gnupg", ".aws", ".azure", ".kube",
        }


def _default_scan_roots() -> list[Path]:
    """Use ALFRED's fixed-local-drive policy; fall back to the home folder."""
    try:
        from computer.file_access import get_search_roots

        roots = [Path(root) for root in get_search_roots()]
    except (ImportError, OSError, AttributeError):
        roots = []
    if not roots:
        home = Path.home()
        if home.is_dir():
            roots = [home]
    return roots


def _prepare_roots(
    roots: Iterable[str | os.PathLike[str]], errors: list[str] | None = None
) -> list[Path]:
    """Resolve, validate, deduplicate, and collapse nested scan roots."""
    candidates: dict[str, Path] = {}
    for value in roots:
        try:
            raw_root = Path(value).expanduser()
            if _is_link_or_junction(raw_root):
                raise OSError("symbolic links and junctions cannot be scan roots")
            root = raw_root.resolve(strict=True)
            if not root.is_dir():
                raise NotADirectoryError(str(root))
            candidates[_path_key(root)] = root
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            if errors is not None:
                errors.append(f"{value}: {error}")
            continue

    ordered = sorted(
        candidates.values(),
        key=lambda item: (len(item.parts), str(item).casefold()),
    )
    selected: list[Path] = []
    for candidate in ordered:
        if any(candidate == parent or parent in candidate.parents for parent in selected):
            continue
        selected.append(candidate)
    return selected


class DeviceIndex:
    """Create, update, and search ALFRED's local device catalogue."""

    def __init__(self, database_path: str | os.PathLike[str] | None = None):
        if database_path is None:
            from core.storage import data_directory

            database_path = data_directory() / "device_index.db"
        self.database_path = Path(database_path).expanduser().resolve(strict=False)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize_database()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.database_path), timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _initialize_database(self) -> None:
        with self._connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = NORMAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS indexed_items (
                    path TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    name_normalized TEXT NOT NULL,
                    parent_path TEXT NOT NULL,
                    kind TEXT NOT NULL CHECK (kind IN ('file', 'folder')),
                    extension TEXT NOT NULL DEFAULT '',
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    modified_time_ns INTEGER,
                    created_time_ns INTEGER,
                    scan_root TEXT NOT NULL,
                    scan_id TEXT NOT NULL,
                    indexed_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_items_name
                    ON indexed_items(name_normalized, kind);
                CREATE INDEX IF NOT EXISTS idx_items_parent
                    ON indexed_items(parent_path);
                CREATE INDEX IF NOT EXISTS idx_items_scan
                    ON indexed_items(scan_root, scan_id);

                CREATE TABLE IF NOT EXISTS applications (
                    app_key TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    name_normalized TEXT NOT NULL,
                    source TEXT NOT NULL,
                    target TEXT NOT NULL,
                    app_id TEXT,
                    shortcut_path TEXT,
                    indexed_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_apps_name
                    ON applications(name_normalized);

                CREATE TABLE IF NOT EXISTS scan_runs (
                    scan_id TEXT PRIMARY KEY,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    roots_json TEXT NOT NULL,
                    file_count INTEGER NOT NULL DEFAULT 0,
                    folder_count INTEGER NOT NULL DEFAULT 0,
                    app_count INTEGER NOT NULL DEFAULT 0,
                    error_count INTEGER NOT NULL DEFAULT 0,
                    stale_removed INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL
                );
                """
            )

    @staticmethod
    def _item_record(
        path: Path, kind: str, scan_root: str, scan_id: str, indexed_at: str
    ):
        metadata = path.stat(follow_symlinks=False)
        if kind == "file" and not stat.S_ISREG(metadata.st_mode):
            return None
        if kind == "folder" and not stat.S_ISDIR(metadata.st_mode):
            return None
        name = path.name or str(path)
        return (
            _normal_path(path),
            name,
            name.casefold(),
            _normal_path(path.parent) if path.parent != path else _normal_path(path),
            kind,
            path.suffix.casefold() if kind == "file" else "",
            metadata.st_size if kind == "file" else 0,
            getattr(metadata, "st_mtime_ns", int(metadata.st_mtime * 1_000_000_000)),
            getattr(metadata, "st_ctime_ns", int(metadata.st_ctime * 1_000_000_000)),
            scan_root,
            scan_id,
            indexed_at,
        )

    @staticmethod
    def _upsert_item(connection: sqlite3.Connection, record: tuple) -> None:
        connection.execute(
            """
            INSERT INTO indexed_items (
                path, name, name_normalized, parent_path, kind, extension,
                size_bytes, modified_time_ns, created_time_ns, scan_root,
                scan_id, indexed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(path) DO UPDATE SET
                name=excluded.name,
                name_normalized=excluded.name_normalized,
                parent_path=excluded.parent_path,
                kind=excluded.kind,
                extension=excluded.extension,
                size_bytes=excluded.size_bytes,
                modified_time_ns=excluded.modified_time_ns,
                created_time_ns=excluded.created_time_ns,
                scan_root=excluded.scan_root,
                scan_id=excluded.scan_id,
                indexed_at=excluded.indexed_at
            """,
            record,
        )

    @staticmethod
    def _discover_app_records() -> list[dict[str, str | None]]:
        """Collect Start Menu shortcuts and Windows-registered app identities."""
        try:
            from computer import app_discovery
        except ImportError:
            return []

        records: list[dict[str, str | None]] = []
        for root in app_discovery._start_menu_roots():
            try:
                for shortcut in root.rglob("*.lnk"):
                    try:
                        if shortcut.is_file() and not _is_link_or_junction(shortcut):
                            name = shortcut.stem.strip()
                            if name:
                                records.append({
                                    "name": name,
                                    "source": "start_menu",
                                    "target": str(shortcut),
                                    "app_id": None,
                                    "shortcut_path": str(shortcut),
                                })
                    except OSError:
                        continue
            except OSError:
                continue

        for entry in app_discovery.discover_registered_apps():
            name = entry.get("Name")
            app_id = entry.get("AppID")
            if isinstance(name, str) and name.strip() and isinstance(app_id, str) and app_id:
                records.append({
                    "name": name.strip(),
                    "source": "windows_registered",
                    "target": app_id,
                    "app_id": app_id,
                    "shortcut_path": None,
                })
        return records

    def _refresh_applications(self, connection: sqlite3.Connection) -> int:
        records = self._discover_app_records()
        # Keep the last known list if discovery returns nothing, for example
        # when PowerShell is unavailable or the code is running off Windows.
        if not records:
            return int(
                connection.execute("SELECT COUNT(*) FROM applications").fetchone()[0]
            )

        indexed_at = _utc_now()
        connection.execute("DELETE FROM applications")
        for record in records:
            name = str(record["name"])
            source = str(record["source"])
            target = str(record["target"])
            app_key = hashlib.sha256(
                f"{name.casefold()}\0{source}\0{target}".encode("utf-8")
            ).hexdigest()
            connection.execute(
                """
                INSERT OR REPLACE INTO applications (
                    app_key, name, name_normalized, source, target,
                    app_id, shortcut_path, indexed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    app_key,
                    name,
                    name.casefold(),
                    source,
                    target,
                    record.get("app_id"),
                    record.get("shortcut_path"),
                    indexed_at,
                ),
            )
        return len(records)

    def scan(
        self,
        roots: Iterable[str | os.PathLike[str]] | None = None,
        *,
        include_apps: bool = True,
    ) -> ScanSummary:
        """Index file/folder metadata and installed-app identities.

        A root is reconciled only when its walk completes without access errors.
        If part of a drive cannot be scanned, existing rows are retained rather
        than being mistaken for deleted files.
        """
        started_clock = time.monotonic()
        started_at = _utc_now()
        scan_id = uuid.uuid4().hex
        error_messages: list[str] = []
        scan_roots = _prepare_roots(
            _default_scan_roots() if roots is None else roots,
            errors=error_messages,
        )
        root_names = tuple(_normal_path(root) for root in scan_roots)
        file_count = 0
        folder_count = 0
        stale_removed = 0
        app_count = 0
        indexed_at = started_at
        if not scan_roots and not error_messages:
            error_messages.append(
                "No accessible local drives or folders were found to scan."
            )
        database_path_keys = {
            _path_key(self.database_path),
            _path_key(Path(str(self.database_path) + "-wal")),
            _path_key(Path(str(self.database_path) + "-shm")),
        }

        with self._connect() as connection:
            connection.execute(
                """INSERT INTO scan_runs (scan_id, started_at, roots_json, status)
                   VALUES (?, ?, ?, 'running')""",
                (scan_id, started_at, json.dumps(root_names)),
            )

            for root, root_name in zip(scan_roots, root_names):
                root_error_start = len(error_messages)
                try:
                    root_record = self._item_record(
                        root, "folder", root_name, scan_id, indexed_at
                    )
                    if root_record:
                        self._upsert_item(connection, root_record)
                        folder_count += 1

                    def on_walk_error(error: OSError) -> None:
                        error_messages.append(
                            f"{getattr(error, 'filename', root)}: {error}"
                        )

                    for current, directories, filenames in os.walk(
                        root,
                        topdown=True,
                        followlinks=False,
                        onerror=on_walk_error,
                    ):
                        current_path = Path(current)
                        directories[:] = sorted(
                            (
                                name for name in directories
                                if not _is_excluded_directory(name)
                                and not _is_link_or_junction(current_path / name)
                            ),
                            key=str.casefold,
                        )
                        for directory_name in directories:
                            path = current_path / directory_name
                            try:
                                record = self._item_record(
                                    path, "folder", root_name, scan_id, indexed_at
                                )
                            except OSError as error:
                                error_messages.append(f"{path}: {error}")
                                continue
                            if record:
                                self._upsert_item(connection, record)
                                folder_count += 1

                        for filename in filenames:
                            if filename.startswith(".") or _is_sensitive_name(filename):
                                continue
                            path = current_path / filename
                            # Never catalogue the SQLite index or its live sidecars.
                            if _path_key(path) in database_path_keys:
                                continue
                            if _is_link_or_junction(path):
                                continue
                            try:
                                record = self._item_record(
                                    path, "file", root_name, scan_id, indexed_at
                                )
                            except OSError as error:
                                error_messages.append(f"{path}: {error}")
                                continue
                            if record:
                                self._upsert_item(connection, record)
                                file_count += 1
                except (OSError, RuntimeError, ValueError) as error:
                    error_messages.append(f"{root}: {error}")

                # Preserve old records if any part of this root was inaccessible.
                if len(error_messages) == root_error_start:
                    cursor = connection.execute(
                        "DELETE FROM indexed_items WHERE scan_root = ? AND scan_id != ?",
                        (root_name, scan_id),
                    )
                    stale_removed += max(cursor.rowcount, 0)

            if include_apps:
                app_count = self._refresh_applications(connection)
            else:
                app_count = int(
                    connection.execute("SELECT COUNT(*) FROM applications").fetchone()[0]
                )

            status = "complete" if not error_messages else "partial"
            connection.execute(
                """UPDATE scan_runs SET finished_at=?, file_count=?, folder_count=?,
                   app_count=?, error_count=?, stale_removed=?, status=? WHERE scan_id=?""",
                (
                    _utc_now(),
                    file_count,
                    folder_count,
                    app_count,
                    len(error_messages),
                    stale_removed,
                    status,
                    scan_id,
                ),
            )

        return ScanSummary(
            scan_id=scan_id,
            status=status,
            roots=root_names,
            files=file_count,
            folders=folder_count,
            applications=app_count,
            errors=len(error_messages),
            stale_entries_removed=stale_removed,
            database_path=str(self.database_path),
            duration_seconds=round(time.monotonic() - started_clock, 2),
        )

    @staticmethod
    def _like_pattern(query: str) -> str:
        return "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"

    def search_items(
        self, query: str, *, kind: str | None = None, limit: int = 25
    ) -> list[dict]:
        """Search file/folder names and paths; exact names rank first."""
        if not isinstance(query, str) or not query.strip():
            return []
        if kind not in (None, "file", "folder"):
            raise ValueError("kind must be 'file', 'folder', or None")
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        clean_query = query.strip()
        pattern = self._like_pattern(clean_query)
        sql = """
            SELECT path, name, parent_path, kind, extension, size_bytes,
                   modified_time_ns, created_time_ns
            FROM indexed_items
            WHERE (name LIKE ? ESCAPE '\\' COLLATE NOCASE
                   OR path LIKE ? ESCAPE '\\' COLLATE NOCASE)
        """
        parameters: list[object] = [pattern, pattern]
        if kind:
            sql += " AND kind = ?"
            parameters.append(kind)
        sql += (
            " ORDER BY CASE WHEN name_normalized = ? THEN 0 ELSE 1 END, "
            "modified_time_ns DESC, path COLLATE NOCASE LIMIT ?"
        )
        parameters.extend([clean_query.casefold(), limit])
        with self._connect() as connection:
            rows = connection.execute(sql, parameters).fetchall()
        return [dict(row) for row in rows]

    def find_same_name(
        self, name: str, *, kind: str | None = None, limit: int = 100
    ) -> list[dict]:
        """Return exact same-name matches with paths and distinguishing metadata."""
        if not isinstance(name, str) or not name.strip():
            return []
        if kind not in (None, "file", "folder"):
            raise ValueError("kind must be 'file', 'folder', or None")
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        clean_name = Path(name.strip()).name.casefold()
        with self._connect() as connection:
            sql = """
                SELECT path, name, parent_path, kind, extension, size_bytes,
                       modified_time_ns, created_time_ns
                FROM indexed_items WHERE name_normalized = ?
            """
            parameters: list[object] = [clean_name]
            if kind:
                sql += " AND kind = ?"
                parameters.append(kind)
            sql += (
                " ORDER BY modified_time_ns DESC, size_bytes DESC, "
                "path COLLATE NOCASE LIMIT ?"
            )
            parameters.append(limit)
            rows = connection.execute(sql, parameters).fetchall()
        return [dict(row) for row in rows]

    def list_duplicate_name_groups(
        self, *, kind: str = "file", limit: int = 50
    ) -> list[dict]:
        """Group names that appear in multiple locations, not content duplicates."""
        if kind not in ("file", "folder"):
            raise ValueError("kind must be 'file' or 'folder'")
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        with self._connect() as connection:
            groups = connection.execute(
                """SELECT name_normalized, MIN(name) AS name, COUNT(*) AS copies
                   FROM indexed_items WHERE kind = ?
                   GROUP BY name_normalized HAVING COUNT(*) > 1
                   ORDER BY copies DESC, name COLLATE NOCASE LIMIT ?""",
                (kind, limit),
            ).fetchall()
            results = []
            for group in groups:
                rows = connection.execute(
                    """SELECT path, name, parent_path, kind, extension, size_bytes,
                              modified_time_ns, created_time_ns
                       FROM indexed_items WHERE kind = ? AND name_normalized = ?
                       ORDER BY modified_time_ns DESC, path COLLATE NOCASE""",
                    (kind, group["name_normalized"]),
                ).fetchall()
                results.append({
                    "name": group["name"],
                    "count": group["copies"],
                    "items": [dict(row) for row in rows],
                })
        return results

    def search_applications(self, query: str = "", *, limit: int = 50) -> list[dict]:
        """Search the cached Start Menu and Windows-registered application list."""
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        with self._connect() as connection:
            if query.strip():
                rows = connection.execute(
                    """SELECT name, source, target, app_id, shortcut_path
                       FROM applications WHERE name LIKE ? ESCAPE '\\' COLLATE NOCASE
                       ORDER BY name COLLATE NOCASE LIMIT ?""",
                    (self._like_pattern(query.strip()), limit),
                ).fetchall()
            else:
                rows = connection.execute(
                    """SELECT name, source, target, app_id, shortcut_path
                       FROM applications ORDER BY name COLLATE NOCASE LIMIT ?""",
                    (limit,),
                ).fetchall()
        return [dict(row) for row in rows]

    def status(self) -> dict:
        """Return index counts and the most recent scan details."""
        with self._connect() as connection:
            counts = connection.execute(
                """SELECT
                       SUM(CASE WHEN kind='file' THEN 1 ELSE 0 END) AS files,
                       SUM(CASE WHEN kind='folder' THEN 1 ELSE 0 END) AS folders
                   FROM indexed_items"""
            ).fetchone()
            applications = connection.execute(
                "SELECT COUNT(*) FROM applications"
            ).fetchone()[0]
            latest = connection.execute(
                """SELECT scan_id, started_at, finished_at, file_count, folder_count,
                          app_count, error_count, stale_removed, status
                   FROM scan_runs ORDER BY started_at DESC LIMIT 1"""
            ).fetchone()
        return {
            "files": int(counts["files"] or 0),
            "folders": int(counts["folders"] or 0),
            "applications": int(applications),
            "last_scan": dict(latest) if latest else None,
            "database_path": str(self.database_path),
        }


def _format_item(item: dict) -> str:
    size = f"{item['size_bytes']:,} bytes" if item["kind"] == "file" else "folder"
    return f"{item['name']}  |  {size}\n  {item['path']}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build and search ALFRED's local device index."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("scan", help="scan accessible drives and refresh the local index")
    commands.add_parser("status", help="show the current index counts")

    search_parser = commands.add_parser(
        "search", help="search files and folders by name or path"
    )
    search_parser.add_argument("query")
    search_parser.add_argument("--kind", choices=("file", "folder"))

    same_parser = commands.add_parser(
        "same-name", help="show exact same-name files/folders"
    )
    same_parser.add_argument("name")
    same_parser.add_argument("--kind", choices=("file", "folder"))

    apps_parser = commands.add_parser("apps", help="list or search installed applications")
    apps_parser.add_argument("query", nargs="?", default="")

    duplicates_parser = commands.add_parser(
        "duplicates", help="group repeated file or folder names"
    )
    duplicates_parser.add_argument("--kind", choices=("file", "folder"), default="file")
    args = parser.parse_args(argv)

    index = DeviceIndex()
    if args.command == "scan":
        summary = index.scan()
        print(
            f"Device index {summary.status}: {summary.files:,} files, "
            f"{summary.folders:,} folders, {summary.applications:,} applications."
        )
        print(f"Database: {summary.database_path}")
        print(f"Duration: {summary.duration_seconds:.2f}s; access errors: {summary.errors}.")
        if summary.status == "partial":
            print("Some locations could not be checked; their previous records were kept.")
        return 0 if summary.status == "complete" else 2
    if args.command == "status":
        print(json.dumps(index.status(), indent=2))
        return 0
    if args.command == "search":
        results = index.search_items(args.query, kind=args.kind)
        for item in results:
            print(_format_item(item))
        print(f"\n{len(results)} result(s).")
        return 0
    if args.command == "same-name":
        results = index.find_same_name(args.name, kind=args.kind)
        for item in results:
            print(_format_item(item))
        print(f"\n{len(results)} matching item(s).")
        return 0
    if args.command == "apps":
        results = index.search_applications(args.query)
        for item in results:
            print(f"{item['name']}  |  {item['source']}  |  {item['target']}")
        print(f"\n{len(results)} application entry/entries.")
        return 0
    if args.command == "duplicates":
        groups = index.list_duplicate_name_groups(kind=args.kind)
        for group in groups:
            print(f"{group['name']} ({group['count']} locations)")
            for item in group["items"]:
                print(f"  {item['path']}")
        print(f"\n{len(groups)} repeated-name group(s).")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
