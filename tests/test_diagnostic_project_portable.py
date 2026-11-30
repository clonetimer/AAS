"""P4 package data, provider pinning and media integrity contracts."""
from pathlib import Path

import pytest

from scripts import build_diagnostic_portable as builder
from scripts import migrate_diagnostic_projects as migration
from scripts import verify_diagnostic_portable as verifier

ROOT = Path(__file__).resolve().parents[1]


def test_project_example_only_changes_synthetic_column_names(tmp_path):
    source = tmp_path / "web/visualization/diagnostic-design-example.csv"
    source.parent.mkdir(parents=True)
    original = (ROOT/"web/visualization/diagnostic-design-example.csv").read_bytes()
    source.write_bytes(original)
    builder.prepare_project_example(tmp_path)
    header, rows = (tmp_path/"examples/project-telemetry.csv").read_bytes().split(b"\n", 1)
    assert header.rstrip(b"\r") == b"time_s,command_u,response_y,mode,label"
    assert rows == original.split(b"\n", 1)[1]
    source.write_bytes(b"unexpected,header\n1,2\n")
    with pytest.raises(ValueError, match="header"):
        builder.prepare_project_example(tmp_path)


def test_launcher_overrides_host_providers_without_changing_conventional_install():
    start = (ROOT/"deploy/windows/Start-AAS.ps1").read_text(encoding="utf-8-sig")
    body = start.split('if ($portable) {\n    $python', 1)[1].split('\n}', 1)[0]
    for name, relative in (("AAS_DESIGN_PROVIDER_ROOT", "runtime/diagnostic_design"),
                           ("AAS_WORKBENCH_AUTOGEN_ROOT", "runtime/diagnostic_mechanism_design"),
                           ("AAS_DISCOVERY_PROVIDER_ROOT", "runtime/diagnostic_discovery")):
        assert "$env:" + name + " = Join-Path $Root '" + relative.replace("/", "\\") + "'" in body
    assert "$env:AAS_DESIGN_PYTHON = $python" in body
    # An installation can separately opt into the existing model suggestion feature.
    assert "AAS_PLANNER_" not in body and "OPENAI_API_KEY" not in body
    assert "if ($portable) { $argumentLine = '-B ' + $argumentLine }" in start
    assert '$launchUrl = "http://127.0.0.1:$Port/"' in start
    assert "$launchUrl +=" not in start


def test_exact_providers_prepared_and_integrity_checked(tmp_path):
    # CI has independent shallow checkouts. A full developer checkout can
    # supply both pinned commits using the same upstream repository.
    baseline, mechanism, dor = (ROOT/"upstream"/name for name in ("autogen", "autogen-mechanism", "dor"))
    if not all(p.is_dir() for p in (baseline, mechanism, dor)):
        baseline = mechanism = ROOT.parent/"autogen-upstream"
        dor = ROOT.parent/"dor-upstream"
    if not all(p.is_dir() for p in (baseline, mechanism, dor)):
        pytest.skip("exact provider checkouts required")
    builder.prepare_project_providers(tmp_path, baseline, mechanism, dor)
    verifier.verify_providers(tmp_path)
    for folder, name in (("diagnostic_discovery", "isgn_active_discovery.py"),
                         ("diagnostic_mechanism_design", "aas_workbench_bridge.py"),
                         ("diagnostic_design", "normal_anomaly_design.py")):
        path = tmp_path/"runtime"/folder/name
        original = path.read_bytes()
        path.write_bytes(original+b"\n")
        with pytest.raises(ValueError):
            verifier.verify_providers(tmp_path)
        path.write_bytes(original)
    extra = tmp_path/"runtime/diagnostic_discovery/extra.py"
    extra.write_text("# external module", encoding="utf-8")
    with pytest.raises(ValueError):
        verifier.verify_providers(tmp_path)


def test_full_manifest_detects_missing_changed_and_unlisted_program_files(tmp_path):
    entries = {}
    for name in verifier.REQUIRED_FILES:
        path = tmp_path/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"sample")
        entries[name] = {"sha256": verifier.sha(path), "bytes": path.stat().st_size}
    verifier.verify_files(tmp_path, entries)
    # Projects created after deployment stay outside the immutable file roster.
    database = tmp_path/"datasets/diagnostic_workbench/projects.sqlite3"
    database.parent.mkdir(parents=True)
    database.write_bytes(b"user data")
    with migration._exclusive(tmp_path):
        pass
    assert (tmp_path/".aas-project-migration.lock").read_bytes() == b"0"
    verifier.verify_files(tmp_path, entries)
    with pytest.raises(ValueError):
        verifier.verify_files(tmp_path, {k:v for k,v in entries.items() if k != "examples/project-telemetry.csv"})
    example = tmp_path/"examples/project-telemetry.csv"
    example.write_bytes(b"tamper")
    with pytest.raises(ValueError):
        verifier.verify_files(tmp_path, entries)
    example.write_bytes(b"sample")
    extra = tmp_path/"scripts/unlisted.py"
    extra.write_bytes(b"unknown")
    with pytest.raises(ValueError):
        verifier.verify_files(tmp_path, entries)
