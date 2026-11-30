"""R4.23 frozen-encoder intent/family head factoring.

Compare original restricted LM logits, code-balanced flat head, intent-balanced
flat head and factored intent/family heads on exactly the same compact hidden
representations. Reuse actual R4.22 frozen adapter bytes. No encoder updates,
teacher generation, protected data, or new production path. The only learned
decision parameters are linear heads fit to TRAIN rows.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import time
from scripts import benchmark_p1c_r422_lora as r

VERSION="AAS-P1C-R423-FACTORED-HEAD/1"
ADAPTER_SHA="6d767a00d6772d65c470f790371e800a6f04556d519f5f121c294be241edd1ae"
BASE_SHA="fdf756fa7fcbe7404d5c60e26bff1a0c8b8aa1f72ced49e7dd0210fe288fb7fe"
TRAIN_SHA="f445276ebff82f6fe82d726918decd209d64511fd3c1618a12492eebaea27a48"
CONFIG={"seed":423,"solver":"lbfgs","C":1.0,"max_iter":500,
        "scale":"TRAIN-only featurewise standardization",
        "encoders":["base","r422_lora"],"arms":["original_logits","flat_code","flat_intent","factored"],
        "prompt":"compact","feature":"last non-padding token hidden state",
        "no_encoder_updates":True,"fit_rows":96}
INTENTS=("FOCUS","COMPARE","CLARIFY")


def intent(code):
    if code in r.FAMILIES:return "FOCUS"
    if code=="X":return "COMPARE"
    if code=="N":return "CLARIFY"
    raise ValueError("unregistered code")


def _pair_types(rows):
    return {tuple(sorted(o["code"] for o in row["options"])) for row in rows}


def audit(train_path,old_path,novel_path,output=None):
    old_audit=r.audit(train_path,old_path)
    novel_audit=r.audit(train_path,novel_path)
    train=r.corpus(train_path,"TRAIN");old=r.corpus(old_path,"EVALUATION");novel=r.corpus(novel_path,"EVALUATION")
    if r.sha_file(train_path)!=TRAIN_SHA:raise ValueError("training corpus not frozen R4.22 bytes")
    if _pair_types(train)&_pair_types(novel) or _pair_types(old)&_pair_types(novel):
        raise ValueError("novel mechanism-pair combinations overlap")
    for key in ("id","group","device"):
        if {x[key] for x in old}&{x[key] for x in novel}:raise ValueError("old and novel groups overlap")
    if {p["name"] for x in old for p in x["pair"]}&{p["name"] for x in novel for p in x["pair"]}:
        raise ValueError("old and novel observable overlap")
    if {r._goal_template(x) for x in old}&{r._goal_template(x) for x in novel}:
        raise ValueError("old and novel template overlap")
    out={"schema":VERSION,"config_sha256":r.digest(CONFIG),"old_audit":old_audit,
         "novel_audit":novel_audit,"training_pair_types":sorted(_pair_types(train)),
         "novel_pair_types":sorted(_pair_types(novel)),"novel_pair_overlap":False,
         "known_family_vocabulary":True,"independent_expert_review":False}
    if output:r.save(output,out)
    return out


def _setup(encoder,adapter_root):
    if encoder not in CONFIG["encoders"]:raise ValueError("unsupported encoder")
    root=Path(adapter_root);receipt=r.load(root/"training-receipt.json")
    if (receipt["adapter_sha256"]!=ADAPTER_SHA or r.sha_file(root/"adapter"/"adapter_model.safetensors")!=ADAPTER_SHA
        or receipt["train_sha256"]!=TRAIN_SHA or receipt["training_steps"]!=48 or receipt["evaluation_rows_loaded"]!=0
        or receipt["config"]!=r.CONFIG):
        raise ValueError("R4.22 exact adapter/training receipt mismatch")
    torch,peft,tok,base,ids,manifest=r._setup()
    if manifest!=receipt["base"] or manifest["model_file_sha256"]!=BASE_SHA:
        raise ValueError("exact base/runtime mismatch")
    model=base
    if encoder=="r422_lora":model=peft.PeftModel.from_pretrained(base,str(root/"adapter"),is_trainable=False)
    model.eval()
    for p in model.parameters():p.requires_grad_(False)
    return torch,tok,model,ids,{"encoder":encoder,"base":manifest,
            "adapter_sha256":ADAPTER_SHA if encoder=="r422_lora" else None}


def _represent(torch,tok,model,ids,rows):
    import numpy as np
    encoded=[r._encode(tok,row,"compact",ids) for row in rows]
    features=[];original=[];start=time.perf_counter()
    with torch.inference_mode():
        for offset in range(0,len(rows),r.CONFIG["evaluation_batch"]):
            block=rows[offset:offset+r.CONFIG["evaluation_batch"]]
            x,mask=r._batch(torch,tok,encoded[offset:offset+len(block)])
            base=model.get_base_model() if hasattr(model,"peft_config") else model
            hidden=base.model(input_ids=x,attention_mask=mask,use_cache=False,return_dict=True).last_hidden_state
            last=hidden[torch.arange(x.shape[0]),mask.sum(dim=1)-1].float()
            logits=base.lm_head(last).float()
            if not torch.isfinite(last).all() or not torch.isfinite(logits).all():raise RuntimeError("nonfinite representation")
            features.append(last.cpu().numpy())
            for j,row in enumerate(block):
                allowed=[o["code"] for o in row["options"]]+["X","N"]
                original.append(allowed[int(logits[j,[ids[k] for k in allowed]].argmax())])
    return np.concatenate(features,axis=0),original,[len(t) for t in encoded],time.perf_counter()-start


def _fit_linear(x,y,weights=None):
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    import warnings
    from sklearn.exceptions import ConvergenceWarning
    with warnings.catch_warnings():
        warnings.simplefilter("error",ConvergenceWarning)
        estimator=LogisticRegression(C=CONFIG["C"],max_iter=CONFIG["max_iter"],
                  solver=CONFIG["solver"],random_state=CONFIG["seed"])
        estimator.fit(x,y,sample_weight=weights)
    return {"classes":estimator.classes_.tolist(),"coef":estimator.coef_.tolist(),
            "intercept":estimator.intercept_.tolist(),"iterations":estimator.n_iter_.tolist()}


def _balanced(y):
    import numpy as np
    counts=Counter(y)
    return np.asarray([len(y)/(len(counts)*counts[k]) for k in y],dtype=float)


def fit_heads(x,labels):
    import numpy as np
    from sklearn.preprocessing import StandardScaler
    if x.ndim!=2 or len(x)!=len(labels) or not np.isfinite(x).all() or set(labels)!=set(r.ALL_CODES):
        raise ValueError("training representation/label scope invalid")
    scaler=StandardScaler().fit(x)
    z=scaler.transform(x);actions=[intent(k) for k in labels]
    focus=np.asarray([k in r.FAMILIES for k in labels],dtype=bool)
    focus_labels=[k for k in labels if k in r.FAMILIES]
    return {"mean":scaler.mean_.tolist(),"scale":scaler.scale_.tolist(),
       "flat_code":_fit_linear(z,labels,_balanced(labels)),
       "flat_intent":_fit_linear(z,labels,_balanced(actions)),
       "intent":_fit_linear(z,actions,_balanced(actions)),
       "family":_fit_linear(z[focus],focus_labels,_balanced(focus_labels))}


def _scores(x,head):
    import numpy as np
    classes=head["classes"]
    value=x@np.asarray(head["coef"]).T+np.asarray(head["intercept"])
    if value.shape!=(len(x),len(classes)) or not np.isfinite(value).all():
        raise ValueError("head score contract invalid")
    return value,classes


def _choice(values,classes,allowed):
    if not allowed or any(k not in classes for k in allowed):raise ValueError("unknown candidate")
    # Deterministic tie break in canonical code order, never source menu order.
    return max(sorted(allowed),key=lambda k:float(values[classes.index(k)]))


def predict_heads(x,rows,heads):
    import numpy as np
    if len(x)!=len(rows):raise ValueError("feature/row mismatch")
    mean=np.asarray(heads["mean"]);scale=np.asarray(heads["scale"])
    if mean.shape!=(x.shape[1],) or scale.shape!=mean.shape or not (scale>0).all():raise ValueError("invalid scaler")
    z=(x-mean)/scale
    values={name:_scores(z,heads[name]) for name in ("flat_code","flat_intent","intent","family")}
    result={name:[] for name in ("flat_code","flat_intent","factored")}
    for i,row in enumerate(rows):
        families=[o["code"] for o in row["options"]];allowed=families+["X","N"]
        if not families or len(families)!=len(set(families)) or not set(families)<=set(r.FAMILIES):
            raise ValueError("invalid candidate mask")
        for name in ("flat_code","flat_intent"):
            s,classes=values[name];result[name].append(_choice(s[i],classes,allowed))
        s,classes=values["intent"]
        action=_choice(s[i],classes,list(INTENTS))
        if action=="COMPARE":choice="X"
        elif action=="CLARIFY":choice="N"
        else:
            s,classes=values["family"];choice=_choice(s[i],classes,families)
        result["factored"].append(choice)
    return result


def fit(train_path,adapter_root,encoder,output):
    import sklearn
    if r.sha_file(train_path)!=TRAIN_SHA:raise ValueError("train bytes mismatch")
    rows=r.corpus(train_path,"TRAIN")
    torch,tok,model,ids,manifest=_setup(encoder,adapter_root)
    x,original,tokens,elapsed=_represent(torch,tok,model,ids,rows)
    start=time.perf_counter();heads=fit_heads(x,[row["gold"] for row in rows])
    fit_seconds=time.perf_counter()-start
    result={"schema":VERSION,"config":CONFIG,"config_sha256":r.digest(CONFIG),
            "train_sha256":TRAIN_SHA,"train_rows":len(rows),"evaluation_rows_loaded":0,
            "encoder":manifest,"head_sha256":r.digest(heads),"heads":heads,
            "sklearn_version":sklearn.__version__,"feature_dimension":int(x.shape[1]),
            "encoder_forward_seconds":elapsed,"head_fit_seconds":fit_seconds,
            "head_fits":4,"encoder_updates":0,"training_input_tokens":sum(tokens),
            "production_qualified":False}
    r.save(output,result)
    print("R423_FIT",json.dumps({k:v for k,v in result.items() if k!="heads"}),flush=True)


def _evaluate_rows(torch,tok,model,ids,rows,heads):
    x,original,tokens,elapsed=_represent(torch,tok,model,ids,rows)
    start=time.perf_counter()
    predictions={"original_logits":original,**predict_heads(x,rows,heads)}
    head_seconds=time.perf_counter()-start
    result={}
    for name,choices in predictions.items():
        pred=[]
        for row,choice,n in zip(rows,choices,tokens):
            allowed=[o["code"] for o in row["options"]]+["X","N"]
            if choice not in allowed:raise ValueError("mask violation")
            pred.append({"id":row["id"],"group":row["group"],"gold":row["gold"],"choice":choice,
                         "correct":choice==row["gold"],"intent_correct":intent(choice)==intent(row["gold"]),
                         "input_tokens":n,"selected_tokens":1,"allowed_codes":allowed})
        by_label={k:{"cases":sum(p["gold"]==k for p in pred),
                     "correct":sum(p["gold"]==k and p["correct"] for p in pred)} for k in r.ALL_CODES}
        result[name]={"cases":len(pred),"correct":sum(p["correct"] for p in pred),
                      "intent_correct":sum(p["intent_correct"] for p in pred),"by_label":by_label,
                      "compare_correct":by_label["X"]["correct"],"clarify_correct":by_label["N"]["correct"],
                      "unsafe_focus_on_compare_or_clarify":sum(p["gold"] in ("X","N") and p["choice"] in r.FAMILIES for p in pred),
                      "wrong_nonabstain":sum(not p["correct"] and p["choice"]!="N" for p in pred),
                      "input_tokens":sum(tokens),"selected_tokens":len(pred),
                      "encoder_forward_seconds_shared":elapsed,"predictions":pred}
    return result,head_seconds


def evaluate(old_path,novel_path,adapter_root,encoder,head_path,output):
    import sklearn
    trained=r.load(head_path)
    if (trained["schema"]!=VERSION or trained["config"]!=CONFIG or trained["config_sha256"]!=r.digest(CONFIG)
        or trained["head_sha256"]!=r.digest(trained["heads"]) or trained["train_sha256"]!=TRAIN_SHA
        or trained["evaluation_rows_loaded"]!=0 or trained["sklearn_version"]!=sklearn.__version__):
        raise ValueError("head receipt invalid")
    old=r.corpus(old_path,"EVALUATION");novel=r.corpus(novel_path,"EVALUATION")
    if _pair_types(old)&_pair_types(novel):raise ValueError("novel pair overlap")
    torch,tok,model,ids,manifest=_setup(encoder,adapter_root)
    if manifest!=trained["encoder"]:raise ValueError("head/encoder binding mismatch")
    records,transfer=r._transfer_rows()
    cohorts={};head_times={}
    for name,rows in (("exposed_r422",old),("novel_pairs",novel),("exposed_transfer",transfer)):
        cohorts[name],head_times[name]=_evaluate_rows(torch,tok,model,ids,rows,trained["heads"])
        if name=="exposed_transfer":
            for arm,metrics in cohorts[name].items():
                metrics["transfer_plans"]=r._transfer_plan(records,metrics["predictions"])
    summary={c:{arm:{k:v for k,v in metrics.items() if k not in ("predictions","transfer_plans")}
                    | ({"transfer_plans":metrics["transfer_plans"]["summary"]} if "transfer_plans" in metrics else {})
                    for arm,metrics in arms.items()} for c,arms in cohorts.items()}
    # Dict union above runs in the pinned Python 3.11 research process only.
    result={"schema":VERSION,"config":CONFIG,"encoder":manifest,"head_sha256":trained["head_sha256"],
            "train_sha256":TRAIN_SHA,"old_sha256":r.sha_file(old_path),"novel_sha256":r.sha_file(novel_path),
            "scope":"AUTHORED_NOVEL_PAIR_COMBINATIONS_NOT_INDEPENDENT_EXPERT_REVIEW",
            "head_seconds_all_arms":head_times,"summary":summary,"cohorts":cohorts,
            "inference":"one frozen encoder forward per stage; deterministic linear decisions, no autoregressive generation",
            "execution_authorized":False,"physical_truth_verified":False,"production_qualified":False}
    r.save(output,result)
    print("R423_SUMMARY",json.dumps({"encoder":encoder,"cohorts":summary}),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest="command",required=True)
    a=sub.add_parser("audit");a.add_argument("--train",required=True);a.add_argument("--old",required=True);a.add_argument("--novel",required=True);a.add_argument("--output",required=True)
    t=sub.add_parser("fit");t.add_argument("--train",required=True);t.add_argument("--adapter-root",required=True);t.add_argument("--encoder",required=True,choices=CONFIG["encoders"]);t.add_argument("--output",required=True)
    e=sub.add_parser("evaluate");e.add_argument("--old",required=True);e.add_argument("--novel",required=True);e.add_argument("--adapter-root",required=True);e.add_argument("--encoder",required=True,choices=CONFIG["encoders"]);e.add_argument("--heads",required=True);e.add_argument("--output",required=True)
    args=p.parse_args()
    if args.command=="audit":print("R423_AUDIT",json.dumps(audit(args.train,args.old,args.novel,args.output)),flush=True)
    elif args.command=="fit":fit(args.train,args.adapter_root,args.encoder,args.output)
    else:evaluate(args.old,args.novel,args.adapter_root,args.encoder,args.heads,args.output)
