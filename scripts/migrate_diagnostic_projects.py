"""Carry the two offline diagnostic stores from a stopped AAS into a fresh portable copy."""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager, ExitStack
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import uuid

DATABASES = (
    "datasets/diagnostic_workbench/projects.sqlite3",
    "datasets/user_csv_workspaces/user_csv_workspace.sqlite",
)
JOURNALS = ("-wal", "-journal")
STAGE = ".aas-project-migration"
MANIFEST = "transfer.json"


def _local(root, relative):
    path = root / relative
    if path.resolve() != path or path.is_symlink():
        raise ValueError("迁移路径中包含链接，请使用本机实际目录：" + str(path))
    return path


def _digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _stopped(*roots):
    for root in roots:
        if (root / ".aas-service.json").exists():
            raise ValueError("请先在该目录运行 Stop-AAS.cmd，再重新迁移：" + str(root))


def _windows_process_check(source, target):
    if os.name != "nt":
        return
    # Catch a portable Python server launched directly from a terminal, too.
    check = (
        "$ErrorActionPreference='Stop';$roots=@($env:AAS_TRANSFER_FROM,$env:AAS_TRANSFER_TO);"
        "foreach($p in (Get-CimInstance Win32_Process -Filter \"Name='python.exe' OR Name='pythonw.exe'\")){"
        "if($p.CommandLine -notmatch 'visualization_server(?:\\.py|(?:\\s|$))'){continue};"
        "foreach($r in $roots){$local=@('.python311\\python.exe','.python38\\python.exe','.venv\\Scripts\\python.exe')|"
        "ForEach-Object { Join-Path $r $_ };"
        "$entry=Join-Path $r 'scripts\\visualization_server.py';"
        "if($local -contains $p.ExecutablePath -or $p.CommandLine.Replace('/','\\').IndexOf($entry,[StringComparison]::OrdinalIgnoreCase) -ge 0){exit 3}}}"
    )
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", check],
                            env=dict(os.environ, AAS_TRANSFER_FROM=str(source), AAS_TRANSFER_TO=str(target)),
                            capture_output=True, timeout=45)
    if result.returncode == 3:
        raise ValueError("检测到诊断服务正在运行，请先停止新旧目录的服务。")
    if result.returncode:
        raise ValueError("无法核对 Windows 服务进程，请检查本机进程查询权限后重试。")


@contextmanager
def _exclusive(target):
    # OS releases this lock on process termination. Keeping the tiny lock file
    # avoids racing a waiting process through a different file at the same path.
    with _local(target, ".aas-project-migration.lock").open("a+b") as stream:
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("另一个项目迁移正在进行。") from exc
        yield


def _source_files(root):
    """Fingerprint both DBs and their durable journals as one stopped source."""
    state = {}
    for rel in DATABASES:
        for suffix in ("", *JOURNALS):
            path = _local(root, rel + suffix)
            if not path.exists():
                continue
            if not path.is_file():
                raise ValueError("源数据库路径不是文件：" + str(path))
            st = path.stat()
            state[rel + suffix] = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        if rel not in state and any(rel + suffix in state for suffix in JOURNALS):
            raise ValueError("源目录缺少数据库主文件：" + rel)
    return state


def _validate_stage(stage):
    allowed = {MANIFEST, MANIFEST + ".tmp"}
    for index in range(len(DATABASES)):
        for prefix in ("raw", "ready"):
            for suffix in ("", "-wal", "-shm", "-journal"):
                allowed.add(f"{prefix}-{index}.sqlite{suffix}")
    for item in stage.iterdir():
        if item.name not in allowed or not _local(stage, item.name).is_file():
            raise ValueError("迁移暂存目录包含未知文件，请使用新的解压目录。")


def _fresh(target, resume=()):
    if (target / "configs/.aas_admin.json").exists():
        raise ValueError("目标已初始化账号，请使用尚未启动的新解压目录。")
    for rel in DATABASES:
        path = _local(target, rel)
        if path.exists() and rel not in resume:
            raise ValueError("目标已包含用户工作，请使用新的解压目录：" + rel)
        if any(_local(target, rel + suffix).exists() for suffix in (*JOURNALS, "-shm")):
            raise ValueError("目标数据库含有活动日志，请保留该目录并使用新的解压目录。")


def _prepare(source, target, stage):
    observed = _source_files(source)
    rows = {}
    for index, rel in enumerate(DATABASES):
        if rel not in observed:
            continue
        raw = stage / f"raw-{index}.sqlite"
        ready = stage / f"ready-{index}.sqlite"
        # Recovery operates ONLY on a private copy. Never open the old root in
        # SQLite: even a read-only WAL reader can create/update shared memory.
        for suffix in ("", *JOURNALS):
            if rel + suffix in observed:
                shutil.copyfile(source / (rel + suffix), Path(str(raw) + suffix))
        with closing(sqlite3.connect(raw)) as frozen, closing(sqlite3.connect(ready)) as dest:
            frozen.backup(dest)
            dest.execute("PRAGMA journal_mode=DELETE")
            if dest.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or dest.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("数据库完整性检查失败：" + rel)
        for suffix in ("", "-wal", "-shm", "-journal"):
            Path(str(raw) + suffix).unlink(missing_ok=True)
        rows[rel] = _digest(ready)
    if not rows:
        raise ValueError("旧目录没有已保存的诊断项目或冻结检测工作区。")
    _stopped(source, target)
    if observed != _source_files(source):
        raise ValueError("复制期间源数据库发生变化，请停止旧服务后重试。")
    with ExitStack() as stack:
        dbs = {}
        for index, rel in enumerate(DATABASES):
            if rel in rows:
                dbs[rel] = stack.enter_context(closing(sqlite3.connect(stage / f"ready-{index}.sqlite")))
        _check_links(dbs.get(DATABASES[0]), dbs.get(DATABASES[1]))
    receipt = {"source": str(source), "databases": rows}
    with (stage / (MANIFEST + ".tmp")).open("w", encoding="utf-8") as out:
        json.dump(receipt, out, ensure_ascii=True)
        out.flush()
        os.fsync(out.fileno())
    (stage / (MANIFEST + ".tmp")).replace(stage / MANIFEST)
    return receipt


def _check_links(workbench, baseline):
    if baseline:
        if baseline.execute("SELECT value FROM v2_meta WHERE key='schema_version'").fetchone() != ("2",):
            raise ValueError("冻结检测工作区格式不兼容。")
    if not workbench:
        return
    workbench.execute("SELECT revision FROM workbench_history LIMIT 0")
    for raw, digest in workbench.execute("SELECT snapshot,snapshot_sha256 FROM workbench_projects"):
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("机理项目快照校验失败。")
        snapshot = json.loads(raw)
        if not isinstance(snapshot, dict):
            raise ValueError("机理项目快照格式无效。")
        report = snapshot.get("detection_report")
        if not report:
            continue
        row = baseline and baseline.execute(
            "SELECT r.report_sha256 FROM diagnostic_design_projects p JOIN diagnostic_design_runs r "
            "ON r.project_id=p.id WHERE p.id=? AND r.status='completed'", (report["detection_project_id"],)
        ).fetchone()
        if row != (report["report_sha256"],):
            raise ValueError("机理项目关联的冻结检测报告缺失或摘要不匹配。")


def _publish(ready, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Windows rename refuses an existing target. POSIX link gives the same
    # create-only guarantee before releasing the staging name.
    if os.name == "nt":
        ready.rename(destination)
    else:
        os.link(ready, destination)
        ready.unlink()


def migrate(source, target):
    source, target = Path(source).resolve(), Path(target).resolve()
    if target == source or source in target.parents or target in source.parents:
        raise ValueError("请选择两个彼此独立的新旧 AAS 安装目录。")
    if not (source / "portable-diagnostic.json").is_file() and not (source / "scripts/visualization_server.py").is_file():
        raise ValueError("请选择包含 Start-AAS.cmd 的旧 AAS 根目录。")
    marker = target / "portable-diagnostic.json"
    if not marker.is_file() or json.loads(marker.read_text(encoding="utf-8-sig")).get("scope") != "DIAGNOSTIC_PROJECTS_AND_BASELINE":
        raise ValueError("目标应为完整解压的新版 AAS 离线便携目录。")
    if (source / STAGE).exists():
        raise ValueError("旧安装自身有未完成的迁移，请先完成该迁移。")
    _stopped(source, target)
    stage = _local(target, STAGE)
    if not stage.exists():
        _fresh(target)
    _windows_process_check(source, target)
    with _exclusive(target):
        _stopped(source, target)
        if not stage.exists():
            _fresh(target)
            stage.mkdir()
        _validate_stage(stage)
        manifest = stage / MANIFEST
        if manifest.is_file():
            receipt = json.loads(manifest.read_text(encoding="utf-8"))
            if receipt["source"] != str(source):
                raise ValueError("请使用上次选择的旧目录完成尚未结束的迁移。")
        else:
            _fresh(target)
            for item in stage.iterdir():
                item.unlink()
            try:
                receipt = _prepare(source, target, stage)
            except BaseException:
                shutil.rmtree(stage)
                raise
        rows = receipt["databases"]
        if not rows or not set(rows).issubset(DATABASES):
            raise ValueError("迁移暂存记录无效，请使用新的解压目录。")
        _fresh(target, resume=rows)
        for index, rel in enumerate(DATABASES):
            if rel not in rows:
                continue
            _stopped(source, target)
            dest = _local(target, rel)
            if dest.exists():
                if _digest(dest) != rows[rel]:
                    raise ValueError("目标项目已经改变，已保留原文件：" + rel)
                continue
            ready = stage / f"ready-{index}.sqlite"
            if _digest(ready) != rows[rel]:
                raise ValueError("暂存数据库校验失败，请使用新的解压目录。")
            _publish(ready, dest)
        # Both databases are now in place; release the launcher as one rename.
        finished = target / (".aas-project-migrated-" + uuid.uuid4().hex)
        stage.rename(finished)
        shutil.rmtree(finished)
    return {"status": "MIGRATED", "databases": list(rows)}


def _pick_source():
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = ("Add-Type -AssemblyName System.Windows.Forms;"
              "$dialog=New-Object System.Windows.Forms.FolderBrowserDialog;"
              "$dialog.Description='请选择含 Start-AAS.cmd 的旧 AAS 根目录';$dialog.ShowNewFolderButton=$false;"
              "if($dialog.ShowDialog() -ne 'OK'){exit 2};"
              "[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false);[Console]::Write($dialog.SelectedPath)")
    choice = subprocess.run([str(powershell), "-STA", "-NoProfile", "-Command", script], capture_output=True)
    if choice.returncode or not choice.stdout:
        raise ValueError("未选择旧 AAS 目录，未执行迁移。")
    return choice.stdout.decode("utf-8-sig")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source")
    parser.add_argument("--target", required=True)
    args = parser.parse_args()
    try:
        result = migrate(args.source or _pick_source(), args.target)
    except (ValueError, OSError, sqlite3.Error, KeyError, subprocess.SubprocessError) as exc:
        print("迁移未完成：" + str(exc), file=sys.stderr)
        return 1
    print(json.dumps(result))
    if not args.source:
        print("项目迁移完成。请启动新目录中的 Start-AAS.cmd，创建新账号，然后打开已保存的项目。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
