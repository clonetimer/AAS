"""P2-A numerical model, single FINAL selection, new-file replay and export."""
from __future__ import annotations
import csv,io,json,sqlite3,zipfile
import pytest
from scripts.server import diagnostic_design_p0 as p0,diagnostic_design_p1 as p1,diagnostic_design_p2 as p2
from tests.test_diagnostic_design_p1b import relation_csv,freeze_relation
from tests.test_diagnostic_design_p1 import require_runtime,wait
from tests.diagnostic_design_http_fixture import design_http_server

def run_design(root,app):
    a=freeze_relation(root,relation_csv())
    task=p1.start(app,a["id"])
    t=wait(app,task["task_id"]);assert t["status"]=="completed",t
    d=p1.get_run(root,a["id"])["report"]
    assert len(d["saved_candidates"])==4 and d["model_saved"]
    assert all(x["parity_rows"]==164 for x in d["saved_candidates"])
    assert d["recommendation"]["candidate"]=="pca_residual"
    return a,d

def replay_bytes():
    original=list(csv.reader(io.StringIO(relation_csv().decode())))
    rows=[original[0]]+original[339:349]
    # Deliberately replay a portion of known historical data to verify
    # score reproduction, not to measure independent accuracy.
    for i,r in enumerate(rows[1:]):
        r[-1]="invalid_label_not_read"
        if i==9:r[3]="unseen_mode"
    out=io.StringIO();csv.writer(out,lineterminator="\n").writerows(rows)
    return out.getvalue().encode()

def test_actual_frozen_final_replay_export_and_reopen(tmp_path):
    require_runtime()
    history=tmp_path/"datasets/aas_telemetry_v2.sqlite";history.parent.mkdir(parents=True);history.write_bytes(b"protected-history")
    with design_http_server(tmp_path) as (_,app):
        a,d=run_design(tmp_path,app);pid=a["id"]
        with pytest.raises(ValueError,match="确认"):p2.start_final(app,pid,"pca_residual",False)
        with pytest.raises(ValueError,match="先"):p2.export_model(tmp_path,pid)
        with pytest.raises(ValueError,match="先"):p2.start_replay(app,pid,replay_bytes(),"new.csv",{},True)
        model=p2._model(tmp_path,pid,"pca_residual")[2];digest=p0._digest(model)
        accepted=p2.start_final(app,pid,"pca_residual",True)
        t=wait(app,accepted["task_id"]);assert t["status"]=="completed",t
        locked=p2.status(tmp_path,pid,app)["final"]
        assert locked["candidate"]=="pca_residual" and locked["model_sha256"]==digest
        assert locked["selection_origin"]=="DEV_RECOMMENDATION"
        final=locked["report"]
        assert final["role"]=="FINAL" and final["metrics"]["rows"]==70
        assert [r["id"] for r in final["rows"]]==list(range(411,481))
        assert final["fit_calls"]==final["calibration_fit_calls"]==0 and final["production_qualified"] is False
        assert final["metrics"]["known_abnormal"]==70
        assert final["metrics"]["false_alarm_rate_supported"] is None
        with pytest.raises(ValueError):p2.start_final(app,pid,"pca_residual",True)
        with pytest.raises(ValueError):p2.start_final(app,pid,"mechanism_residual",True)
        assert p1.get_run(tmp_path,pid)["report"]==d
        z=zipfile.ZipFile(io.BytesIO(p2.export_model(tmp_path,pid)))
        assert set(z.namelist())=={"model.json","model-card.json","README.txt","SHA256SUMS.txt"}
        for line in z.read("SHA256SUMS.txt").decode().splitlines():
            sha,name=line.split("  ",1);assert p0._sha(z.read(name))==sha
        assert p0._digest(json.loads(z.read("model.json")))==digest
        card=json.loads(z.read("model-card.json"));assert card["production_qualified"] is False
        assert card["model_sha256"]==digest and card["final_metrics"]==final["metrics"]
        with pytest.raises(ValueError,match="确认"):p2.start_replay(app,pid,replay_bytes(),"new.csv",{},False)
        with pytest.raises(ValueError,match="缺少"):p2.start_replay(app,pid,b"time_s,rw_speed\n1,0\n2,1\n","bad.csv",{},True)
        job=p2.start_replay(app,pid,replay_bytes(),"new.csv",{},True)
        t=wait(app,job["task_id"]);assert t["status"]=="completed",t
        r=p2.replay_result(tmp_path,pid,job["replay_id"])["report"]
        assert r["role"]=="REPLAY" and r["model_sha256"]==digest and r["fit_calls"]==r["calibration_fit_calls"]==0
        assert r["metrics"]["rows"]==10 and r["metrics"]["unknown"]==10
        assert r["metrics"]["false_alarms"] is None and r["metrics"]["misses"] is None
        assert r["rows"][-1]["decision"]=="UNRESOLVED" and r["rows"][-1]["p"] is None
        original={q["id"]:q for q in next(x for x in d["validation_results"] if x["candidate"]=="pca_residual")["validation"]}
        for row,old_id in zip(r["rows"][:9],range(339,348)):
            # CSV original list index = original 1-based row ID.
            if old_id in original:
                assert row["p"]==original[old_id]["p"] and row["decision"]==original[old_id]["decision"]
        assert len(list(csv.reader(io.StringIO(p2.export_replay(tmp_path,pid,job["replay_id"]).decode("utf-8-sig")))))==11
        assert p0._digest(p2._model(tmp_path,pid,"pca_residual")[2])==digest
    # Real reopen with new task runtime, no re-fit.
    with design_http_server(tmp_path) as (_,app):
        assert p2.status(tmp_path,pid,app)["final"]["report"]==final
        assert p2.replay_result(tmp_path,pid,job["replay_id"],app)["report"]==r
    assert history.read_bytes()==b"protected-history"

def test_cancelled_final_keeps_candidate_lock_and_tamper_rejected(tmp_path):
    require_runtime()
    with design_http_server(tmp_path) as (_,app):
        a,_=run_design(tmp_path,app);pid=a["id"]
        accepted=p2.start_final(app,pid,"max_zscore",True)
        assert app.request_cancel_task(accepted["task_id"])["accepted"]
        t=wait(app,accepted["task_id"]);assert t["status"]=="cancelled",t
        assert p2.status(tmp_path,pid,app)["final"]["candidate"]=="max_zscore"
        with pytest.raises(ValueError,match="锁定"):p2.start_final(app,pid,"pca_residual",True)
        again=p2.start_final(app,pid,"max_zscore",True)
        t=wait(app,again["task_id"]);assert t["status"]=="completed",t
        assert p2.status(tmp_path,pid,app)["final"]["selection_origin"]=="OPERATOR_EXPLORATORY_CHOICE"
        with sqlite3.connect(p0.workspace.database_path(tmp_path)) as db:
            db.execute("UPDATE diagnostic_design_models SET model_json=? WHERE project_id=? AND candidate=?",("{}",pid,"max_zscore"))
        with pytest.raises((ValueError,KeyError)):p2.export_model(tmp_path,pid)
