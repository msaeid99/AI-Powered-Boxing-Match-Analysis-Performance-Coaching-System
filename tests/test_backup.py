"""The database part needs Docker, so here it is replaced by a small file."""

import zipfile

import pytest
from test_uploads import s3  # noqa: F401  (a pretend video storage)

import storage
from scripts import backup, restore

VIDEO, RESULT = "matches/1/original/a.mp4", "matches/1/jobs/2/S10.json"


@pytest.fixture()
def saved(s3, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(storage, "client", s3)
    monkeypatch.setattr(backup, "dump_database", lambda path: path.write_bytes(b"db"))
    monkeypatch.setattr(backup, "database_version", lambda: "e41c7d9a2b58")
    storage.write(VIDEO, b"video" * 1000, "video/mp4")
    storage.write(RESULT, b"{}", "application/json")
    return backup.create(tmp_path)


def test_files_come_back(saved, monkeypatch):
    manifest = backup.check(saved)
    assert {VIDEO, RESULT} <= {f["key"] for f in manifest["files"]}
    storage.delete(VIDEO)
    storage.write(RESULT, b"[]", "application/json")  # changed, but the same size

    database = []
    monkeypatch.setattr(
        backup,
        "in_database_container",
        lambda *command, stdin: database.append(stdin.read()),
    )
    restore.restore(saved, manifest)
    assert storage.read(VIDEO) == b"video" * 1000
    assert storage.read(RESULT) == b"{}"
    assert database == [b"db"]


def test_damaged_backups_are_refused(saved, tmp_path):
    data = bytearray(saved.read_bytes())
    data[data.index(b"videovideo")] ^= 1
    changed, cut, other = (tmp_path / n for n in ("changed", "cut", "other"))
    changed.write_bytes(data)
    cut.write_bytes(data[:3000])
    with zipfile.ZipFile(other, "w") as z:
        z.writestr("hello.txt", "x")
    for path in (changed, cut, other, tmp_path / "missing"):
        with pytest.raises(SystemExit, match="damaged"):
            backup.check(path)


def test_failed_backup_leaves_no_file(saved, monkeypatch, tmp_path):
    def broken(path):
        raise SystemExit("Docker is off")

    monkeypatch.setattr(backup, "dump_database", broken)
    folder = tmp_path / "new"
    with pytest.raises(SystemExit):
        backup.create(folder)
    assert list(folder.iterdir()) == []


def test_known_versions():
    assert restore.is_known_version("e41c7d9a2b58")
    assert not restore.is_known_version("from-the-future")
