"""Bounded retrieval and selection instead of free-form relation generation.

Catalog is local reviewed software knowledge, not a device physics certificate.
Only literal source spans and unambiguous selected-channel aliases may produce
a shortlist. The LLM selects one ID or abstains; it cannot synthesize relations.
"""
from __future__ import annotations
import json
import re
from pathlib import Path

VERSION="AAS-RETRIEVAL-PLANNER/1"
OUTPUT_LIMIT=64
ADAPTIVE_VERSION="AAS-ADAPTIVE-PLANNER/3"
MAX_OPTIONS=6
ALL_SCOPE=re.compile(r"所有(?:的)?(?:正常|适用)?(?:运行)?工况|全部(?:正常|适用)?(?:运行)?工况|全工况|(?:all|every) (?:normal )?(?:operating )?(?:mode|condition)s?",re.I)
SAME_TIME=re.compile(r"同时刻|同一时刻|同一采样时刻|同一采样点|同步采样|同期|same (?:sample|time|instant)|simultaneous",re.I)
LIMITATION=re.compile(r"仅在|只在|只有|仅适用|不适用|不一定|不应|不成立|不能|不得|未提供|缺少|未测量|没有|无对应|不含|不跟随|不跟踪|不接近|不随|并非|不是|不宜|非线性|无关|无关联|若|如果|除非|当[^。！？；;\n]{1,100}时|否定|滞后|时滞|延迟|时间常数|动态过程|热惯性|稳态|机动期间|(?:only|except|lagged|delay|steady.state|not valid|not follow|does not|missing|unavailable|not measured)",re.I)
QUESTION={"scope":"请确认这条关系是否在本项目所有正常工况、同一采样时刻成立；有动态滞后或特定工况限制时不要采用。",
"mapping":"请明确指出关系中的输入与响应分别对应哪个已选遥测列，避免猜测参量。",
"unit":"请核对两个参量的工程单位；跟踪差值必须使用相同已确认单位。",
"other":"当前证据不足以选择唯一关系，请补充实际机理、方向或检测目标。",
"ambiguous":"多个参量可能对应同一工程术语，请在机理中写出准确列名并明确输入与响应。",
"budget":"候选过多，请只保留与本次检测目标相关的参量。"}
UNKNOWN_UNITS={"未知","unknown","unverified","未确认"}
SYSTEM="选择与原文及检测目标一致的候选编号。输入 m 是完整机理原文；o 是已检索候选 [编号,关系类型,输入列,响应列,原文编号]。只返回 {\"choice\":\"R1\"} 或 {\"choice\":\"NONE\"}。跟踪=测量应接近指令；经验响应=响应随输入线性变化。不要猜测，关系方向不明确、有冲突或多个候选无法区分就选 NONE。候选不是事实，不能生成新关系。"
def load_catalog():
    return json.loads((Path(__file__).with_name("diagnostic_relation_catalog.json")).read_text(encoding="utf-8"))
def _hit(term,s):
    # ASCII names use word boundaries: cmd is not cmd2 or my_cmd.
    if term.isascii():return bool(re.search(r"(?<![A-Za-z0-9_])"+re.escape(term)+r"(?![A-Za-z0-9_])",s,re.I))
    return term in s
def _occ(term,s):
    if term.isascii():
        m=re.search(r"(?<![A-Za-z0-9_])"+re.escape(term)+r"(?![A-Za-z0-9_])",s,re.I)
        return m.start() if m else None
    i=s.find(term);return i if i>=0 else None

def _matches(clause,channels,catalog):
    explicit={i for i,c in channels.items() if _hit(c["name"],clause)}
    found={i:{"pos":_occ(channels[i]["name"],clause),"literal":True,"role":None} for i in explicit}
    ambiguous=False
    for a in catalog["aliases"]:
        names={v.casefold() for v in a["columns"]}
        eligible=[i for i,c in channels.items() if c["name"].casefold() in names]
        mentions=[_occ(t,clause) for t in a["terms"]]
        mentions=[p for p in mentions if p is not None]
        for i in eligible:
            if i in found:found[i]["role"]=a["role"]
        if not mentions:continue
        direct=[i for i in eligible if i in explicit]
        if len(direct)>1:ambiguous=True;continue
        if len(direct)==1:continue
        if len(eligible)>1:ambiguous=True;continue
        if len(eligible)==1 and eligible[0] not in found:
            found[eligible[0]]={"pos":min(mentions),"literal":False,"role":a["role"]}
    # Generic name "电流" or "温度" can occur inside a more specific alias.
    # Ambiguity must not be silently resolved by list order.
    return found,ambiguous

def prepare(meta,ev,ch,*,build_messages=True):
    from scripts.server import diagnostic_mechanism_planner as p
    cat=load_catalog();text=meta["mechanism"]
    base={"catalog_sha256":p.digest(cat),"catalog_schema":cat["schema"],"options":[],"messages":[],"schema":None,"block":None,"evidence_ids":list(ev)}
    def block(code,ids=None):
        return {**base,"block":code,"evidence_ids":ids or list(ev)[:1]}
    if LIMITATION.search(text) or p.RISK_HINT.search(text):
        hits=[i for i,s in ev.items() if LIMITATION.search(s) or p.RISK_HINT.search(s)]
        return block("scope",hits)
    if not ALL_SCOPE.search(text) or not SAME_TIME.search(text):return block("scope")
    options=[];unit_block=False;ambiguous=False;direction_block=False;scope_block=False
    for sid,clause in ev.items():
        kinds=[k for k,v in cat["templates"].items() if any(_hit(c,clause) for c in v["cue"])]
        if not kinds:continue
        if not ALL_SCOPE.search(clause) or not SAME_TIME.search(clause):
            scope_block=True;continue
        # Never switch a tracking requirement to an affine model to bypass units.
        if "tracking_difference" in kinds:kinds=["tracking_difference"]
        found,amb=_matches(clause,ch,cat);ambiguous|=amb
        if amb or len(found)!=2:continue
        a,b=sorted(found,key=lambda i:found[i]["pos"])
        between=clause[found[a]["pos"]:found[b]["pos"]]
        # Explicit syntax has precedence over catalog role hints. Correlation
        # without a direction is not an executable input-response relation.
        directional=bool(re.search(r"随|跟随|跟踪|响应于|受|(?:follow|track|varies\s+.*with|responds?\s+to)",between,re.I))
        hint=None
        if found[a]["role"]=="driver" and found[b]["role"]=="response":hint=(a,b)
        elif found[b]["role"]=="driver" and found[a]["role"]=="response":hint=(b,a)
        if directional:
            pair=(b,a)
            if "tracking_difference" in kinds and hint and hint!=pair:
                direction_block=True;continue
            pairs=[pair]
        elif "tracking_difference" in kinds and hint:
            pairs=[hint]
        else:
            direction_block=True;continue
        for kind in kinds:
            ux,uy=ch[a]["unit"],ch[b]["unit"]
            if ux.casefold() in UNKNOWN_UNITS or uy.casefold() in UNKNOWN_UNITS or (kind=="tracking_difference" and ux!=uy):
                unit_block=True;continue
            for x,y in pairs:
                key=(kind,x,y)
                old=next((o for o in options if (o["kind"],o["driver"],o["response"])==key),None)
                if old:
                    old["evidence"].append(sid)
                else:
                    options.append({"id":"R"+str(len(options)+1),"kind":kind,"driver":x,"response":y,"evidence":[sid]})
    if ambiguous:return block("ambiguous")
    if unit_block:return block("unit")
    if scope_block:return block("scope")
    if direction_block:return block("other")
    if not options:return block("mapping")
    if len(options)>MAX_OPTIONS:return block("budget")
    # The full-document advisory path uses only the verified local shortlist.
    # It must not build a model prompt from the long document.
    if not build_messages:return {**base,"options":options}
    # Keep ALL source clauses, not only the retrieved span: dropping negation
    # or global constraints would be unsafe. Only selected candidate metadata
    # is sent. Stable relation glossary is much smaller than the free schema.
    payload={"g":meta["goal"],"m":[[i,s] for i,s in ev.items()],
             "o":[[o["id"],"跟踪" if o["kind"]=="tracking_difference" else "线性响应",ch[o["driver"]]["name"],ch[o["response"]]["name"],o["evidence"]] for o in options]}
    schema=p.obj({"choice":p.enum([o["id"] for o in options]+["NONE"])})
    return {**base,"options":options,"schema":schema,"messages":[{"role":"system","content":SYSTEM},{"role":"user","content":p.compact(payload)}]}

def _goal_match(prepared,meta):
    """Select only an explicitly named response channel from a unique option.

    No physical inference, fuzzy similarity or synonym expansion. A negative
    goal, driver-only mention, or multiple channel targets cannot be selected.
    """
    goal=meta["goal"]
    if re.search(r"不是|而非|排除|避免|不要|非.*任务|not\s+.*(?:task|goal)|except|exclude|without",goal,re.I):
        return None
    options=prepared["options"]
    if not options:return None
    obs=meta["observations"]
    mentions={c["name"] for c in obs if _hit(c["name"],goal)}
    if not mentions:return None
    names={"C"+str(i+1):c["name"] for i,c in enumerate(obs)}
    matched=[o for o in options if names[o["response"]] in mentions]
    if len(matched)!=1:return None
    target=matched[0]
    # An additional named input or output of another relation is ambiguous.
    others={names[o[k]] for o in options if o is not target for k in ("driver","response")}
    if mentions & others:return None
    # Both endpoints of the same option strengthen grounding; they do not
    # authorize a new direction. The direction was already checked in prepare.
    if mentions - {names[target["driver"]],names[target["response"]]}:return None
    return {"choice":target["id"]}

def _semantic_goal_match(prepared,meta):
    """Resolve one exact catalog term in a constrained affirmative goal.

    Entity linking uses the same reviewed alias catalog as mechanism retrieval.
    No fuzzy match, partial term, domain guess or unverified physics. Require
    unique mapping across all selected channels and a compatible relation kind.
    """
    goal=meta["goal"].strip()
    match=re.fullmatch(r"(?:只|仅)?(?:检测|评估|监测|检查|关注)\s*(.+?)\s*(跟踪|线性响应|响应)(?:偏离|误差|异常)?[。.!！]?",goal)
    if not match:return None
    term,kind=match.groups()
    if re.search(r"不|非|无|排除|或者|或是|同时|以及|和|与|、|[，,；;?？]",term):
        return None
    term=term.strip().casefold()
    catalog=load_catalog()
    aliases=[a for a in catalog["aliases"] if any(t.casefold()==term for t in a["terms"])]
    if not aliases or any(a["role"]!="response" for a in aliases):return None
    allowed={n.casefold() for a in aliases for n in a["columns"]}
    ids={"C"+str(i+1) for i,c in enumerate(meta["observations"]) if c["name"].casefold() in allowed}
    if len(ids)!=1:return None
    target=next(iter(ids))
    # More than one incoming relation to this response is ambiguous even if
    # their types differ; the user must identify the intended input.
    matched=[o for o in prepared["options"] if o["response"]==target]
    expected="tracking_difference" if kind=="跟踪" else "affine_response"
    if len(matched)!=1 or matched[0]["kind"]!=expected:return None
    return {"choice":matched[0]["id"]}

def mechanism_graph(prepared,meta):
    """Read-only local graph of admitted relations, not inferred causality."""
    if prepared["block"]:return {"nodes":[],"edges":[]}
    names={"C"+str(i+1):c["name"] for i,c in enumerate(meta["observations"])}
    edges=[{"id":o["id"],"source":names[o["driver"]],"target":names[o["response"]],
            "kind":o["kind"],"evidence":list(o["evidence"])} for o in prepared["options"]]
    return {"nodes":sorted({e[k] for e in edges for k in ("source","target")}),"edges":edges}

def diagnostic_subgraph(prepared,meta,target):
    """Collect upstream evidence paths for an exact target; never compose physics."""
    graph=mechanism_graph(prepared,meta)
    if target not in graph["nodes"]:return {"status":"NEEDS_CLARIFICATION","edges":[]}
    selected={}; visiting=set(); done=set()
    def visit(node):
        if node in visiting:raise ValueError("cyclic mechanism graph")
        if node in done:return
        visiting.add(node)
        for e in graph["edges"]:
            if e["target"]==node:
                selected[e["id"]]=e
                visit(e["source"])
        visiting.remove(node);done.add(node)
    try:visit(target)
    except ValueError:return {"status":"NEEDS_CLARIFICATION","edges":[]}
    if not selected:return {"status":"NEEDS_CLARIFICATION","edges":[]}
    return {"status":"REVIEW_REQUIRED","edges":sorted(selected.values(),key=lambda e:(e["source"],e["target"],e["kind"])),
            "execution_authorized":False,"semantic_truth_verified":False}

def _evidence_requirements(edge):
    """Static DOR evidence checklist; no automatic data request or retest."""
    if edge["kind"]=="tracking_difference":
        checks=[
            ("unit_consistency","核对指令与测量参量的工程单位相同且定义一致。",["operator","channel_metadata"]),
            ("sample_alignment","核对同一采样时刻对齐；存在滞后或时延时不得按同时刻关系直接处理。",["source_document","time_metadata"]),
            ("normal_reference","训练和校准样本须有可信正常依据。",["train","calibration"]),
            ("context_coverage","逐工况核对适用范围；未覆盖工况不得自动外推。",["context","train","calibration"]),
            ("chronological_validation","使用独立时间顺序验证区间检查误差与误报，并保留时间隔离。",["validation"])]
    else:
        checks=[
            ("normal_fit","响应参数仅由可信正常训练样本拟合。",["train"]),
            ("input_range","核对校准和验证输入处于训练支持范围内；禁止外推。",["train","calibration","validation"]),
            ("context_coverage","按工况检查响应关系稳定性，不能将相关性直接解释为因果。",["context","train","calibration","validation"]),
            ("residual_review","检查残差、非线性、滞后及漂移；不满足线性假设时应拒绝该模型。",["train","calibration","validation"]),
            ("chronological_validation","使用独立时间顺序验证区间检查残差和误报，并保留时间隔离。",["validation"])]
    return [{"id":key,"description":description,"evidence_roles":roles,"required":True} for key,description,roles in checks]

def diagnostic_task_plan(prepared,meta,target):
    """Compile a bounded advisory task DAG; never authorize provider execution."""
    sub=diagnostic_subgraph(prepared,meta,target)
    base={"schema":"AAS-ADVISORY-TASK-DAG/2","target":target,
          "execution_authorized":False,"semantic_truth_verified":False,
          "generation_calls":0,"tasks":[]}
    if sub["status"]!="REVIEW_REQUIRED":
        return {**base,"status":"NEEDS_CLARIFICATION"}
    edges=sub["edges"]
    pending={e["id"]:e for e in edges}
    done=set(); tasks=[]
    while pending:
        ready=[e for e in pending.values()
               if all(p["id"] in done for p in edges if p["target"]==e["source"])]
        if not ready:return {**base,"status":"NEEDS_CLARIFICATION"}
        for e in sorted(ready,key=lambda x:(x["source"],x["target"],x["kind"],x["id"])):
            dependencies=sorted("review:"+p["id"] for p in edges if p["target"]==e["source"])
            tasks.append({"id":"review:"+e["id"],"type":"review_relation",
                          "relation":{"kind":e["kind"],"driver":e["source"],"response":e["target"]},
                          "evidence":e["evidence"],"depends_on":dependencies,
                          "requires_operator_confirmation":True,
                          "provider_hint":"autogen","execution_authorized":False})
            done.add(e["id"]);del pending[e["id"]]
    requirements=[{"relation_id":e["id"],
                    "relation":{"kind":e["kind"],"driver":e["source"],"response":e["target"]},
                    "checks":_evidence_requirements(e)} for e in edges]
    evidence=sorted({sid for e in edges for sid in e["evidence"]})
    tasks.append({"id":"review:evidence","type":"review_evidence_sufficiency",
                  "depends_on":sorted(t["id"] for t in tasks),
                  "evidence":evidence,"requirements":requirements,
                  "active_discovery_gate":{
                      "contract":"DOR-ISGN-ACTIVE-DISCOVERY-ADVISORY/1.0",
                      "trigger":"multiple competing mechanism structures or unresolved hypothesis class",
                      "acceptance":["ADVISORY_ONLY","posterior mass equals 1","truth quarantine verified",
                                    "UNIQUE_SUPPORTED requires STABLE and complete hypothesis-space coverage"],
                      "refusal":["LIVE experiment","truth channels","raw experiment payload","diagnostic/root-cause/mechanism certification claims"],
                      "fallback":"ALTERNATIVES, UNIDENTIFIABLE, HYPOTHESIS_CLASS_INADEQUATE or BLOCKED; request evidence",
                      "execution_authorized":False},
                  "provider_hint":"DOR","requires_operator_confirmation":True,
                  "missing_evidence_policy":"request_operator_input",
                  "automatic_retest":False,"execution_authorized":False})
    return {**base,"status":"REVIEW_REQUIRED","tasks":tasks}

def route(prepared,meta,strategy,model_configured):
    """Triage by evidence, not model self-reported confidence."""
    if prepared["block"]:return "LOCAL_CLARIFICATION",None
    if strategy=="retrieval":return "LLM_SHORTLIST_SELECTION",None
    if len(prepared["options"])==1:
        return "LOCAL_UNIQUE_PROPOSAL",{"choice":prepared["options"][0]["id"]}
    if re.search(r"未决定|尚未确定|优先级不明|不分优先|同时关注|均需|都要|no priority|undecided",meta["goal"],re.I):
        return "LOCAL_MULTI_CLARIFICATION",{"choice":"NONE"}
    grounded=_goal_match(prepared,meta)
    if grounded is not None:return "LOCAL_GOAL_GROUNDED_PROPOSAL",grounded
    semantic=_semantic_goal_match(prepared,meta)
    if semantic is not None:return "LOCAL_CATALOG_GOAL_PROPOSAL",semantic
    if not model_configured:return "LOCAL_MULTI_CLARIFICATION",{"choice":"NONE"}
    return "LLM_SHORTLIST_SELECTION",None

def resolve(prepared,raw,meta,ev,ch):
    from scripts.server import diagnostic_mechanism_planner as p
    def question(code):
        ids=prepared["evidence_ids"][:8]
        return [],[{"code":code if code in p.QUESTION_CODES else "mapping" if code=="ambiguous" else "other","evidence":p._evidence(ids,ev),"question":QUESTION[code]}]
    if prepared["block"]:
        if raw is not None:raise ValueError("本地拒绝路径不得使用模型输出")
        return question(prepared["block"])
    if not isinstance(raw,dict) or set(raw)!={"choice"} or not isinstance(raw["choice"],str):
        raise ValueError("候选选择结构无效")
    if raw["choice"]=="NONE":return question("other")
    found=[x for x in prepared["options"] if x["id"]==raw["choice"]]
    if len(found)!=1:raise ValueError("模型选择了未检索到的候选")
    r=found[0];payload={"relations":[{"kind":r["kind"],"driver":r["driver"],"response":r["response"],"scope":"all","evidence":r["evidence"]}],"questions":[]}
    return p.validate(payload,meta,ev,ch)
