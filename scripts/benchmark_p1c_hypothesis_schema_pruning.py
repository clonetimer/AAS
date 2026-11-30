"""Paired live-provider A/B for evidence-routed hypothesis schema pruning.

Runs one full-schema and one pruned-schema generation per case, with the same
compact prompt and model settings. No retries. Provider-reported token usage
is recorded; schema bytes are reported separately because some providers do
not count constrained-output schemas as prompt tokens.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
from scripts.server import diagnostic_hypothesis_expansion as h

CASES=(
 {"name":"affine","equipment":"飞轮执行机构","goal":"理解输入与响应关系",
  "mechanism":"正常工况下，响应随输入近似线性变化。",
  "observations":[{"name":"wheel_speed_cmd","unit":"rpm"},{"name":"wheel_speed_meas","unit":"rpm"}]},
 {"name":"lagged","equipment":"姿态执行机构","goal":"理解动态响应",
  "mechanism":"响应存在动态滞后与时间延迟，需要检查输入到响应的时间历史。",
  "observations":[{"name":"torque_cmd","unit":"N m"},{"name":"wheel_speed","unit":"rpm"}]},
 {"name":"saturation","equipment":"推进执行机构","goal":"理解输出受限行为",
  "mechanism":"输入增大到一定范围后，输出出现饱和平台和限幅现象。",
  "observations":[{"name":"throttle_cmd","unit":"%"},{"name":"thrust_meas","unit":"N"}]},
 {"name":"context","equipment":"热控子系统","goal":"理解不同工况下的响应变化",
  "mechanism":"输出响应随温度和工况模式变化，不同运行区间的关系可能不同。",
  "observations":[{"name":"heater_cmd","unit":"%"},{"name":"panel_temp","unit":"degC"}]}
)

def _metadata(case):
    return {**case,"time_column":"time_s","label_column":"label","context_column":"mode",
            "observable_confirmed":True}

def _attempt(meta,cfg,identity,schema,allowed,mode):
    normalized,ev,ch,messages=h.p.build_input(meta)
    raw,usage,actual_model=h.p.generate(cfg,messages,schema,h.MAX_OUTPUT)
    try:
        candidates,questions=h._validate(raw,normalized,ev,ch,allowed)
        valid=True;error=None
    except (ValueError,TypeError) as exc:
        candidates=[];questions=[];valid=False;error=str(exc)
    return {"mode":mode,"model":actual_model,"model_identity":identity,
        "valid":valid,"validation_error":error,"candidate_families":[x["family"] for x in candidates],
        "candidate_count":len(candidates),"questions":questions,"usage":usage,
        "schema_bytes":len(h.p.compact(schema).encode("utf-8")),
        "prompt_bytes":len(messages[1]["content"].encode("utf-8")),
        "allowed_families":list(allowed)}

def run(output,allow_cloud=False):
    cfg=h.p.config()
    if not cfg["configured"]:raise RuntimeError(cfg["message"])
    if cfg["provider"]=="openai" and not allow_cloud:
        raise RuntimeError("cloud provider requires --allow-cloud and explicit AAS_PLANNER_ALLOW_CLOUD=1")
    identity=h.p._model_identity(cfg)
    rows=[]
    for case in CASES:
        meta=_metadata(case)
        normalized,ev,ch,messages=h.p.build_input(meta)
        allowed=h.route_families(ev)
        full=_attempt(meta,cfg,identity,h.SCHEMA,h.FAMILIES,"full")
        pruned_schema=h.schema_for_families(allowed)
        pruned=_attempt(meta,cfg,identity,pruned_schema,allowed,"evidence_pruned")
        rows.append({"case":case["name"],"allowed_families":list(allowed),
            "full":full,"pruned":pruned,
            "input_token_delta":full["usage"]["input_tokens"]-pruned["usage"]["input_tokens"],
            "output_token_delta":full["usage"]["output_tokens"]-pruned["usage"]["output_tokens"],
            "schema_byte_delta":full["schema_bytes"]-pruned["schema_bytes"]})
    full_input=sum(x["full"]["usage"]["input_tokens"] for x in rows)
    pruned_input=sum(x["pruned"]["usage"]["input_tokens"] for x in rows)
    full_output=sum(x["full"]["usage"]["output_tokens"] for x in rows)
    pruned_output=sum(x["pruned"]["usage"]["output_tokens"] for x in rows)
    full_schema=sum(x["full"]["schema_bytes"] for x in rows)
    pruned_schema=sum(x["pruned"]["schema_bytes"] for x in rows)
    result={"protocol":"AAS-HYPOTHESIS-SCHEMA-AB/1","model":identity,"provider":cfg["provider"],
        "cases":len(rows),"generation_calls":2*len(rows),
        "totals":{"full_input_tokens":full_input,"pruned_input_tokens":pruned_input,
            "input_token_savings_percent":round(100*(full_input-pruned_input)/max(1,full_input),2),
            "full_output_tokens":full_output,"pruned_output_tokens":pruned_output,
            "output_token_savings_percent":round(100*(full_output-pruned_output)/max(1,full_output),2),
            "full_schema_bytes":full_schema,"pruned_schema_bytes":pruned_schema,
            "schema_byte_savings_percent":round(100*(full_schema-pruned_schema)/max(1,full_schema),2)},
        "provider_accounting_note":"Provider token usage is authoritative only for what that provider counts. Constrained-output schema bytes are reported separately; do not infer token savings from byte savings.",
        "results":rows}
    Path(output).write_text(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf-8")
    print(json.dumps({"model":identity,"generation_calls":2*len(rows),"totals":result["totals"]},ensure_ascii=False),flush=True)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",required=True)
    parser.add_argument("--allow-cloud",action="store_true")
    args=parser.parse_args()
    run(args.output,args.allow_cloud)
