"""Saves the database and all videos into one zip file.

    uv run python -m scripts.backup
    uv run python -m scripts.backup --to D:\\backups      (for example a USB disk)

Docker must be running. The server may keep running. To get everything back, see
scripts/restore.py. The file has private data (emails, videos): do not share it.
"""

import argparse
import json
import shutil
import subprocess
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from sqlalchemy.engine import make_url

import config
import storage

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT.parent / "backend-backups"  # next to the project, so never in Git
FORMAT = 1
DATABASE = make_url(config.DATABASE_URL).database


def in_database_container(*command: str, **options) -> subprocess.CompletedProcess:
    """The PostgreSQL tools in the container always have the right version."""
    docker = ["docker", "compose", "exec", "-T", "db", *command]
    try:
        done = subprocess.run(docker, cwd=ROOT, stderr=subprocess.PIPE, **options)
    except FileNotFoundError:
        raise SystemExit("Docker is not installed") from None
    if done.returncode:
        text = done.stderr.decode(errors="replace").strip()[-500:]
        raise SystemExit(f"The database command failed. Is Docker running?\n{text}")
    return done


def dump_database(target: Path) -> None:
    # Without rights and owners, so that it also works on another computer.
    with target.open("wb") as f:
        in_database_container(
            "pg_dump", "-U", "postgres", "-d", str(DATABASE),
            "--format=custom", "--no-owner", "--no-acl",
            stdout=f,
        )  # fmt: skip


def database_version() -> str:
    query = "SELECT version_num FROM alembic_version"
    done = in_database_container(
        "psql", "-U", "postgres", "-d", str(DATABASE), "-tAc", query,
        stdout=subprocess.PIPE,
    )  # fmt: skip
    return done.stdout.decode().strip()


def stored_files() -> list[dict]:
    pages = storage.client.get_paginator("list_objects_v2").paginate(
        Bucket=config.S3_BUCKET
    )
    return [
        {"key": item["Key"], "size": item["Size"]}
        for page in pages
        for item in page.get("Contents", [])
    ]


def create(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"backup-{datetime.now():%Y-%m-%d_%H-%M-%S}.zip"
    unfinished = target.with_suffix(".part")
    try:
        with tempfile.TemporaryDirectory() as temp:
            # The database first: every video it mentions is then already stored.
            dump = Path(temp) / "database.dump"
            version = database_version()
            dump_database(dump)
            files = stored_files()

            needed = dump.stat().st_size + sum(f["size"] for f in files)
            if shutil.disk_usage(folder).free < needed * 1.05:
                raise SystemExit(
                    f"Not enough free space. Needed: {needed / 1e6:.0f} MB"
                )

            # Videos are already compressed, so they are only packed together.
            with zipfile.ZipFile(unfinished, "w", zipfile.ZIP_STORED) as z:
                z.write(dump, "database.dump")
                saved = []
                for n, file in enumerate(files, 1):
                    print(f"\r  File {n} of {len(files)}", end="", flush=True)
                    try:
                        answer = storage.client.get_object(
                            Bucket=config.S3_BUCKET, Key=file["key"]
                        )
                    except storage.client.exceptions.NoSuchKey:
                        continue  # deleted while we were working
                    with z.open(f"files/{file['key']}", "w", force_zip64=True) as out:
                        shutil.copyfileobj(answer["Body"], out, 1024 * 1024)
                    saved.append({**file, "content_type": answer["ContentType"]})
                if files:
                    print()
                manifest = {
                    "format": FORMAT,
                    "database_version": version,
                    "files": saved,
                }
                z.writestr("manifest.json", json.dumps(manifest, indent=2))
        check(unfinished)
        unfinished.rename(target)
    finally:
        unfinished.unlink(missing_ok=True)
    return target


def check(path: Path) -> dict:
    """Reads the whole file and makes sure nothing in it is damaged or missing."""
    try:
        with zipfile.ZipFile(path) as z:
            manifest = json.loads(z.read("manifest.json"))
            sizes = {i.filename: i.file_size for i in z.infolist()}
            complete = (
                manifest["format"] == FORMAT
                and sizes.get("database.dump")
                and all(
                    sizes.get(f"files/{f['key']}") == f["size"]
                    for f in manifest["files"]
                )
            )
            if not complete or z.testzip():
                raise ValueError
            return manifest
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        raise SystemExit(f"This backup is damaged or not a backup: {path}") from None


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--to", type=Path, default=FOLDER, help="the folder to use")
    print("Saving the database and videos...")
    result = create(parser.parse_args().to)
    print(f"Backup is ready and checked ({result.stat().st_size / 1e6:.0f} MB):")
    print(result)
