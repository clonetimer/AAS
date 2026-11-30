"""Verify the local Windows P4 runtime and shipped files without network access."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import struct
import sys
from importlib.metadata import version

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.build_windows_offline_package import parse_lock
from scripts.server import diagnostic_active_discovery as discovery
from scripts.server import diagnostic_design_worker as baseline
from scripts.server import diagnostic_workbench_autogen as mechanism

SCHEMA = "AAS-DIAGNOSTIC-PORTABLE/2"
PRODUCT_NAME = "AAS 诊断项目 Windows 离线便携版"
PRODUCT_VERSION = "P4"
SCOPE = "DIAGNOSTIC_PROJECTS_AND_BASELINE"
GUIDE = "docs/P1C_PRODUCT_R1_P4_WINDOWS.md"
PROVIDER_COMMITS = {
    "autogen": baseline.AUTOGEN_COMMIT, "dor": baseline.DOR_COMMIT,
    "discovery_dor": discovery.DOR_COMMIT, "mechanism_autogen": mechanism.AUTOGEN_COMMIT,
}
PROVIDER_BLOBS = {
    "diagnostic_design": {k: spec[2] for k, spec in baseline.PROVIDERS.items()},
    "diagnostic_discovery": {k: spec[1] for k, spec in discovery.SOURCES.items()},
    "diagnostic_mechanism_design": mechanism.BLOBS,
}
REQUIRED_FILES = {
    ".python311/python.exe", ".python311/python311._pth", "Start-AAS.cmd", "Start-AAS.ps1",
    "Stop-AAS.cmd", "Stop-AAS.ps1", "Migrate-Projects.cmd", "验证完整性.cmd", "使用说明.txt",
    "runtime/provenance.json", "requirements-diagnostic-portable-lock.txt", GUIDE,
    "scripts/visualization_server.py", "scripts/verify_diagnostic_portable.py", "scripts/migrate_diagnostic_projects.py",
    "scripts/server/diagnostic_workbench_projects.py", "scripts/server/diagnostic_workbench_detection.py",
    "web/visualization/mechanism-workbench.html", "web/visualization/diagnostic-design.html",
    "web/visualization/diagnostic-design-example.csv", "web/visualization/mechanism-example.js",
    "web/visualization/workbench-tabs.js", "web/visualization/workbench-tabs.css",
    "web/visualization/diagnostic-tabs.js", "web/visualization/diagnostic-cases.js",
    "web/visualization/workbench-route.js", "web/visualization/examples/uci-hydraulic/source.txt",
    "web/visualization/examples/uci-hydraulic/cycle-1788.csv", "web/visualization/examples/uci-hydraulic/cycle-1921.csv",
    "web/visualization/model-portfolio-synthetic-example.json",
    "examples/project-telemetry.csv", "runtime/diagnostic_design/PROVENANCE.json",
    "runtime/diagnostic_mechanism_design/PROVENANCE.json",
} | {f"runtime/{folder}/{name}" for folder, blobs in PROVIDER_BLOBS.items() for name in blobs}
USER_DIRECTORIES = {"configs", "datasets", "logs", "models", "outputs"}
MARKER = "portable-diagnostic.json"


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def verify_providers(root):
    root = Path(root).resolve()
    runtime = root/"runtime"
    baseline.verify_runtime(runtime/"diagnostic_design")
    discovery._source_bytes(runtime/"diagnostic_discovery")
    mechanism.verify(runtime/"diagnostic_mechanism_design")
    for folder, blobs in PROVIDER_BLOBS.items():
        directory = runtime/folder
        if directory.resolve() != directory or runtime.resolve() != runtime:
            raise ValueError("external portable provider directory: " + folder)
        expected = set(blobs)
        if folder != "diagnostic_discovery":
            expected.add("PROVENANCE.json")
        actual = {p.relative_to(directory).as_posix() for p in directory.rglob("*") if p.is_file()}
        if actual != expected:
            raise ValueError("portable provider roster mismatch: " + folder)


def verify_files(root, entries):
    root = Path(root).resolve()
    if not isinstance(entries, dict) or not REQUIRED_FILES.issubset(entries):
        raise ValueError("portable manifest lacks required P4 files")
    seen = set()
    for name, meta in entries.items():
        rel = PurePosixPath(name)
        p = root/rel
        if (rel.is_absolute() or rel.as_posix() != name or "\\" in name or ":" in name or ".." in rel.parts
                or p.resolve() != p or root not in p.parents or name.casefold() in seen
                or not p.is_file() or p.stat().st_size != meta["bytes"] or sha(p) != meta["sha256"]):
            raise ValueError("portable package integrity failure: " + name)
        seen.add(name.casefold())

    # Ignore only user-created state. Shipped defaults under configs/datasets
    # have already been verified above. Unexpected program files fail full verification.
    for directory, folders, files in os.walk(root):
        current = Path(directory)
        if current == root:
            folders[:] = [name for name in folders if name not in USER_DIRECTORIES]
        if any((current/name).resolve() != current/name for name in folders):
            raise ValueError("external directory in portable package: " + str(current))
        for name in files:
            rel = (current/name).relative_to(root).as_posix()
            if rel == ".aas-project-migration.lock":
                # The stopped migration leaves its one-byte OS lock in place.
                lock = current/name
                if lock.resolve() == lock and lock.stat().st_size == 1 and lock.read_bytes() == b"0":
                    continue
            if rel not in entries and rel not in (MARKER, ".aas-service.json"):
                raise ValueError("unlisted portable package file: " + rel)


def verify(root=ROOT, runtime_only=False):
    root = Path(root).resolve()
    marker = json.loads((root/MARKER).read_text(encoding="utf-8"))
    if (marker.get("schema") != SCHEMA or marker.get("product_version") != PRODUCT_VERSION
            or marker.get("product_name") != PRODUCT_NAME or marker.get("scope") != SCOPE
            or marker.get("provider_commits") != PROVIDER_COMMITS
            or not re.fullmatch(r"[0-9a-f]{40}", marker.get("source_commit", ""))):
        raise ValueError("portable manifest version mismatch")
    if (sys.version_info[:3] != (3, 11, 9) or struct.calcsize("P") != 8
            or Path(sys.executable).resolve() != (root/".python311/python.exe").resolve()):
        raise ValueError("bundled interpreter mismatch")
    provenance = json.loads((root/"runtime/provenance.json").read_text(encoding="utf-8"))
    if (provenance.get("provider_blobs") != PROVIDER_BLOBS or provenance.get("provider_commits") != PROVIDER_COMMITS
            or provenance.get("source_commit") != marker["source_commit"]):
        raise ValueError("portable runtime provenance mismatch")
    verify_providers(root)
    packages = dict(parse_lock(root/"requirements-diagnostic-portable-lock.txt"))
    if packages != marker["packages"]:
        raise ValueError("portable dependency lock mismatch")
    for name, expected in packages.items():
        if version(name) != expected:
            raise ValueError("dependency version mismatch: " + name)
    # Dynamic imports prove linked DLLs and Excel parsing work on this computer.
    import numpy, scipy, pandas, sklearn, yaml, psutil, pydantic, requests, zstandard
    import openpyxl, defusedxml
    from openpyxl.xml import DEFUSEDXML
    if not DEFUSEDXML:
        raise ValueError("Excel security parser unavailable")
    if not runtime_only:
        verify_files(root, marker["entries"])
    return {"status": "PASS", "product_version": PRODUCT_VERSION, "runtime": sys.version.split()[0],
            "packages": packages, "provider_commits": PROVIDER_COMMITS, "runtime_only": runtime_only}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runtime-only", action="store_true")
    args = parser.parse_args()
    print(json.dumps(verify(runtime_only=args.runtime_only), ensure_ascii=True))


if __name__ == "__main__":
    main()
