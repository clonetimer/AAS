"""Full-text, local-only advisory extraction of supported relations.

This is a bounded symbolic extraction baseline, not a semantic proof, LLM
document reader or approval API. Preserve verbatim source spans, check
restrictions throughout the submitted text and never generate a model prompt.
"""
import re
from scripts.server import diagnostic_document_retrieval as d
from scripts.server import diagnostic_mechanism_planner as p
from scripts.server import diagnostic_planner_retrieval as r

SCHEMA="AAS-DOCUMENT-MECHANISM-ADVISORY/1"
MAX_CLAUSES=512
# Conservative additional document-level hints. A false block requires a
# human-reviewed section rather than automatically deleting the limitation.
EXTRA_LIMIT=re.compile(r"仅|除[^。！？；;\n]{1,80}外|禁止|有条件|特定工况|不保证|未必|不再|尚未|(?:\bnot\b|\bunless\b|\bhowever\b|\bexcept\b|\bconditional\b)",re.I)
CLAUSE=re.compile(r"[^。！？；;\n]+[。！？；;\n]*|[。！？；;\n]+")

def advise(payload):
    if not isinstance(payload,dict) or set(payload)!={"document","authorized","metadata"} or payload["authorized"] is not True:
        raise ValueError("请确认资料处理授权，并提供设备与参量元数据")
    metadata=payload["metadata"]
    if not isinstance(metadata,dict) or set(metadata)!=p.META_KEYS-{"mechanism"}:
        raise ValueError("文档规划只接受检测目标与参量元数据")
    # Reuse the existing observable/time/label/unit firewall. This sentinel
    # is never used as evidence and never sent to a provider.
    meta=p.normalize({**metadata,"mechanism":"文档原文审核"})
    text=payload["document"]
    retrieval=d.retrieve({"document":text,"query":meta["goal"],"authorized":True})
    base={"schema":SCHEMA,"document_sha256":retrieval["document_sha256"],
          "document_chars":len(text),"catalog_sha256":p.digest(r.load_catalog()),
          "generation_calls":0,"input_tokens":0,"output_tokens":0,
          "execution_authorized":False,"complete_scope_verified":False,
          "semantic_truth_verified":False,"candidates":[],"restrictions":[],
          "suggested_id":None,"advisory_task_plan":None}
    spans={}
    for m in CLAUSE.finditer(text):
        if not m.group().strip():continue
        if len(spans)>=MAX_CLAUSES:
            return {**base,"status":"NEEDS_CLARIFICATION","reason":"budget"}
        start,end=m.span()
        sid="D"+str(len(spans)+1)
        spans[sid]={"id":sid,"start":start,"end":end,"text":text[start:end],"sha256":d._sha(text[start:end])}
    # Scan every original clause, not merely the ranked BM25 windows.
    # Do not label this heuristic a complete verification of physical scope.
    restrictions=[v for v in spans.values() if r.LIMITATION.search(v["text"]) or p.RISK_HINT.search(v["text"]) or EXTRA_LIMIT.search(v["text"])]
    if restrictions:
        return {**base,"status":"NEEDS_CLARIFICATION","reason":"scope",
                "restriction_count":len(restrictions),"restrictions":restrictions[:8]}
    # Use every original clause, with the same catalog, direction, time,
    # scope, alias and unit checks as ordinary retrieval. No prompt built.
    meta={**meta,"mechanism":text}
    ev={sid:s["text"] for sid,s in spans.items()}
    ch={"C"+str(i+1):c for i,c in enumerate(meta["observations"])}
    prepared=r.prepare(meta,ev,ch,build_messages=False)
    if prepared["block"]:
        return {**base,"status":"NEEDS_CLARIFICATION","reason":prepared["block"]}
    candidates=[]
    for o in prepared["options"]:
        # Never truncate cited evidence to fit the previous approval budget.
        evidence=[spans[sid] for sid in o["evidence"]]
        original="\n".join(x["text"] for x in evidence)
        if len(evidence)>8 or len(original)>d.MAX_WINDOW_CHARS:
            return {**base,"status":"NEEDS_CLARIFICATION","reason":"budget"}
        validated,_=r.resolve(prepared,{"choice":o["id"]},meta,ev,ch)
        if len(validated)!=1 or validated[0]["status"]!="REVIEW_REQUIRED":
            return {**base,"status":"NEEDS_CLARIFICATION","reason":"validation"}
        candidates.append({"id":o["id"],"relation":validated[0]["relation"],
                           "evidence":evidence,"scope":"all",
                           "requires_operator_confirmation":True})
    # Goal linking is a hint, not approval. No unique-option shortcut that
    # ignores the requested goal, no BM25-score-to-physical-truth mapping.
    chosen=r._goal_match(prepared,meta) or r._semantic_goal_match(prepared,meta)
    hint=chosen["choice"] if chosen else None
    plan=None
    if hint:
        selected=next(c for c in candidates if c["id"]==hint)
        plan=r.diagnostic_task_plan(prepared,meta,selected["relation"]["response"])
        plan["evidence_catalog"]=[spans[sid] for sid in ev if any(sid in t.get("evidence",[]) for t in plan["tasks"])]
        plan["document_sha256"]=base["document_sha256"]
        plan["plan_sha256"]=p.digest(plan)
    return {**base,"status":"REVIEW_REQUIRED","reason":None,"candidates":candidates,
            "suggested_id":hint,"advisory_task_plan":plan}
