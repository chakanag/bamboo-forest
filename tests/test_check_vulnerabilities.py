"""scripts/check_vulnerabilities.py: 두 검사 도구의 결과를 읽고 실패로 칠지 정하는 부분."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_vulnerabilities.py"
spec = importlib.util.spec_from_file_location("check_vulnerabilities", SCRIPT)
cv = importlib.util.module_from_spec(spec)
sys.modules["check_vulnerabilities"] = cv
spec.loader.exec_module(cv)

FOUND = cv.Finding("jinja2", "2.10", "CVE-2019-10906", "2.10.1")


def test_pip_audit_merges_duplicate_advisories():
    vuln = {"id": "PYSEC-2019-217", "aliases": ["CVE-2019-10906"], "fix_versions": ["2.10.1"]}
    report = {
        "dependencies": [
            {"name": "jinja2", "version": "2.10", "vulns": [vuln, dict(vuln)]},
            {"name": "redis", "version": "5.2.1", "vulns": []},
        ]
    }
    assert cv.parse_pip_audit(report) == {FOUND}


def test_pip_audit_skipped_package_is_not_treated_as_safe():
    with pytest.raises(cv.CheckFailed):
        cv.parse_pip_audit({"dependencies": [{"name": "x", "skip_reason": "not on PyPI"}]})


def test_npm_audit_lists_the_cause_once():
    advisory = {"url": "https://github.com/advisories/GHSA-aaaa-bbbb-cccc"}
    report = {
        "vulnerabilities": {
            "minimist": {"via": [advisory], "nodes": ["node_modules/minimist"], "fixAvailable": True},
            "mkdirp": {"via": ["minimist"], "nodes": ["node_modules/mkdirp"], "fixAvailable": True},
        }
    }
    lock = {"packages": {"node_modules/minimist": {"version": "0.0.8"}}}
    assert cv.parse_npm_audit(report, lock) == {
        cv.Finding("minimist", "0.0.8", "GHSA-aaaa-bbbb-cccc", "npm audit fix")
    }


def test_npm_audit_error_is_not_treated_as_safe():
    with pytest.raises(cv.CheckFailed):
        cv.parse_npm_audit({"message": "registry down"}, {"packages": {}})


@pytest.mark.parametrize(
    ("service", "dev", "code"),
    [(set(), set(), 0), (set(), {FOUND}, 0), ({FOUND}, set(), 1)],
)
def test_only_service_packages_fail_the_check(monkeypatch, tmp_path, service, dev, code):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setitem(cv.TARGETS, "server", ("서버", lambda: (service, dev)))
    assert cv.main(["server"]) == code
    assert ("CVE-2019-10906" in summary.read_text(encoding="utf-8")) == bool(service or dev)


def test_failed_lookup_fails_the_check(monkeypatch):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(cv, "RETRY_SECONDS", 0)
    command = [sys.executable, "-c", f"print({json.dumps(json.dumps({'error': 'down'}))})"]
    monkeypatch.setitem(cv.TARGETS, "web", ("웹", lambda: cv.run_json(command, SCRIPT.parent)))
    assert cv.main(["web"]) == 2
