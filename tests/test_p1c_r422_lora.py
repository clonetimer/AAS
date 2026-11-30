"""Frozen corpus and inference contract checks; no model-download unit tests."""
import copy
import json
from pathlib import Path
import pytest
from scripts import benchmark_p1c_r422_lora as r
ROOT=Path("research/p1c/r422")

def test_split_integrity_and_label_balance():
    result=r.audit(ROOT/"train.json",ROOT/"evaluation.json")
    assert result["train_rows"]==96 and result["evaluation_rows"]==48
    assert result["train_groups"]==12 and result["evaluation_groups"]==6
    assert set(result["train_labels"].values())=={12}
    assert set(result["evaluation_labels"].values())=={6}
    assert result["exact_group_channel_template_overlap"] is False

def test_prompt_never_includes_evaluation_metadata_or_gold():
    row=r.corpus(ROOT/"evaluation.json","EVALUATION")[0]
    a=r.messages(row,"compact");b=r.messages(row,"expanded")
    compact=json.loads(a[1]["content"]);expanded=json.loads(b[1]["content"])
    assert set(compact)=={"pair","goal","options","allowed"}
    assert {k:v for k,v in expanded.items() if k!="definitions"}==compact
    tampered={**row,"gold":"N","id":"new_id","role":"TRAIN","group":"OTHER"}
    assert r.messages(tampered,"compact")==a
    assert r.messages(tampered,"expanded")==b
    assert len(a[1]["content"])<len(b[1]["content"])

def test_train_cannot_load_evaluation_role():
    with pytest.raises(ValueError):r.corpus(ROOT/"evaluation.json","TRAIN")
    with pytest.raises(ValueError):r.corpus(ROOT/"train.json","EVALUATION")

def test_unregistered_label_refused(tmp_path):
    data=r.load(ROOT/"train.json");data["rows"][0]["gold"]="Z"
    p=tmp_path/"bad.json";r.save(p,data)
    with pytest.raises(ValueError):r.corpus(p,"TRAIN")

def test_transfer_uses_existing_cohorts_and_residual_only():
    records,rows=r._transfer_rows()
    assert len(records)==28 and len(rows)==39
    assert len({x["id"] for x in rows})==39
    assert all(x["gold"] in [o["code"] for o in x["options"]]+["X","N"] for x in rows)
    # Ideal evaluator labels exercise only the review compiler, not a model.
    result=r._transfer_plan(records,[{"id":s["id"],"choice":s["gold"]} for s in rows])
    assert sum(x["exact"] for x in result["summary"].values())==27
    assert sum(x["residual_exact"] for x in result["summary"].values())==13
