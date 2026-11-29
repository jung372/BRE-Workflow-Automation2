"""Keep independent recovery points and retire old, verified review snapshots."""
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import stat
import sys
from tempfile import TemporaryDirectory

from .backup import ASSET, backup_live_bundle, checksum, restore_bundle, verify_bundle
from .core import WindError, atomic_write, canonical


DB = "wind-map.sqlite3"
KST = timezone(timedelta(hours=9))
GRACE = timedelta(hours=48)
ROOT_BACKUP = re.compile(r"wind-map-(?:bootstrap|reviewed|retention)-[0-9]{8}[\w-]*")
BATCH = re.compile(r"20\d{6}-[\w-]+")
WORK = re.compile(r"review-[\w-]+")
REVIEW = re.compile(
    r"(?:validation-runtime(?:-v?\d+)?|backup-validation(?:-runtime)?|"
    r"restored-runtime|restore-check|stage-runtime(?:-final)?|"
    r"staging-(?:runtime|db-only)|replay-test-runtime)"
)
MARKER = "retired-snapshot.json"


@dataclass
class Snapshot:
    path: Path
    files: dict
    stamp: datetime
    pinned: bool = False
    manifest: dict | None = None
    verified_at_ns: int = 0

    @property
    def assets(self):
        return {name for name in self.files if ASSET.fullmatch(name)}


def plain(path):
    attrs = path.lstat()
    if stat.S_ISLNK(attrs.st_mode) or getattr(attrs, "st_file_attributes", 0) & 0x400:
        raise WindError(f"Link or reparse point in retention scope: {path}")
    return attrs


def checked_root(path):
    path = Path(path).absolute()
    for part in reversed((path, *path.parents)):
        if not stat.S_ISDIR(plain(part).st_mode):
            raise WindError(f"Retention path is not a directory: {part}")
    return path.resolve(strict=True)


def children(path, pattern):
    for child in sorted(path.iterdir()):
        if pattern.fullmatch(child.name) and stat.S_ISDIR(plain(child).st_mode):
            yield child


def read_originals(root):
    files = {}
    originals = root / "originals"
    if not originals.exists() and not originals.is_symlink():
        return files
    plain(originals)
    for shard in originals.iterdir():
        if not re.fullmatch(r"[a-f0-9]{2}", shard.name) or not stat.S_ISDIR(plain(shard).st_mode):
            raise WindError(f"Unexpected original folder: {shard}")
        for path in shard.iterdir():
            name = path.relative_to(root).as_posix()
            info = plain(path)
            if not ASSET.fullmatch(name) or path.name[:2] != shard.name or not stat.S_ISREG(info.st_mode):
                raise WindError(f"Unexpected original file: {path}")
            files[name] = info
    return files


def regular(path):
    info = plain(path)
    if not stat.S_ISREG(info.st_mode):
        raise WindError(f"Expected regular file: {path}")
    return info


def read_bundle(path):
    files = read_originals(path)
    for name in ("complete.json", DB):
        files[name] = regular(path / name)
    data = json.loads((path / "complete.json").read_bytes())
    expected = {name: Path(name).name for name in files if ASSET.fullmatch(name)}
    checksums = data.get("files", {})
    if (data.get("schema_version") != 1 or set(checksums) != expected.keys() | {DB}
            or any(checksums[name] != value for name, value in expected.items())
            or not re.fullmatch(r"[a-f0-9]{64}", checksums[DB])):
        raise WindError(f"Backup manifest does not match its files: {path}")
    created = datetime.fromisoformat(data["created_at"])
    if created.utcoffset() is None:
        raise WindError(f"Backup has no timestamp offset: {path}")
    extras = {item.name for item in path.iterdir()} - {"originals", "complete.json", DB, ".retain"}
    return Snapshot(path, files, created, bool(extras) or (path / ".retain").exists()
                    or path.name.startswith("wind-map-bootstrap-"), data,
                    files["complete.json"].st_mtime_ns)


def read_review(path):
    provenance = path / "restored-from.json"
    verification = path.parent / "stage-verification.json"
    if provenance.is_file():
        restored_at = regular(provenance).st_mtime_ns
        if not isinstance(json.loads(provenance.read_bytes()).get("source"), str):
            raise WindError(f"Restore provenance has no source: {path}")
    elif verification.is_file():
        regular(verification)
        restored_at = 0
    else:
        return None
    if (path / MARKER).exists():
        # Plans are written before mutation. A failed retirement is surfaced for review.
        marker = json.loads((path / MARKER).read_bytes())
        if marker.get("status") != "complete":
            raise WindError(f"Previous review retirement did not complete: {path}")
        return None
    files = read_originals(path)
    for name in (DB, DB + "-wal", DB + "-shm"):
        item = path / name
        if item.exists() or item.is_symlink():
            files[name] = regular(item)
    if not files:
        return None
    if DB + "-wal" in files and files[DB + "-wal"].st_size:
        return None
    stamp = max(info.st_mtime for info in (*files.values(), plain(path)))
    pinned = (path / ".retain").exists() or (path.parent / ".retain").exists()
    return Snapshot(path, files, datetime.fromtimestamp(stamp, timezone.utc), pinned,
                    verified_at_ns=restored_at)


def choose_backups(backups, now):
    newest = sorted(backups, key=lambda item: (item.stamp, str(item.path)), reverse=True)
    keep = {item.path for item in newest if item.pinned or now - item.stamp < GRACE}
    for count, key in (
        (7, lambda day: day.date()),
        (4, lambda day: day.isocalendar()[:2]),
        (3, lambda day: (day.year, day.month)),
    ):
        seen = set()
        for item in newest:
            bucket = key(item.stamp.astimezone(KST))
            if bucket in seen:
                continue
            keep.add(item.path)
            seen.add(bucket)
            if len(seen) == count:
                break
    covered = set().union(*(item.assets for item in newest if item.path in keep))
    for item in newest:
        if item.assets - covered:
            keep.add(item.path)
            covered.update(item.assets)
    return keep


@contextmanager
def run_lock(path):
    with path.open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise WindError("Another wind map retention run is active") from exc
        yield


def inventory(runtime, work, backups):
    bundles = []
    reviews = []
    skipped = []

    def inspect(reader, path, result):
        try:
            item = reader(path)
            if item:
                result.append(item)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, WindError) as exc:
            skipped.append({"path": str(path), "reason": str(exc)})

    for path in children(backups, ROOT_BACKUP):
        inspect(read_bundle, path, bundles)
    for parent in [*children(runtime / "operator" / "batches", BATCH), *children(work, WORK)]:
        for name in ("backup-before", "backup-after", "before"):
            path = parent / name
            if path.exists():
                checked_root(path)
                inspect(read_bundle, path, bundles)
                if (parent / ".retain").exists() and bundles and bundles[-1].path == path:
                    bundles[-1].pinned = True
        for path in children(parent, REVIEW):
            inspect(read_review, path, reviews)
    return bundles, reviews, skipped


def same_file(info, current):
    return (info.st_size, info.st_mtime_ns, info.st_ino, info.st_dev) == (
        current.st_size, current.st_mtime_ns, current.st_ino, current.st_dev
    )


def retire(item, paths, now, report, covered, backed_up_databases):
    root = checked_root(item.path)
    pin = root / ".retain"
    if pin.exists() or (root.parent / ".retain").exists():
        return {"path": str(root), "reason": "pinned during run"}
    if item.manifest:
        if read_bundle(root).files.keys() != item.files.keys() or {
            child.name for child in root.iterdir()
        } - {"originals", "complete.json", DB}:
            return {"path": str(root), "reason": "backup layout changed after inventory"}
    elif now.timestamp() - plain(root).st_mtime < GRACE.total_seconds():
        return {"path": str(root), "reason": "review directory changed after inventory"}
    if item.manifest is None and (root / (DB + "-wal")).exists():
        if regular(root / (DB + "-wal")).st_size:
            return {"path": str(root), "reason": "SQLite WAL is active"}
    checked_parents = set()
    rechecked = []
    for name in paths:
        path = root / name
        if path.parent not in checked_parents:
            checked_root(path.parent)
            checked_parents.add(path.parent)
        before = item.files[name]
        if not same_file(before, regular(path)):
            return {"path": str(root), "reason": "changed after inventory"}
        if ASSET.fullmatch(name):
            if before.st_size != covered[name]:
                return {"path": str(root), "reason": f"original size differs: {name}"}
            # Bundle creation and restore both verify the content-addressed files.
            # Re-hash anything written at or after that verification boundary.
            if before.st_mtime_ns >= item.verified_at_ns:
                rechecked.append((path, name))
    if rechecked:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for (file_path, name), actual in zip(rechecked, pool.map(checksum, (p for p, _ in rechecked))):
                if actual != file_path.name:
                    return {"path": str(root), "reason": f"original checksum differs: {name}"}
    for name in paths:
        path = root / name
        if not same_file(item.files[name], regular(path)):
            return {"path": str(root), "reason": "changed during verification"}
    database_hash = None
    if DB in paths:
        if item.manifest and item.files[DB].st_mtime_ns < item.verified_at_ns:
            database_hash = item.manifest["files"][DB]
        else:
            database_hash = checksum(root / DB)
            if item.manifest and database_hash != item.manifest["files"][DB]:
                return {"path": str(root), "reason": "backup database checksum differs"}
            if item.manifest is None and database_hash not in backed_up_databases:
                return {"path": str(root), "reason": "review database has no byte-identical retained backup"}
    details = {"path": str(root), "retired_at": now.isoformat(), "database_sha256": database_hash,
               "files": sorted(paths), "bytes": sum(item.files[name].st_size for name in paths),
               "kind": "backup" if item.manifest else "review", "status": "planned"}
    report(details)
    if item.manifest is None:
        atomic_write(root / MARKER, canonical(details))
    for name in sorted(paths, key=lambda name: (name == "complete.json", name)):
        (root / name).unlink()
    if item.manifest is None:
        details["status"] = "complete"
        atomic_write(root / MARKER, canonical(details))
    else:
        originals = root / "originals"
        if originals.exists():
            for shard in originals.iterdir():
                shard.rmdir()
            originals.rmdir()
        root.rmdir()
    report({**details, "status": "complete"})
    return None


def maintain(runtime, review_work, *, apply=False, now=None):
    runtime = checked_root(runtime)
    work = checked_root(review_work)
    backups = checked_root(runtime.parent / "backups")
    if (runtime.name != "wind-map" or work.name != ".wind-map-work"
            or runtime.is_relative_to(work) or work.is_relative_to(runtime)):
        raise WindError("Expected separate wind-map and .wind-map-work roots")
    checked_root(runtime / "operator" / "batches")
    regular(runtime / DB)
    now = now or datetime.now(timezone.utc)
    if not apply:
        return _run(runtime, work, backups, now)
    state = runtime.parent / "wind-map-maintenance"
    state.mkdir(exist_ok=True)
    checked_root(state)
    with run_lock(state / "retention.lock"):
        try:
            result = _run(runtime, work, backups, now, state)
        except Exception as exc:
            atomic_write(state / "latest-error.json", canonical({"time": now.isoformat(), "error": str(exc)}))
            raise
        atomic_write(state / "latest.json", canonical(result))
        return result


def _run(runtime, work, backups, now, state=None):
    fresh = None
    if state is not None:
        day = now.astimezone(KST).strftime("%Y%m%d")
        fresh = backups / f"wind-map-retention-{day}"
        if not fresh.exists():
            with TemporaryDirectory(prefix=".new-backup-", dir=backups) as temporary:
                candidate = Path(temporary) / "verified"
                backup_live_bundle(runtime, candidate)
                candidate.rename(fresh)
        with TemporaryDirectory(prefix=".restore-test-", dir=state) as temporary:
            restore_bundle(fresh, Path(temporary) / "restored")

    bundles, reviews, skipped = inventory(runtime, work, backups)
    keep = choose_backups(bundles, now)
    kept = [item for item in bundles if item.path in keep]
    if state is not None:
        if fresh not in keep:
            raise WindError("Current recovery point was not inventoried")
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(verify_bundle, (item.path for item in kept if item.path != fresh)))
    covered = {asset: item.files[asset].st_size for item in kept for asset in item.assets}
    backed_up_databases = {item.manifest["files"][DB] for item in kept}
    actions = [(item, set(item.files)) for item in bundles if item.path not in keep]
    for item in reviews:
        if item.pinned or now - item.stamp < GRACE:
            continue
        if item.assets <= covered.keys():
            actions.append((item, set(item.files)))
        else:
            skipped.append({"path": str(item.path), "reason": "contains originals outside retained backups"})
    totals = {"backup": {"snapshots": 0, "bytes": 0}, "review": {"snapshots": 0, "bytes": 0}}
    journal = None if state is None else state / f"retention-{now:%Y%m%dT%H%M%S%fZ}.jsonl"

    def report(entry):
        with journal.open("ab") as stream:
            stream.write(canonical(entry))

    if state is not None:
        print(f"Verified restore and {len(kept)} retained backups. Checking {len(actions)} expiration candidates.",
              file=sys.stderr, flush=True)
    for index, (item, paths) in enumerate(actions, 1):
        if state is not None:
            if index % 25 == 0:
                print(f"Checking retention candidate {index}/{len(actions)}.", file=sys.stderr, flush=True)
            try:
                refusal = retire(item, paths, now, report, covered, backed_up_databases)
            except OSError as exc:
                skipped.append({"path": str(item.path), "reason": str(exc)})
                continue
            if refusal:
                skipped.append(refusal)
                continue
        group = totals["backup" if item.manifest else "review"]
        group["snapshots"] += 1
        group["bytes"] += sum(item.files[name].st_size for name in paths)
    return {"mode": "apply" if state else "plan", "time": now.isoformat(),
            "restored": str(fresh) if fresh else None, "kept_backups": [str(p) for p in sorted(keep)],
            "retired" if state else "eligible": totals, "skipped": skipped,
            "journal": str(journal) if journal and journal.exists() else None}
