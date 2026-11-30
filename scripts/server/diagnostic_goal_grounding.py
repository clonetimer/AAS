"""R4.12: conservative, local goal-to-hypothesis entity linking.

Reuse the reviewed relation catalog plus a bounded engineering vocabulary.
Aliases only identify existing observable columns; they never prove a physical
relation, infer direction, create a mechanism, or authorize an experiment.
"""
import re

VERSION = "AAS-P1C-GOAL-GROUNDING/1"

# General engineering quantity terms, not device-specific rules or labels.
# Names must have a matching whole component (or a declared catalog alias).
QUANTITIES = {
    "pressure": (("pressure", "压力", "压强"), ("pressure", "压力", "压强")),
    "temperature": (("temperature", "thermal", "温度", "热控"), ("temp", "temperature", "thermal", "温度")),
    "speed": (("rotational speed", "rotation speed", "speed", "rpm", "转速"), ("speed", "rpm", "转速")),
    "position": (("position", "displacement", "opening", "位置", "位移", "开度"), ("pos", "position", "displacement", "opening", "位置", "位移", "开度")),
    "voltage": (("voltage", "电压"), ("voltage", "电压")),
    "current": (("electric current", "electrical current", "电流"), ("current", "电流")),
    "torque": (("torque", "力矩", "转矩"), ("torque", "力矩", "转矩")),
    "power": (("power", "功率"), ("power", "功率")),
    "flow": (("flow rate", "流量"), ("flow", "流量")),
    "vibration": (("vibration", "振动"), ("vibration", "振动")),
    "acceleration": (("acceleration", "加速度"), ("acceleration", "accel", "加速度")),
    "frequency": (("frequency", "频率"), ("frequency", "freq", "频率")),
}
FAMILIES = {
    "tracking_difference": ("tracking", "tracking error", "跟踪", "跟随"),
    "affine_response": ("linear", "affine", "proportional", "线性", "比例"),
    "lagged_response": ("lag", "lagged", "delay", "time constant", "滞后", "时延", "延迟", "时间常数"),
    "saturation": ("saturation", "clipping", "饱和", "限幅"),
    "hysteresis": ("hysteresis", "滞回", "迟滞", "回线"),
    "context_dependent": ("context-dependent", "mode-dependent", "工况依赖", "工况相关"),
}
EXPAND = {"pos": "position", "temp": "temperature", "rpm": "speed",
          "cmd": "command", "meas": "measured", "freq": "frequency",
          "accel": "acceleration"}
# No inference of mechanism from reversal alone: backlash and other structures
# can also explain that symptom.
BLOCK = re.compile(
    r"\b(?:not|except|exclude|excluding|without|rather than|instead of|or|either|versus|whether)\b"
    r"|不是|而非|排除|不考虑|不检查|不检测|不评估|不要|不关注|是否|或者|或是|非线性|[?？]",
    re.I,
)
SPLIT = re.compile(r"\band\b|\bplus\b|以及|并且|(?<!饱)和|与|[、,，;；]", re.I)
MAX_SEGMENTS = 8


def vocabulary(catalog):
    return {"version": VERSION, "quantities": QUANTITIES, "families": FAMILIES,
            "name_expansion": EXPAND, "aliases": catalog["aliases"],
            "base_catalog_schema": catalog["schema"],
            "block_pattern": BLOCK.pattern, "split_pattern": SPLIT.pattern}


def _spans(term, text):
    if term.isascii():
        pattern = r"(?<![A-Za-z0-9_])" + re.escape(term) + r"(?![A-Za-z0-9_])"
    else:
        pattern = re.escape(term)
    return [(m.start(), m.end()) for m in re.finditer(pattern, text, re.I)]


def _name_parts(name):
    return re.findall(r"[a-z0-9]+", name.casefold())


def _channel_terms(observations, catalog):
    names = sorted({row["name"] for row in observations})
    terms = {}

    def add(term, name, priority, kind):
        if not term or len(term.strip()) < 2:
            return
        key = (term.casefold(), priority, kind)
        terms.setdefault(key, set()).add(name)

    for name in names:
        add(name, name, 3, "exact_channel")
        parts = _name_parts(name)
        if len(parts) > 1:
            add(" ".join(parts), name, 2, "derived_name")
            add(" ".join(EXPAND.get(x, x) for x in parts), name, 2, "derived_name")
        for concept, (goal_terms, name_terms) in QUANTITIES.items():
            if any(t in parts if t.isascii() else t in name for t in name_terms):
                for term in goal_terms:
                    add(term, name, 1, "quantity:" + concept)
    for alias in catalog["aliases"]:
        columns = {x.casefold() for x in alias["columns"]}
        for name in names:
            if name.casefold() in columns:
                for term in alias["terms"]:
                    add(term, name, 2, "catalog_alias")
    return terms


def _channel_hits(text, terms, offset):
    # Specific phrases override contained generic quantity mentions. Equal
    # spans at equal priority retain all competing observable names.
    groups = {}
    for (term, priority, kind), names in terms.items():
        for start, end in _spans(term, text):
            entry = groups.setdefault((start, end, priority), {"names": set(), "kinds": set()})
            entry["names"].update(names)
            entry["kinds"].add(kind)
    selected = []
    for (start, end, priority), item in sorted(
        groups.items(), key=lambda row: (-row[0][2], -(row[0][1]-row[0][0]), row[0][0])
    ):
        if any(start < h["end"]-offset and end > h["start"]-offset for h in selected):
            continue
        selected.append({"start": offset+start, "end": offset+end,
                         "text": text[start:end], "channel_names": sorted(item["names"]),
                         "kinds": sorted(item["kinds"])})
    return sorted(selected, key=lambda h: (h["start"], h["end"]))


def _family_hits(text, offset):
    return sorted(
        [{"family": family, "start": offset+a, "end": offset+b, "text": text[a:b]}
         for family, terms in FAMILIES.items() for term in terms for a,b in _spans(term, text)],
        key=lambda h: (h["start"], h["end"], h["family"]),
    )


def resolve(goal, observations, candidates, catalog):
    """Return a relevance selection or clarification, not a diagnosis.

    All clauses must resolve independently. Every target channel must belong
    to the admitted pair, and at least one must be its response. A family-only
    request can select one uniquely matching candidate. No rank/tie guess.
    """
    terms = _channel_terms(observations, catalog)
    # Recognize requested quantities even when no matching observable exists.
    for concept, (goal_terms, _) in QUANTITIES.items():
        for term in goal_terms:
            terms.setdefault((term.casefold(), 1, "quantity:"+concept), set())
    alternatives = [{"id": c["id"], "family": c["family"],
                     "driver": c["driver"]["name"], "response": c["response"]["name"],
                     "support_status": c["support_status"]} for c in candidates]
    segments = []

    def finish(reason, chosen=()):
        return {"version": VERSION, "reason": reason, "segments": segments,
                "selected_candidate_ids": sorted(set(chosen)),
                "alternatives": alternatives,
                "requires_operator_review": True,
                "semantic_truth_verified": False, "execution_authorized": False}

    if not candidates:
        return finish("NO_CANDIDATES")
    if BLOCK.search(goal):
        return finish("NEGATION_OR_UNRESOLVED_INTENT")
    intervals = []
    start = 0
    for m in SPLIT.finditer(goal):
        intervals.append((start, m.start()))
        start = m.end()
    intervals.append((start, len(goal)))
    intervals = [(a,b) for a,b in intervals if goal[a:b].strip()]
    if not intervals or len(intervals) > MAX_SEGMENTS:
        return finish("GOAL_SEGMENT_BUDGET")
    chosen = []
    failed = False
    for a,b in intervals:
        part = goal[a:b]
        hits = _channel_hits(part, terms, a)
        families = _family_hits(part, a)
        family_set = {h["family"] for h in families}
        matches = []
        # Do not use family-only selection to ignore a recognized but missing
        # channel, nor silently collapse conflicting/ambiguous aliases.
        if (hits or families) and len(family_set) <= 1:
            for candidate in candidates:
                driver = candidate["driver"]["name"]
                response = candidate["response"]["name"]
                pair = {driver, response}
                if family_set and candidate["family"] not in family_set:
                    continue
                if hits:
                    if any(not h["channel_names"] or
                           not set(h["channel_names"]).issubset(pair) for h in hits):
                        continue
                    if not any(response in h["channel_names"] for h in hits):
                        continue
                matches.append(candidate)
        status = "MATCHED"
        if len(matches) != 1:
            status = "AMBIGUOUS_OR_UNGROUNDED"
        elif matches[0]["support_status"] != "TEXT_SUPPORTED":
            status = "EVIDENCE_REVIEW_REQUIRED"
        if status == "MATCHED":
            chosen.append(matches[0]["id"])
        else:
            failed = True
        segments.append({"start": a, "end": b, "channel_hits": hits,
                         "family_hits": families, "status": status,
                         "matched_candidate_ids": sorted(c["id"] for c in matches)})
    # A partial match cannot silently discard another requested target.
    return finish("CLARIFY_TARGET_OR_FAMILY" if failed else "GROUNDED",
                  () if failed else chosen)
