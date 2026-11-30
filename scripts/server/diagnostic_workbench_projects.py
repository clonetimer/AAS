"""Operator-saved local workbench projects and receipts from the existing offline workflows."""
from collections import OrderedDict
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from threading import Lock
import time
import uuid

from scripts.server import diagnostic_mechanism_workbench as workbench
from scripts.server import diagnostic_workbench_autogen as autogen
from scripts.server import diagnostic_workbench_evidence as evidence
from scripts.server.diagnostic_document_retrieval import MAX_DOCUMENT_CHARS
from scripts.server.diagnostic_mechanism_planner import digest

SAVE = "AAS-WORKBENCH-PROJECT-SAVE/1"
PROJECT = "AAS-WORKBENCH-PROJECT/1"
SUMMARY_KEYS = ("project_id", "revision", "created_at", "updated_at", "stage", "equipment", "goal")
SAVE_FIELDS = {"schema", "project_id", "expected_revision", "draft_input", "review_request",
               "reviewed_plan_sha256", "evidence_binding_sha256", "design_binding_sha256"}
HEX_ID = re.compile(r"[0-9a-f]{32}\Z")
HEX_DIGEST = re.compile(r"[0-9a-f]{64}\Z")

# Unsaved provider results stay in process memory. A browser sends only their digest.
# Expired entries can be regenerated; a project's saved receipts survive service restarts.
_PENDING = OrderedDict()
_PENDING_LOCK = Lock()
PENDING_TTL = 3600
PENDING_BYTE_LIMIT = 16 * 1024 * 1024
PENDING_COUNT_LIMIT = 64


class StaleRevision(ValueError):
    """The caller has edited a superseded project revision."""


class MissingProject(ValueError):
    """The requested project does not exist in this installation."""


def _database_path(root):
    return Path(root) / "datasets" / "diagnostic_workbench" / "projects.sqlite3"


@contextmanager
def _transaction(root, write=False):
    path = _database_path(root)
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
    elif not path.is_file():
        yield None
        return
    # Read/list/export of a fresh installation must not create a project database.
    uri = path.resolve().as_uri() + ("?mode=rwc" if write else "?mode=ro")
    with closing(sqlite3.connect(uri, uri=True, timeout=30)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        if write:
            db.execute("""CREATE TABLE IF NOT EXISTS workbench_projects (
                project_id TEXT PRIMARY KEY, revision INTEGER NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL, stage TEXT NOT NULL,
                equipment TEXT NOT NULL, goal TEXT NOT NULL,
                snapshot BLOB NOT NULL, snapshot_sha256 TEXT NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS workbench_history (
                project_id TEXT NOT NULL REFERENCES workbench_projects(project_id),
                revision INTEGER NOT NULL, event BLOB NOT NULL,
                PRIMARY KEY(project_id,revision)
            )""")
        elif not db.execute("SELECT 1 FROM sqlite_master WHERE name='workbench_projects'").fetchone():
            # The first writer may not have committed its schema yet.
            yield None
            return
        yield db


def _prune_pending(now):
    while _PENDING and next(iter(_PENDING.values()))[0] <= now:
        _PENDING.popitem(last=False)


def remember_receipt(root, result):
    """Called only with a successfully returned P1/P2 result, never with user JSON."""
    key = (Path(root).resolve(), result["schema"], result["binding_sha256"])
    raw = autogen.encode(result)
    with _PENDING_LOCK:
        now = time.monotonic()
        _prune_pending(now)
        _PENDING.pop(key, None)
        _PENDING[key] = (now + PENDING_TTL, raw)
        size = sum(len(entry[1]) for entry in _PENDING.values())
        while len(_PENDING) > PENDING_COUNT_LIMIT or size > PENDING_BYTE_LIMIT:
            _, (_, removed) = _PENDING.popitem(last=False)
            size -= len(removed)
    return result


def _receipt(root, saved, field, schema, reference, reviewed_sha):
    if reference is None:
        return None
    if type(reference) is not str or not HEX_DIGEST.fullmatch(reference):
        raise ValueError("工作台回执编号无效")
    old = saved.get(field) if saved else None
    if old and old["binding_sha256"] == reference:
        result = old
    else:
        with _PENDING_LOCK:
            _prune_pending(time.monotonic())
            entry = _PENDING.get((Path(root).resolve(), schema, reference))
        if entry is None:
            raise ValueError("未找到本次计算回执，请重新执行相应的离线规划或算法设计后保存")
        result = json.loads(entry[1])
    if (result["schema"] != schema or result["binding"]["reviewed_plan_sha256"] != reviewed_sha
            or result["binding_sha256"] != digest(result["binding"])):
        raise ValueError("离线计算或算法设计回执属于不同的审核计划，请重新审核")
    return result


def _identifier(value):
    if type(value) is not str or not HEX_ID.fullmatch(value):
        raise ValueError("诊断项目编号无效")


def _revision(value, minimum=0):
    if type(value) is not int or not minimum <= value < 2**63:
        raise ValueError("诊断项目版本无效")


def _draft_input(source):
    # Incomplete text and unconfirmed channels are meaningful in a draft.
    if (not isinstance(source, dict) or set(source) != workbench.BASE
            or source["schema"] != workbench.REQUEST or type(source["authorized"]) is not bool):
        raise ValueError("项目输入格式无效")
    meta = source["metadata"]
    limits = {"equipment": 120, "goal": 1200, "time_column": 128, "context_column": 128, "label_column": 128}
    if not isinstance(meta, dict) or set(meta) != set(limits) | {"observable_confirmed", "observations"}:
        raise ValueError("项目仅接收设备、目标及观测参量配置")
    def check_text(value, maximum):
        if not isinstance(value, str) or len(value) > maximum or "\x00" in value:
            raise ValueError("项目文本或参量超限或格式无效")
    check_text(source["document"], MAX_DOCUMENT_CHARS)
    if source["document"].strip() and not source["authorized"]:
        raise ValueError("保存设备资料前请确认资料处理授权")
    for key, limit in limits.items():
        if key in ("context_column", "label_column") and meta[key] is None:
            continue
        check_text(meta[key], limit)
    if not any(x.strip() for x in (meta["equipment"], meta["goal"], source["document"])):
        raise ValueError("请填写设备名称、研究目标或已授权的资料原文后保存")
    channels = meta["observations"]
    if type(meta["observable_confirmed"]) is not bool or not isinstance(channels, list) or len(channels) > 24:
        raise ValueError("观测参量格式无效")
    for channel in channels:
        if not isinstance(channel, dict) or set(channel) != {"name", "unit"}:
            raise ValueError("观测参量仅接收名称和单位")
        check_text(channel["name"], 128)
        check_text(channel["unit"], 40)
    return source


def _load(db, project_id, *, missing_ok=False):
    if db is None:
        raise MissingProject("诊断项目不存在")
    row = db.execute("SELECT * FROM workbench_projects WHERE project_id=?", (project_id,)).fetchone()
    if row is None:
        if missing_ok:
            return None
        raise MissingProject("诊断项目不存在")
    if hashlib.sha256(row["snapshot"]).hexdigest() != row["snapshot_sha256"]:
        raise ValueError("诊断项目内容完整性核验失败")
    project = json.loads(row["snapshot"])
    history = db.execute("SELECT event FROM workbench_history WHERE project_id=? ORDER BY revision", (project_id,))
    events = [json.loads(item["event"]) for item in history]
    if (any(row[key] != project.get(key) for key in SUMMARY_KEYS)
            or not events or len(events) != row["revision"]
            or any(event.get("revision") != i for i, event in enumerate(events, 1))
            or events[-1] != _event(project, row["snapshot_sha256"])):
        raise ValueError("诊断项目版本历史与当前保存内容不一致")
    project["history"] = events
    return project


def _stage(project):
    for field, stage in (("detection_report", "DETECTION_REPORTED"), ("design", "DESIGN_READY"),
                         ("evidence", "EVIDENCE_READY"), ("review", "REVIEWED")):
        if project[field] is not None:
            return stage
    return "DRAFT"


def _check_revision(project, expected):
    if project["revision"] != expected:
        raise StaleRevision("诊断项目已更新，请重新打开最新版本后再保存")


def _event(project, checksum):
    event = {key: project[key] for key in ("revision", "updated_at", "stage")}
    event["input_sha256"] = digest(project["draft_input"])
    for name, field in (("reviewed_plan_sha256", "review"), ("evidence_binding_sha256", "evidence"),
                        ("design_binding_sha256", "design")):
        event[name] = project[field]["binding_sha256"] if project[field] else None
    event["detection_report_sha256"] = digest(project["detection_report"]) if project["detection_report"] else None
    event["snapshot_sha256"] = checksum
    return event


def _commit(db, project):
    project.pop("history", None)
    project["revision"] += 1
    project["updated_at"] = datetime.now(timezone.utc).isoformat()
    project["stage"] = _stage(project)
    raw = autogen.encode(project)
    checksum = hashlib.sha256(raw).hexdigest()
    db.execute("""
        INSERT INTO workbench_projects VALUES (?,?,?,?,?,?,?,?,?)
        ON CONFLICT(project_id) DO UPDATE SET
        revision=excluded.revision, updated_at=excluded.updated_at, stage=excluded.stage,
        equipment=excluded.equipment, goal=excluded.goal, snapshot=excluded.snapshot,
        snapshot_sha256=excluded.snapshot_sha256
    """, tuple(project[key] for key in SUMMARY_KEYS) + (raw, checksum))
    event = _event(project, checksum)
    db.execute("INSERT INTO workbench_history VALUES (?,?,?)", (project["project_id"], project["revision"], autogen.encode(event)))
    return _load(db, project["project_id"])


def _initial_retry(body, saved):
    if saved["revision"] == 1:
        # These fields reconstruct the exact initial request, including which
        # optional receipts were supplied. No rerun or live receipt cache needed.
        event = saved["history"][0]
        original = {
            "schema": SAVE, "project_id": saved["project_id"], "expected_revision": 0,
            "draft_input": saved["draft_input"], "review_request": saved["review_request"],
            "reviewed_plan_sha256": event["reviewed_plan_sha256"],
            "evidence_binding_sha256": event["evidence_binding_sha256"],
            "design_binding_sha256": event["design_binding_sha256"],
        }
        if digest(original) == digest(body):
            return saved
    raise StaleRevision("诊断项目已保存且内容或版本已变化，请打开项目核对")


def _review_for_save(body):
    source = body["draft_input"]
    rr, reviewed_sha = body["review_request"], body["reviewed_plan_sha256"]
    if rr is None:
        if any(body[key] is not None for key in ("reviewed_plan_sha256", "evidence_binding_sha256", "design_binding_sha256")):
            raise ValueError("资料草稿不能附加未经当前计划审核的回执")
        review = None
    else:
        if not isinstance(rr, dict) or any(rr.get(key) != value for key, value in source.items()):
            raise ValueError("项目资料或参量已变化，请重新提取和审核")
        review = workbench.review(rr)
        if review["binding_sha256"] != reviewed_sha:
            raise ValueError("机理审核计划不匹配，请重新审核")
    return review


def save_project(root, body):
    if not isinstance(body, dict) or set(body) != SAVE_FIELDS or body["schema"] != SAVE:
        raise ValueError("诊断项目保存请求无效")
    project_id, expected = body["project_id"], body["expected_revision"]
    _revision(expected)
    if project_id is None:
        if expected != 0:
            raise ValueError("新项目必须从初始版本保存")
    else:
        _identifier(project_id)
    with _transaction(root, write=True) as db:
        old = _load(db, project_id, missing_ok=expected == 0) if project_id else None
        if old:
            if expected == 0:
                return _initial_retry(body, old)
            _check_revision(old, expected)
        source = _draft_input(body["draft_input"])
        review = _review_for_save(body)
        rr, reviewed_sha = body["review_request"], body["reviewed_plan_sha256"]
        design = _receipt(root, old, "design", autogen.RESULT, body["design_binding_sha256"], reviewed_sha)
        evidence_result = _receipt(root, old, "evidence", evidence.RESULT, body["evidence_binding_sha256"], reviewed_sha)
        report = None
        if old and old["design"] and design and old["design"]["binding_sha256"] == design["binding_sha256"]:
            report = old["detection_report"]
        project = {
            "schema": PROJECT, "project_id": project_id or uuid.uuid4().hex, "revision": expected,
            "created_at": old["created_at"] if old else datetime.now(timezone.utc).isoformat(),
            "equipment": source["metadata"]["equipment"], "goal": source["metadata"]["goal"],
            "draft_input": source, "review_request": rr, "review": review, "evidence": evidence_result,
            "design": design, "detection_report": report,
        }
        return _commit(db, project)


def update_detection(root, project_id, expected_revision, design_binding_sha256, detection_report):
    """Internal handoff from the verifier of the frozen AAS project and terminal run."""
    _identifier(project_id)
    _revision(expected_revision, 1)
    with _transaction(root, write=True) as db:
        project = _load(db, project_id)
        _check_revision(project, expected_revision)
        design = project["design"]
        if not design or design["binding_sha256"] != design_binding_sha256:
            raise ValueError("检测基线与当前诊断项目的设计回执不匹配")
        project["detection_report"] = detection_report
        return _commit(db, project)


def get_project(root, project_id):
    _identifier(project_id)
    with _transaction(root) as db:
        return _load(db, project_id)


def list_projects(root):
    with _transaction(root) as db:
        if db is None:
            return {"projects": []}
        rows = db.execute("""SELECT project_id, revision, created_at, updated_at, stage, equipment, goal
                             FROM workbench_projects ORDER BY updated_at DESC, project_id""")
        return {"projects": [dict(row) for row in rows]}
