"""Predeclared DEV-only Pareto comparison. Not a qualification or FINAL gate.

Use equal support, known binary labels, 20 decided normal and 20 decided
abnormal rows per candidate; these are admission counts, not independent
events. No arbitrary engineering cost weights. No automatic tie-breaking.
"""
MIN_CLASS=20
def recommend(candidates,truth):
    rule={"min_decided_rows_per_class":MIN_CLASS,"require_all_dev_labels":True,
        "require_identical_supported_ids":True,"objectives":["false_alarms","misses"],
        "scope":"DEV_ONLY_NOT_DEPLOYMENT","independent_event_count_verified":False}
    def result(status,reason,**extra):return {"status":status,"reason":reason,"rule":rule,"candidate":None,**extra}
    if len(candidates)<2 or len(set(x["candidate"] for x in candidates))!=len(candidates):
        return result("INSUFFICIENT_EVIDENCE","至少需要两个不同的候选方案")
    if any(y not in (0,1) for y in truth.values()):
        return result("INSUFFICIENT_EVIDENCE","开发验证存在未知标签，不能比较完整误报漏报")
    masks=[];metrics={}
    for c in candidates:
        rows=c["validation"]
        if [r["id"] for r in rows]!=list(truth):raise ValueError("推荐数据行不一致")
        supported={r["id"] for r in rows if r["status"]=="SUPPORTED"}
        masks.append(supported)
        n=sum(truth[i]==0 for i in supported);a=sum(truth[i]==1 for i in supported)
        if min(n,a)<MIN_CLASS:
            return result("INSUFFICIENT_EVIDENCE","至少一个候选的已判定正常或异常行不足20，不能推荐")
        metrics[c["candidate"]]={"false_alarms":sum(truth[r["id"]]==0 and r["decision"]=="ABNORMAL" for r in rows if r["id"] in supported),
             "misses":sum(truth[r["id"]]==1 and r["decision"]=="NORMAL" for r in rows if r["id"] in supported),
             "decided_normal":n,"decided_abnormal":a}
    if any(s!=masks[0] for s in masks[1:]):
        return result("UNEQUAL_SUPPORT","候选可判定范围不同，不能以少判定换取较低错误率",comparisons=metrics)
    def better(a,b):
        x,y=metrics[a],metrics[b]
        return all(x[k]<=y[k] for k in rule["objectives"]) and any(x[k]<y[k] for k in rule["objectives"])
    names=list(metrics)
    frontier=[a for a in names if not any(better(b,a) for b in names if b!=a)]
    winners=[a for a in names if all(better(a,b) for b in names if b!=a)]
    if len(winners)!=1:
        return result("NO_UNIQUE_RECOMMENDATION","候选存在并列或误报漏报取舍，保留非劣方案",comparisons=metrics,non_dominated=frontier)
    return {"status":"DEV_RECOMMENDED","candidate":winners[0],"rule":rule,"comparisons":metrics,
        "non_dominated":frontier,"reason":"相同已判定行上，该候选误报与漏报均不劣于其他方案，且对每个方案至少一项更少；仅推荐进入后续独立留出检验。"}
