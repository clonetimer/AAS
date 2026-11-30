"""Prepare a small exact-source provider bundle from local Git checkouts.
Run on a build machine, not as an automatic network action on the user PC.
"""
from pathlib import Path
import argparse
import json
import subprocess
from scripts.server.diagnostic_design_worker import AUTOGEN_COMMIT,DOR_COMMIT,PROVIDERS,git_blob,verify_runtime

def prepare(autogen,dor,out):
    paths={"autogen":Path(autogen),"dor":Path(dor)}
    refs={"autogen":AUTOGEN_COMMIT,"dor":DOR_COMMIT}
    out=Path(out)
    if out.exists():raise ValueError("output directory already exists")
    contents={}
    for dest,(repo,path,sha) in PROVIDERS.items():
        spec=refs[repo]+":"+path
        actual=subprocess.check_output(["git","-C",str(paths[repo]),"rev-parse",spec],text=True).strip()
        if actual!=sha:raise ValueError("upstream blob mismatch: "+path)
        raw=subprocess.check_output(["git","-C",str(paths[repo]),"cat-file","blob",sha])
        if git_blob(raw)!=sha:raise ValueError("upstream bytes mismatch")
        contents[dest]=raw
    out.mkdir(parents=True)
    for dest,raw in contents.items():
        p=out/dest;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
    (out/"PROVENANCE.json").write_text(json.dumps({"commits":refs,"blobs":{k:v[2] for k,v in PROVIDERS.items()}},indent=2),encoding="utf-8")
    verify_runtime(out)
    return out
def main():
    p=argparse.ArgumentParser();p.add_argument("--autogen",required=True);p.add_argument("--dor",required=True);p.add_argument("--out",required=True)
    a=p.parse_args();print(prepare(a.autogen,a.dor,a.out))
if __name__=="__main__":main()
