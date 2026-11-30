import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from scripts import migrate_diagnostic_projects as transfer


def installations(tmp_path):
    source, target = (tmp_path / name for name in ("旧 AAS", "新 AAS"))
    for root in (source, target):
        root.mkdir()
        (root / "portable-diagnostic.json").write_text('{"scope":"DIAGNOSTIC_PROJECTS_AND_BASELINE"}')
    return source, target


def make_databases(root):
    work, frozen = [root / path for path in transfer.DATABASES]
    for path in (work, frozen):
        path.parent.mkdir(parents=True)
    snapshot = json.dumps({"detection_report": {"detection_project_id": "freeze01", "report_sha256": "abc"}}).encode()
    with closing(sqlite3.connect(work)) as db, db:
        db.execute("CREATE TABLE workbench_projects (snapshot BLOB, snapshot_sha256 TEXT)")
        db.execute("CREATE TABLE workbench_history (revision INTEGER)")
        db.execute("INSERT INTO workbench_projects VALUES (?,?)", (snapshot, hashlib.sha256(snapshot).hexdigest()))
    with closing(sqlite3.connect(frozen)) as db, db:
        db.execute("CREATE TABLE v2_meta (key TEXT, value TEXT)")
        db.execute("INSERT INTO v2_meta VALUES ('schema_version','2')")
        db.execute("CREATE TABLE diagnostic_design_projects (id TEXT)")
        db.execute("INSERT INTO diagnostic_design_projects VALUES ('freeze01')")
        db.execute("CREATE TABLE diagnostic_design_runs (project_id TEXT,status TEXT,report_sha256 TEXT)")
        db.execute("INSERT INTO diagnostic_design_runs VALUES ('freeze01','completed','abc')")
    return work, frozen


def test_carry_forward_wal_and_leave_old_source_secrets_untouched(tmp_path):
    old, new = installations(tmp_path)
    work, frozen = make_databases(old)
    (old / "configs").mkdir()
    (old / "configs/.aas_admin.json").write_text("source-only secret")
    with closing(sqlite3.connect(work)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("INSERT INTO workbench_history VALUES(7)")
        writer.commit()
        before = {p: p.read_bytes() for p in old.rglob("*") if p.is_file()}
        result = transfer.migrate(old, new)
        assert {p: p.read_bytes() for p in old.rglob("*") if p.is_file()} == before
    assert result["status"] == "MIGRATED" and len(result["databases"]) == 2
    with closing(sqlite3.connect(new / work.relative_to(old))) as db:
        assert db.execute("SELECT revision FROM workbench_history").fetchall() == [(7,)]
    assert (new / frozen.relative_to(old)).is_file()
    assert not (new / "configs/.aas_admin.json").exists()
    with pytest.raises(ValueError):
        transfer.migrate(old, new)


def test_refuse_in_use_existing_work_incomplete_links_and_self_copy(tmp_path):
    old, new = installations(tmp_path)
    work, frozen = make_databases(old)
    for root in (old, new):
        marker = root / ".aas-service.json"
        marker.write_text("{}")
        with pytest.raises(ValueError):
            transfer.migrate(old, new)
        marker.unlink()
    with pytest.raises(ValueError):
        transfer.migrate(old, old)
    occupied = new / frozen.relative_to(old)
    occupied.parent.mkdir(parents=True)
    occupied.write_bytes(b"user work")
    with pytest.raises(ValueError):
        transfer.migrate(old, new)
    assert occupied.read_bytes() == b"user work" and not (new / work.relative_to(old)).exists()
    occupied.unlink()
    frozen.unlink()
    with pytest.raises(ValueError):
        transfer.migrate(old, new)
    assert not (new / work.relative_to(old)).exists()


def test_can_finish_interrupted_publication_without_replacing_first_database(tmp_path, monkeypatch):
    old, new = installations(tmp_path)
    work, frozen = make_databases(old)
    real_publish = transfer._publish

    def interrupt(ready, destination):
        if destination.name == frozen.name:
            raise OSError("simulated process interruption")
        real_publish(ready, destination)

    monkeypatch.setattr(transfer, "_publish", interrupt)
    with pytest.raises(OSError, match="interruption"):
        transfer.migrate(old, new)
    first = new / work.relative_to(old)
    before = first.stat().st_mtime_ns, first.read_bytes()
    assert not (new / frozen.relative_to(old)).exists()
    monkeypatch.setattr(transfer, "_publish", real_publish)
    transfer.migrate(old, new)
    assert (first.stat().st_mtime_ns, first.read_bytes()) == before
    assert not (new / ".aas-project-migration").exists()


def test_old_frozen_only_installation(tmp_path):
    old, new = installations(tmp_path)
    work, frozen = make_databases(old)
    work.unlink()
    assert transfer.migrate(old, new)["databases"] == [frozen.relative_to(old).as_posix()]


def test_interrupted_copy_never_replaces_a_changed_target(tmp_path, monkeypatch):
    old, new = installations(tmp_path)
    work, frozen = make_databases(old)
    real_publish = transfer._publish

    def interrupt(ready, destination):
        if destination.name == frozen.name:
            raise OSError("simulated interruption")
        real_publish(ready, destination)

    monkeypatch.setattr(transfer, "_publish", interrupt)
    with pytest.raises(OSError):
        transfer.migrate(old, new)
    first = new / work.relative_to(old)
    first.write_bytes(b"externally changed after interruption")
    monkeypatch.setattr(transfer, "_publish", real_publish)
    with pytest.raises(ValueError, match="目标项目已经改变"):
        transfer.migrate(old, new)
    assert first.read_bytes() == b"externally changed after interruption"
    assert not (new / frozen.relative_to(old)).exists()
