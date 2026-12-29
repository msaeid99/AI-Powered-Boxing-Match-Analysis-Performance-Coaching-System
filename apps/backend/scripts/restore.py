"""Brings back a backup made with scripts.backup.

    uv run python -m scripts.restore                 (the newest backup)
    uv run python -m scripts.restore C:\\path\\backup.zip

THIS REPLACES EVERYTHING IN THE DATABASE. It asks first, and saves the current
state as another backup. Stop the server before (Ctrl + C); Docker stays open.
"""

import argparse
import tempfile
import zipfile
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

import config
import storage
from scripts import backup
from scripts.run_worker import stop_old_workers
from scripts.start import port_is_used

# All or nothing: if any line fails, the database stays as it was.
RESTORE = (
    "f=$(mktemp -d) && trap 'rm -rf $f' EXIT && cat > $f/dump && "
    "pg_restore --no-owner --no-acl -f $f/sql $f/dump && "
    "PGOPTIONS='-c lock_timeout=15s' "
    "psql -U postgres -d {database} -q -1 -v ON_ERROR_STOP=1 "
    "-c 'DROP SCHEMA public CASCADE' "
    "-c 'CREATE SCHEMA public AUTHORIZATION pg_database_owner' "
    "-f $f/sql > /dev/null"
)


def newest() -> Path:
    found = sorted(backup.FOLDER.glob("backup-*.zip"))
    if not found:
        raise SystemExit(f"There is no backup in {backup.FOLDER}")
    return found[-1]


def is_known_version(version: str) -> bool:
    scripts = ScriptDirectory.from_config(Config(str(backup.ROOT / "alembic.ini")))
    return version in {s.revision for s in scripts.walk_revisions()}


def restore_files(z: zipfile.ZipFile, files: list[dict]) -> None:
    there = {f["key"]: f["size"] for f in backup.stored_files()}
    for n, file in enumerate(files, 1):
        print(f"\r  File {n} of {len(files)}", end="", flush=True)
        if there.get(file["key"]) == file["size"] and "/original/" in file["key"]:
            continue  # a video never changes, so this one is still fine
        with z.open(f"files/{file['key']}") as f:
            storage.client.upload_fileobj(
                f,
                config.S3_BUCKET,
                file["key"],
                ExtraArgs={"ContentType": file["content_type"]},
            )
    if files:
        print()


def restore(path: Path, manifest: dict) -> None:
    with zipfile.ZipFile(path) as z:
        # Files first: if this fails, the database was not touched.
        restore_files(z, manifest["files"])
        with tempfile.TemporaryDirectory() as temp:
            dump = z.extract("database.dump", temp)
            with open(dump, "rb") as f:
                command = RESTORE.format(database=backup.DATABASE)
                backup.in_database_container("sh", "-c", command, stdin=f)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path, nargs="?")
    path = parser.parse_args().file or newest()

    if port_is_used():
        raise SystemExit("The server is running. Stop it first with Ctrl + C")
    print("Checking the backup:", path)
    manifest = backup.check(path)
    if not is_known_version(manifest["database_version"]):
        raise SystemExit(
            "This backup is from a newer version of the code. Update first"
        )

    print("\nThis REPLACES all accounts, matches and results with the backup.")
    if input("Type RESTORE to continue: ").strip() != "RESTORE":
        raise SystemExit("Nothing was changed")

    stop_old_workers()
    print("Saving the current state first...")
    print("  Saved:", backup.create(backup.FOLDER / "before-restore"))
    print("Restoring...")
    restore(path, manifest)

    # It also updates old tables and gives the worker its rights again.
    print("Done. Start everything: uv run python -m scripts.start")


if __name__ == "__main__":
    main()
