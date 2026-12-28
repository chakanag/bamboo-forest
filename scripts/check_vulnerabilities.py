"""서버·웹이 쓰는 패키지에 알려진 취약점이 있는지 확인합니다 (.github/workflows/security.yml이 실행).

    pip install pip-audit
    python scripts/check_vulnerabilities.py server   # requirements.txt, requirements-dev.txt
    python scripts/check_vulnerabilities.py web      # web/package-lock.json (npm 필요)

- 서비스가 실제로 쓰는 패키지에 취약점이 있으면 실패합니다 (종료 코드 1).
- 테스트·린트·빌드처럼 개발할 때만 쓰는 도구의 취약점은 표로 알리기만 합니다.
- 취약점 목록을 받지 못해 확인하지 못하면 "이상 없음"으로 넘기지 않고 실패합니다 (종료 코드 2).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ATTEMPTS = 3
RETRY_SECONDS = 20


class CheckFailed(Exception):
    """취약점이 있는지 없는지 확인하지 못했을 때."""


@dataclass(frozen=True, order=True)
class Finding:
    package: str
    version: str
    advisory: str
    fix: str


def parse_pip_audit(report: dict) -> set[Finding]:
    findings = set()
    for package in report["dependencies"]:
        if "skip_reason" in package:
            raise CheckFailed(f"{package['name']} 패키지를 확인하지 못했어요: {package['skip_reason']}")
        for vuln in package["vulns"]:
            ids = [vuln["id"], *vuln.get("aliases", [])]
            advisory = next((i for i in ids if i.startswith("CVE-")), vuln["id"])
            fix = ", ".join(vuln.get("fix_versions") or []) or "아직 없음"
            findings.add(Finding(package["name"], package["version"], advisory, fix))
    return findings


def parse_npm_audit(report: dict, lock: dict) -> set[Finding]:
    if "vulnerabilities" not in report:
        raise CheckFailed(f"npm audit 응답이 이상해요: {report.get('message') or report.get('error')}")
    findings = set()
    for name, vuln in report["vulnerabilities"].items():
        # via가 문자열이면 "그 패키지 때문에" 걸린 것이라, 원인 패키지 쪽에서 한 번만 적습니다.
        advisories = [v for v in vuln["via"] if isinstance(v, dict)]
        versions = {lock["packages"].get(node, {}).get("version", "?") for node in vuln["nodes"]}
        fix = vuln["fixAvailable"]
        if isinstance(fix, dict):
            fix_text = f"{fix['name']} {fix['version']}"
        else:
            fix_text = "npm audit fix" if fix else "아직 없음"
        for advisory in advisories:
            advisory_id = advisory["url"].rstrip("/").rsplit("/", 1)[-1]
            findings.add(Finding(name, ", ".join(sorted(versions)), advisory_id, fix_text))
    if report["vulnerabilities"] and not findings:
        raise CheckFailed("npm audit이 취약점을 알렸지만 내용을 읽지 못했어요")
    return findings


def run_json(command: list[str], cwd: Path) -> dict:
    """취약점이 있을 때도 두 도구는 1로 끝나므로, 종료 코드 대신 JSON이 나왔는지로 판단합니다."""
    detail = ""
    for attempt in range(1, ATTEMPTS + 1):
        done = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
        try:
            report = json.loads(done.stdout)
        except json.JSONDecodeError:
            detail = done.stderr.strip()[-2000:]
        else:
            if "error" not in report:
                return report
            detail = json.dumps(report["error"], ensure_ascii=False)
        print(f"시도 {attempt}: {' '.join(command)} 실패\n{detail}", file=sys.stderr)
        if attempt < ATTEMPTS:
            time.sleep(RETRY_SECONDS)
    raise CheckFailed(f"취약점 목록을 {ATTEMPTS}번 시도해도 받지 못했어요")


def check_server() -> tuple[set[Finding], set[Finding]]:
    def audit(requirements: str) -> set[Finding]:
        command = ["pip-audit", "-r", requirements, "-f", "json", "--progress-spinner", "off"]
        return parse_pip_audit(run_json(command, ROOT))

    service = audit("requirements.txt")
    return service, audit("requirements-dev.txt") - service


def check_web() -> tuple[set[Finding], set[Finding]]:
    web = ROOT / "web"
    lock = json.loads((web / "package-lock.json").read_text(encoding="utf-8"))

    def audit(*extra: str) -> set[Finding]:
        command = ["npm", "audit", "--package-lock-only", "--json", *extra]
        return parse_npm_audit(run_json(command, web), lock)

    service = audit("--omit=dev")
    return service, audit() - service


def table(findings: set[Finding]) -> str:
    rows = ["| 패키지 | 지금 버전 | 취약점 | 고쳐진 버전 |", "|---|---|---|---|"]
    for f in sorted(findings):
        link = f"[{f.advisory}](https://osv.dev/vulnerability/{f.advisory})"
        rows.append(f"| {f.package} | {f.version} | {link} | {f.fix} |")
    return "\n".join(rows)


def render(title: str, service: set[Finding], dev: set[Finding]) -> str:
    parts = [f"## {title} 패키지 취약점"]
    if service:
        parts += [f"❌ 서비스가 쓰는 패키지에서 {len(service)}건을 찾았어요.", table(service)]
    else:
        parts.append("✅ 서비스가 쓰는 패키지에 알려진 취약점이 없어요.")
    if dev:
        parts += [f"⚠️ 개발용 도구에서 {len(dev)}건을 찾았어요 (실패로 치지 않아요).", table(dev)]
    return "\n\n".join(parts) + "\n"


def publish(text: str) -> None:
    print(text)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as file:
            file.write(text + "\n")


TARGETS = {"server": ("서버", check_server), "web": ("웹", check_web)}


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] not in TARGETS:
        print(__doc__, file=sys.stderr)
        return 64
    title, check = TARGETS[argv[0]]
    try:
        service, dev = check()
    except CheckFailed as error:
        publish(f"## {title} 패키지 취약점\n\n❓ 확인하지 못했어요. {error}\n")
        print(f"::error::{title} 패키지의 취약점을 확인하지 못했어요. 잠시 뒤 다시 실행해 주세요.")
        return 2
    publish(render(title, service, dev))
    if service:
        names = ", ".join(sorted({f.package for f in service}))
        print(f"::error::{title} 패키지에 알려진 취약점이 {len(service)}건 있어요: {names}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
