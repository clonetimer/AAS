from pathlib import Path
import json
import pytest
from scripts import benchmark_p1c_r423_factored_heads as f
from scripts import benchmark_p1c_r422_lora as r
ROOT=Path("research/p1c")

def test_novel_pairs_frozen_and_disjoint():
    a=f.audit(ROOT/"r422/train.json",ROOT/"r422/evaluation.json",ROOT/"r423/novel_pairs.json")
    assert a["novel_pair_overlap"] is False
    assert len(a["training_pair_types"])==len(a["novel_pair_types"])==6
    assert a["novel_audit"]["evaluation_rows"]==48
    assert set(a["novel_audit"]["evaluation_labels"].values())=={6}

def test_intent_partition():
    assert {f.intent(k) for k in r.FAMILIES}=={"FOCUS"}
    assert f.intent("X")=="COMPARE" and f.intent("N")=="CLARIFY"
    with pytest.raises(ValueError):f.intent("Z")

def test_factored_prediction_never_selects_missing_family_and_does_not_read_gold():
    np=pytest.importorskip("numpy")
    # Handwritten head for contract only, not performance evidence.
    def head(classes,bias):
        return {"classes":classes,"coef":[[0.] for _ in classes],"intercept":bias}
    codes=list(r.ALL_CODES);families=list(r.FAMILIES)
    heads={"mean":[0.],"scale":[1.],
           "flat_code":head(codes,[10.,0.,0.,0.,0.,0.,0.,0.]),
           "flat_intent":head(codes,[10.,0.,0.,0.,0.,0.,0.,0.]),
           "intent":head(["FOCUS","COMPARE","CLARIFY"],[10.,0.,0.]),
           "family":head(families,[10.,1.,5.,0.,0.,0.])}
    rows=[{"options":[{"code":"S"},{"code":"H"}],"gold":"N"}]
    a=f.predict_heads(np.array([[0.]]),rows,heads)
    assert a["factored"]==["H"]
    assert f.predict_heads(np.array([[0.]]),[{**rows[0],"gold":"X"}],heads)==a
    heads["intent"]["intercept"]=[0.,10.,0.]
    assert f.predict_heads(np.array([[0.]]),rows,heads)["factored"]==["X"]
    heads["intent"]["intercept"]=[0.,0.,10.]
    assert f.predict_heads(np.array([[0.]]),rows,heads)["factored"]==["N"]
