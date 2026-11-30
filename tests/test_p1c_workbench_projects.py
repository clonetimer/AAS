"""Local workbench snapshots, optimistic revisions and authenticated HTTP export."""
import copy
import json
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener

import pytest

from scripts.server import diagnostic_workbench_projects as projects
from tests.diagnostic_design_http_fixture import design_http_server
from tests.test_p1c_mechanism_workbench import payload, review_request, w

BASE = "/api/v2/diagnostic-design/mechanism-workbench/"


def save_request(source=None, reviewed=True):
    source = source if source is not None else payload()
    rr = review_request(source) if reviewed else None
    return {
        "schema": projects.SAVE, "project_id": None, "expected_revision": 0,
        "draft_input": source, "review_request": rr,
        "reviewed_plan_sha256": w.review(rr)["binding_sha256"] if rr else None,
        "evidence_binding_sha256": None, "design_binding_sha256": None,
    }


def next_save(request, saved):
    return {**request, "project_id": saved["project_id"], "expected_revision": saved["revision"]}


def test_partial_draft_no_extraction_or_unsolicited_provider(tmp_path, monkeypatch):
    source = payload()
    source.update(document="", authorized=False)
    source["metadata"].update(goal="", observations=[{"name": "", "unit": ""}], observable_confirmed=False)
    request = save_request(source, reviewed=False)
    monkeypatch.setattr(w, "review", lambda *args: pytest.fail("draft ran review"))
    project = projects.save_project(tmp_path, request)
    assert project["stage"] == "DRAFT" and project["revision"] == 1
    assert project["draft_input"] == source
    assert all(project[k] is None for k in ("review_request", "review", "evidence", "design", "detection_report"))
    assert projects.get_project(tmp_path, project["project_id"]) == project
    source["document"] = "未经授权原文"
    with pytest.raises(ValueError):
        projects.save_project(tmp_path, next_save(request, project))
    assert projects.get_project(tmp_path, project["project_id"]) == project


def test_isolation_review_invalidation_and_revision_history(tmp_path):
    request = save_request()
    a = projects.save_project(tmp_path, request)
    other = save_request(payload(goal="Compare both mechanisms."))
    b = projects.save_project(tmp_path, other)
    assert a["project_id"] != b["project_id"]
    assert len(projects.list_projects(tmp_path)["projects"]) == 2
    assert a["review"] == w.review(request["review_request"])
    changed = next_save(copy.deepcopy(request), a)
    changed["draft_input"]["metadata"]["goal"] += " Changed."
    with pytest.raises(ValueError):
        projects.save_project(tmp_path, changed)
    changed.update(review_request=None, reviewed_plan_sha256=None)
    updated = projects.save_project(tmp_path, changed)
    assert updated["revision"] == 2 and updated["stage"] == "DRAFT"
    assert [i["stage"] for i in updated["history"]] == ["REVIEWED", "DRAFT"]
    assert updated["history"][0]["reviewed_plan_sha256"] == a["review"]["binding_sha256"]
    assert updated["history"][1]["reviewed_plan_sha256"] is None
    assert projects.get_project(tmp_path, b["project_id"]) == b
    assert projects.list_projects(tmp_path)["projects"][0]["project_id"] == a["project_id"]


def test_simultaneous_updates_do_not_overwrite(tmp_path):
    request = save_request(reviewed=False)
    a = projects.save_project(tmp_path, request)
    def modify(goal):
        update = next_save(copy.deepcopy(request), a)
        update["draft_input"]["metadata"]["goal"] = goal
        try:
            return projects.save_project(tmp_path, update)["goal"]
        except projects.StaleRevision:
            return None
    with ThreadPoolExecutor(2) as workers:
        results = list(workers.map(modify, ["goal A", "goal B"]))
    saved = projects.get_project(tmp_path, a["project_id"])
    assert results.count(None) == 1 and saved["goal"] in results
    assert len(saved["history"]) == saved["revision"] == 2


@pytest.mark.parametrize("change", ["forged", "orphan", "extra", "wrong_type", "invalid_id"])
def test_invalid_save_does_not_persist(tmp_path, change):
    request = save_request(reviewed=change != "orphan")
    if change == "forged":
        request["design_binding_sha256"] = "f" * 64
    elif change == "orphan":
        request["evidence_binding_sha256"] = "a" * 64
    elif change == "extra":
        request["detection_report"] = {"final_used": True}
    elif change == "wrong_type":
        request["expected_revision"] = False
    else:
        request.update(project_id="../outside", expected_revision=1)
    with pytest.raises(ValueError):
        projects.save_project(tmp_path, request)
    assert projects.list_projects(tmp_path) == {"projects": []}


def test_http_auth_export_restart_stale_and_missing(tmp_path):
    def session(url):
        opener = build_opener(HTTPCookieProcessor())
        def fetch(path, body=None):
            request = Request(url + path, data=json.dumps(body).encode() if body is not None else None,
                              headers={"Content-Type": "application/json", "Origin": url})
            with opener.open(request) as response:
                return json.load(response), response.headers
        return fetch
    credentials = {"username":"fixture-admin","password":"Fixture-password-123"}
    body = save_request()
    with design_http_server(tmp_path) as (url, _):
        fetch = session(url)
        for path, data in ((BASE+"projects", None), (BASE+"project-save", body)):
            with pytest.raises(HTTPError) as exc:
                fetch(path, data)
            assert exc.value.code == 401
        fetch("/api/auth/setup", credentials)
        fetch("/api/auth/login", credentials)
        saved, _ = fetch(BASE+"project-save", body)
    with design_http_server(tmp_path) as (url, _):
        fetch = session(url)
        fetch("/api/auth/login", credentials)
        exported, headers = fetch(BASE+"project-export?id=" + saved["project_id"])
        assert exported == saved and "attachment" in headers["Content-Disposition"]
        assert exported == fetch(BASE+"project?id="+saved["project_id"])[0]
        update = next_save(body, saved)
        assert fetch(BASE+"project-save", update)[0]["revision"] == 2
        with pytest.raises(HTTPError) as stale:
            fetch(BASE+"project-save", update)
        assert stale.value.code == 409
        with pytest.raises(HTTPError) as missing:
            fetch(BASE+"project?id="+"0"*32)
        assert missing.value.code == 404


def test_listing_empty_and_reading_missing_do_not_create_db(tmp_path):
    assert projects.list_projects(tmp_path) == {"projects": []}
    with pytest.raises(projects.MissingProject):
        projects.get_project(tmp_path, "f"*32)
    assert not (tmp_path/"datasets").exists()


def test_history_integrity_checked_before_export_or_update(tmp_path):
    import sqlite3
    request = save_request()
    saved = projects.save_project(tmp_path, request)
    with sqlite3.connect(projects._database_path(tmp_path)) as db:
        db.execute("UPDATE workbench_history SET event=?", (b'{"revision":1}',))
    with pytest.raises(ValueError, match="版本历史"):
        projects.get_project(tmp_path, saved["project_id"])
    with pytest.raises(ValueError, match="版本历史"):
        projects.save_project(tmp_path, next_save(request, saved))


def test_real_receipts_join_only_the_review_that_produced_them(tmp_path, monkeypatch):
    import os
    from scripts.server import diagnostic_workbench_autogen as autogen
    from scripts.server import diagnostic_workbench_evidence as evidence
    from tests.test_p1c_workbench_evidence import req
    if not (os.environ.get("AAS_DISCOVERY_PROVIDER_ROOT") and os.environ.get("AAS_WORKBENCH_AUTOGEN_ROOT")):
        pytest.skip("exact DOR and autogen providers required")
    q = req()
    rr = q["review_request"]
    source = {key: rr[key] for key in w.BASE}
    request = save_request(source)
    preview = evidence.preview(tmp_path, q)
    numerical = evidence.run(tmp_path, {**q, "reviewed_preview_sha256": preview["binding_sha256"],
                                        "operator_review_confirmed": True})
    design = autogen.design(tmp_path, {
        "schema": autogen.REQUEST, "review_request": rr, "reviewed_plan_sha256": q["reviewed_plan_sha256"],
        "operator_design_confirmed": True,
    })
    for receipt in (numerical, design):
        projects.remember_receipt(tmp_path, receipt)
    assert not projects._database_path(tmp_path).exists()
    refs = {"evidence_binding_sha256": numerical["binding_sha256"], "design_binding_sha256": design["binding_sha256"]}
    wrong = {**save_request(payload(goal="A different investigation.")), **refs}
    with pytest.raises(ValueError, match="不同的审核计划"):
        projects.save_project(tmp_path, wrong)
    request.update(refs)
    created = projects.save_project(tmp_path, request)
    assert created["stage"] == "DESIGN_READY"
    assert created["evidence"] == numerical and created["design"] == design
    assert "csv_text" not in json.dumps(created)
    # A restarted service restores attached receipts from the saved project.
    monkeypatch.setattr(projects, "_PENDING", projects.OrderedDict())
    updated = projects.save_project(tmp_path, next_save(request, created))
    assert [event["design_binding_sha256"] for event in updated["history"]] == [design["binding_sha256"]]*2
    with pytest.raises(ValueError, match="未找到本次计算回执"):
        projects.save_project(tmp_path/"separate-install", request)


def test_lost_create_response_retry_keeps_one_initial_revision(tmp_path):
    request = {**save_request(), "project_id": "b"*32}
    with ThreadPoolExecutor(2) as workers:
        first, retry = list(workers.map(lambda _: projects.save_project(tmp_path, request), range(2)))
    assert first == retry
    assert first["project_id"] == request["project_id"] and first["revision"] == 1
    assert len(projects.list_projects(tmp_path)["projects"]) == 1
    for change in ({"design_binding_sha256": "0"*64}, {"draft_input": payload(goal="Changed.")}):
        with pytest.raises(projects.StaleRevision):
            projects.save_project(tmp_path, {**request, **change})
    updated = projects.save_project(tmp_path, next_save(request, first))
    assert updated["revision"] == 2
    with pytest.raises(projects.StaleRevision):
        projects.save_project(tmp_path, request)
    assert projects.get_project(tmp_path, first["project_id"]) == updated
