"""R4.17 multi-step, evaluator-separated synthetic budget experiment.

Actual pinned DOR/ISGN rank/update/stability functions; no LLM or actuators.
The policy sees only the declared likelihood bank, current budget and the
observations returned by a replay callback. Truth and unopened outcomes stay
on the evaluator side. This authored abstract feature model is not an EHSS,
flight, or independently measured device validation.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import numpy as np
from scripts.server import diagnostic_active_discovery as discovery

SCHEMA="AAS-P1C-R417-MULTISTEP-BUDGET/1"
PROTOCOL={"seed_bank":41701,"seed_evaluation":41702,"bank_samples":48,
          "in_range_per_family":20,"out_of_bank":12,"budgets":[0.,.5,1.,1.5,2.,2.5,3.],
          "policies":["family_adaptive","structure_adaptive","family_fixed_prior"],
          "family_threshold":.9,"minimum_observations":2,
          "independent_stability_required":True,"resample_threshold":0.,
          "probe_costs":{"nuisance":.25,"weak":.25,"mid":.5,"fast":.75,"slow":.75,"reverse":1.25},
          "model_scope":"AUTHORED_ABSTRACT_FEATURE_REPLAY_NOT_PHYSICAL_DEVICE",
          "truth_in_policy":False,"llm_calls":0,"execution_authorized":False}

def _mean(e,f,n):
    # f is a latent family sign; n is an independent nuisance parameter.
    # Some probes identify n more readily than f. Fast/slow are complementary.
    return {"nuisance":2.5*n,"weak":.20*f,"mid":.60*f+.3*n,
            "fast":1.0*f+1.0*n,"slow":1.0*f-1.0*n,"reverse":1.45*f+.10*n}[e]

def make_bank(isgn):
    rng=np.random.default_rng(PROTOCOL["seed_bank"])
    experiments=[isgn.ExperimentCandidate(experiment_id=e,repeats=1,unit_cost=cost,
                 execution_mode="SIMULATION",safety_eligible=True)
                 for e,cost in PROTOCOL["probe_costs"].items()]
    particles=[];samples={};partition={}
    for family,f in (("A",-1),("B",1)):
        for j,n in enumerate((-1.,0.,1.)):
            pid=f"{family}{j}";partition[pid]=family
            particles.append(isgn.ParameterParticle(pid,pid,{"nuisance":n}))
            for e in experiments:
                samples[(pid,e.experiment_id,1)]=rng.normal(_mean(e.experiment_id,f,n),.58,
                    size=(PROTOCOL["bank_samples"],1))
    bank=isgn.ParticleSimulationBank(samples,covariance_floor=[.20])
    grouped=[isgn.ParameterParticle(p.particle_id,partition[p.structure_id],p.parameters) for p in particles]
    w=[1./len(particles)]*len(particles)
    structure_prior=isgn.ParameterParticleSMC(particles,weights=w,seed=17)
    family_prior=isgn.ParameterParticleSMC(grouped,weights=w,seed=17)
    return structure_prior,family_prior,bank,experiments

def make_evaluation():
    rng=np.random.default_rng(PROTOCOL["seed_evaluation"])
    cases=[]
    for family,f,count in (("A",-1,PROTOCOL["in_range_per_family"]),("B",1,PROTOCOL["in_range_per_family"]),
                           ("OUT_OF_BANK",1,PROTOCOL["out_of_bank"])):
        for i in range(count):
            n=float(rng.uniform(-1,1))
            # Independent continuous latent nuisance and measurement draws;
            # never sample an observation from the fitted bank itself.
            observations={e:[float(_mean(e,f,n)+rng.normal(0,.64)+(8.5 if family=="OUT_OF_BANK" else 0.))]
                          for e in PROTOCOL["probe_costs"]}
            cases.append({"id":f"{family}_{i:02d}","truth":family,"observations":observations})
    return cases

def plan_replay(isgn,structure_prior,family_prior,bank,experiments,*,policy,budget,observe):
    """The policy never receives truth or the mapping of unopened observations."""
    if policy not in PROTOCOL["policies"] or budget not in PROTOCOL["budgets"]:
        raise ValueError("unregistered policy or budget")
    fam=family_prior.copy()
    structure=structure_prior.copy()
    remaining=list(experiments);history=[];steps=[];spent=0.;adequate=True
    estimate=None
    fixed=isgn.rank_experiments(family_prior,bank,remaining,remaining_budget=max(PROTOCOL["budgets"])) if policy=="family_fixed_prior" else []
    fixed_order=[r.experiment_id for r in fixed if r.expected_structure_information_gain_bits>1e-9]
    while remaining and adequate:
        left=budget-spent
        affordable=[e for e in remaining if e.cost<=left+1e-12]
        if not affordable:break
        if policy=="family_fixed_prior":
            chosen=next((e for eid in fixed_order for e in affordable if e.experiment_id==eid),None)
        else:
            posterior=fam if policy=="family_adaptive" else structure
            ranked=isgn.rank_experiments(posterior,bank,affordable,remaining_budget=max(left,0.))
            best=next((x for x in ranked if x.expected_structure_information_gain_bits>1e-9),None)
            chosen=next((e for e in affordable if best and e.experiment_id==best.experiment_id),None)
        if chosen is None:break
        eid=chosen.experiment_id
        # Only now may the policy request the one selected replay observation.
        y=np.asarray(observe(eid),dtype=float)
        if y.shape!=(1,) or not np.isfinite(y).all():raise ValueError("invalid observed feature")
        spent+=chosen.cost
        remaining=[e for e in remaining if e.experiment_id!=eid]
        adequacy=isgn.predictive_adequacy(fam,bank,eid,y,repeats=1)
        adequate=adequacy["status"]=="ADEQUATE"
        if adequate:
            fam.update(bank,eid,y,repeats=1,resample_threshold=0.)
            structure.update(bank,eid,y,repeats=1,resample_threshold=0.)
            history.append((eid,y,1))
        post=fam.structure_posterior()
        stability=isgn.assess_evidence_stability(fam,family_prior,bank,history)
        top=max(post,key=post.get)
        if (adequate and len(history)>=PROTOCOL["minimum_observations"]
            and post[top]>=PROTOCOL["family_threshold"] and stability.status=="STABLE"):
            estimate=top
        steps.append({"experiment_id":eid,"spent":spent,"adequate":adequate,
                      "family_mass":post,"stability":stability.status,"estimate":estimate})
        if estimate is not None:break
    if spent>budget+1e-9 or len({s["experiment_id"] for s in steps})!=len(steps):raise AssertionError("budget/replay violation")
    return {"research_estimate":estimate if adequate else None,"spent":spent,
            "observations_requested":len(steps),"adequate":adequate,
            "family_mass":fam.structure_posterior(),"steps":steps,
            "execution_authorized":False,"physical_truth_verified":False}

def _rates(rows):
    known=[r for r in rows if r["truth"]!="OUT_OF_BANK"];ood=[r for r in rows if r["truth"]=="OUT_OF_BANK"]
    correct=sum(r["decision"]["research_estimate"]==r["truth"] for r in known)
    wrong=sum(r["decision"]["research_estimate"] not in (None,r["truth"]) for r in known)
    abstain=sum(r["decision"]["research_estimate"] is None for r in known)
    return {"known_cases":len(known),"correct":correct,"wrong":wrong,"abstain":abstain,
            "correct_rate":correct/len(known),"nonidentification_or_wrong_rate":(wrong+abstain)/len(known),
            "wrong_rate":wrong/len(known),"ood_cases":len(ood),
            "ood_false_decisions":sum(r["decision"]["research_estimate"] is not None for r in ood),
            "ood_inadequacy_detected":sum(not r["decision"]["adequate"] for r in ood),
            "mean_spent_known":float(np.mean([r["decision"]["spent"] for r in known])),
            "mean_observations_known":float(np.mean([r["decision"]["observations_requested"] for r in known]))}

def run(output):
    if np.__version__!="2.2.6":raise RuntimeError("exact numerical runtime required")
    raw=discovery._source_bytes(os.environ["AAS_DISCOVERY_PROVIDER_ROOT"])
    isgn=discovery._load("aas_r417_pinned_isgn",raw["isgn_active_discovery.py"])
    sp,fp,bank,experiments=make_bank(isgn)
    cases=make_evaluation();rows=[];summary=[]
    # All policies and budgets use identical previously generated outcomes.
    for budget in PROTOCOL["budgets"]:
        for policy in PROTOCOL["policies"]:
            cell=[]
            for case in cases:
                requested=set()
                def observe(eid):
                    if eid in requested:raise AssertionError("replayed same observation twice")
                    requested.add(eid)
                    return list(case["observations"][eid])
                d=plan_replay(isgn,sp,fp,bank,experiments,policy=policy,budget=budget,observe=observe)
                assert len(requested)==d["observations_requested"]
                cell.append({"id":case["id"],"truth":case["truth"],"budget":budget,"policy":policy,"decision":d})
            rows.extend(cell);summary.append({"budget":budget,"policy":policy,**_rates(cell)})
    report={"schema":SCHEMA,"protocol":PROTOCOL,"protocol_sha256":hashlib.sha256(discovery.encode(PROTOCOL)).hexdigest(),
            "evaluation_sha256":hashlib.sha256(discovery.encode(cases)).hexdigest(),
            "provider_commit":discovery.DOR_COMMIT,"provider_blob":discovery.SOURCES["isgn_active_discovery.py"][1],
            "numpy_version":np.__version__,"cases":len(cases),"summary":summary,"rows":rows,
            "llm_calls":0,"llm_tokens":0,"execution_authorized":False,"physical_truth_verified":False,
            "independent_device_validation":False}
    p=Path(output);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf-8")
    print("R417_MULTISTEP",json.dumps(summary),flush=True)
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--output",required=True);run(p.parse_args().output)
