"""Product CSV review and real pinned DOR calculation tests."""
import copy
import csv
import io
import os
import pytest
from scripts.server import diagnostic_workbench_evidence as e
from tests.test_p1c_mechanism_workbench import payload,review_request

def req(mode="SYNTHETIC_DEMO"):
    p=payload(document=e.DEMO_DOCUMENT)
    p["metadata"]["equipment"]=e.DEMO_NAME
    rr=review_request(p)
    review=e.w.review(rr)
    return {"schema":e.SCHEMA,"review_request":rr,"reviewed_plan_sha256":review["binding_sha256"],
            "data_mode":mode,"csv_text":"" if mode=="SYNTHETIC_DEMO" else e.demo_csv(),
            "max_delay_samples":3,"remaining_budget":2,"data_authorized":True}

def change_csv(raw,kind):
    rows=list(csv.reader(io.StringIO(raw)))
    head=rows[0];at={k:i for i,k in enumerate(head)}
    if kind=="extra":rows[0].append("fault_truth")
    elif kind=="unit":rows[1][at["response_unit"]]="A"
    elif kind=="time":rows[2][at["time_s"]]=rows[1][at["time_s"]]
    elif kind=="probe_output":
        next(x for x in rows[1:] if x[0]=="PROBE")[at["output"]]="1"
    elif kind=="overlap":
        sid=rows[1][at["scenario_id"]]
        target=next(x[at["scenario_id"]] for x in rows[1:] if x[0]=="VALIDATION")
        for row in rows[1:]:
            if row[0]=="VALIDATION" and row[at["scenario_id"]]==target:row[at["scenario_id"]]=sid
    elif kind=="missing_output":rows[1][at["output"]]=""
    out=io.StringIO();csv.writer(out,lineterminator="\n").writerows(rows);return out.getvalue()

def test_preview_no_fit_no_provider(monkeypatch,tmp_path):
    def forbidden(*a,**k):pytest.fail("preview invoked fit or model")
    monkeypatch.setattr(e.c.portfolio,"build_active_request",forbidden)
    monkeypatch.setattr(e.discovery,"run_offline",forbidden)
    monkeypatch.setattr(e.planner,"config",forbidden)
    a=e.preview(tmp_path,req())
    b=e.preview(tmp_path,req("USER_DECLARED_SIMULATION"))
    assert a["counts"]==b["counts"]=={"TRAIN":8,"VALIDATION":8,"CALIBRATION":2,"PROBE":4}
    assert a["sampling_interval_s"]==pytest.approx(.1)
    assert a["binding"]["replay_sha256"]==b["binding"]["replay_sha256"]
    assert a["binding_sha256"]!=b["binding_sha256"]
    assert a["provider_calls"]==a["generation_calls"]==0
    assert a["budget_eligible_probes"]==4 and not a["fit_performed"]

@pytest.mark.parametrize("kind",["extra","unit","time","probe_output","overlap","missing_output"])
def test_csv_invalid_rejected(tmp_path,kind):
    q=req("USER_DECLARED_SIMULATION");q["csv_text"]=change_csv(q["csv_text"],kind)
    with pytest.raises(ValueError):e.preview(tmp_path,q)

@pytest.mark.parametrize("kind",["budget","source","plan","approval","data_authorization"])
def test_stale_preview_or_missing_review_never_calculates(monkeypatch,tmp_path,kind):
    q=req();p=e.preview(tmp_path,q)
    run={**q,"reviewed_preview_sha256":p["binding_sha256"],"operator_review_confirmed":True}
    if kind=="budget":run["remaining_budget"]=1
    elif kind=="source":run.update(data_mode="USER_DECLARED_SIMULATION",csv_text=e.demo_csv())
    elif kind=="plan":run["reviewed_plan_sha256"]="0"*64
    elif kind=="approval":run["operator_review_confirmed"]=False
    elif kind=="data_authorization":run["data_authorized"]=False
    monkeypatch.setattr(e.c,"run",lambda *a,**k:pytest.fail("stale review reached provider"))
    with pytest.raises(ValueError):e.run(tmp_path,run)

def test_example_cannot_be_relabelled_as_actual_device(tmp_path):
    q=req();rr=q["review_request"]
    p={k:rr[k] for k in ("schema","document","metadata","authorized")}
    p=copy.deepcopy(p);p["metadata"]["equipment"]="actual device"
    q["review_request"]=review_request(p);q["reviewed_plan_sha256"]=e.w.review(q["review_request"])["binding_sha256"]
    with pytest.raises(ValueError):e.preview(tmp_path,q)

def test_actual_csv_demo_to_dor(tmp_path,monkeypatch):
    if not os.environ.get("AAS_DISCOVERY_PROVIDER_ROOT"):pytest.skip("exact provider runtime required")
    monkeypatch.setattr(e.planner,"config",lambda:pytest.fail("LLM must not be configured"))
    q=req("USER_DECLARED_SIMULATION");pre=e.preview(tmp_path,q)
    assert pre["runtime_files_available"]
    r=e.run(tmp_path,{**q,"reviewed_preview_sha256":pre["binding_sha256"],"operator_review_confirmed":True})
    assert r["provider_calls"]==1 and r["generation_calls"]==0
    assert not r["execution_authorized"] and not r["physical_truth_verified"]
    assert r["binding_sha256"]==e.planner.digest(r["binding"])
    actual=r["numerical_result"];assert actual["calibration_replays_excluded"]==2
    assert actual["active_discovery"]["provider_commit"]==e.discovery.DOR_COMMIT
    assert actual["active_discovery"]["observations_used"]==0
    assert actual["family_analysis"]["prior_family_entropy_bits"]==pytest.approx(1)
    assert actual["family_analysis"]["best_utility_per_cost_experiment_id"]
    assert all(x["cost"]<=q["remaining_budget"] for x in actual["family_analysis"]["ranked_experiments"])


def test_full_synthetic_csv_download_is_labelled_and_not_a_calculation(monkeypatch):
    monkeypatch.setattr(e.c,"run",lambda *a,**k:pytest.fail("download reached provider"))
    out=e.sample_file({"schema":"AAS-WORKBENCH-SYNTHETIC-CSV-REQUEST/1"})
    assert out["data_mode"]=="SYNTHETIC_DEMO" and out["filename"]=="synthetic-replay-not-measured.csv"
    assert out["csv_text"]==e.demo_csv()
    assert out["provider_calls"]==out["generation_calls"]==0
    assert not out["physical_truth_verified"] and not out["execution_authorized"]
    with pytest.raises(ValueError):e.sample_file({"schema":"AAS-WORKBENCH-SYNTHETIC-CSV-REQUEST/1","path":"/tmp/data.csv"})
