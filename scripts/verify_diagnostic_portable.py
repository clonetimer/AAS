"""Validate the portable runtime before opening AAS; no network or installation."""
from __future__ import annotations
import argparse,hashlib,json,struct,sys
from pathlib import Path
from importlib.metadata import version

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.server.diagnostic_design_worker import verify_runtime, AUTOGEN_COMMIT,DOR_COMMIT

def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()

def verify(root=ROOT,runtime_only=False):
    root=Path(root).resolve();marker=json.loads((root/"portable-diagnostic.json").read_text(encoding="utf-8"))
    if marker["schema"]!="AAS-DIAGNOSTIC-PORTABLE/1" or marker["provider_commits"]!={"autogen":AUTOGEN_COMMIT,"dor":DOR_COMMIT}:
        raise ValueError("portable manifest version mismatch")
    if sys.version_info[:3]!=(3,11,9) or struct.calcsize("P")!=8 or Path(sys.executable).resolve()!=(root/".python311/python.exe").resolve():
        raise ValueError("bundled interpreter mismatch")
    verify_runtime(root/"runtime/diagnostic_design")
    for name,expected in marker["packages"].items():
        if version(name)!=expected:raise ValueError("dependency version mismatch: "+name)
    # Actual imports prove DLLs and security parser load, not merely filenames.
    import numpy, scipy, pandas, sklearn, yaml, psutil, pydantic, requests, zstandard
    import openpyxl,defusedxml
    from openpyxl.xml import DEFUSEDXML
    if not DEFUSEDXML:raise ValueError("Excel security parser unavailable")
    if not runtime_only:
        entries=marker["entries"];seen=set()
        for name,meta in entries.items():
            p=root/name
            if root not in p.resolve().parents or p.is_symlink() or name.casefold() in seen or not p.is_file() or p.stat().st_size!=meta["bytes"] or sha(p)!=meta["sha256"]:
                raise ValueError("portable package integrity failure: "+name)
            seen.add(name.casefold())
    return {"status":"PASS","runtime":sys.version.split()[0],"packages":marker["packages"],"provider_commits":marker["provider_commits"],"runtime_only":runtime_only}

def main():
    p=argparse.ArgumentParser();p.add_argument("--runtime-only",action="store_true");a=p.parse_args()
    print(json.dumps(verify(runtime_only=a.runtime_only),ensure_ascii=True))
if __name__=="__main__":main()
