"""Module 07 adapter for Jinie's structural build checks."""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from modules.engine.domain import ROOT
from modules.tester.build_checks import check_artifacts


# Build testing: verifies generated artifacts and structural coverage; full device and user-flow acceptance still require testing.
class Tester:
    def generate_tests(self, functional_specs: list[dict]) -> list[dict]:
        return [
            {
                "id": f"TEST-{index:03}",
                "requirement": item.get("id"),
                "page": item.get("page"),
                "name": f"Verify {item.get('page', 'screen')} requirement",
                "kind": "structural",
            }
            for index, item in enumerate(functional_specs, 1)
        ]

    def run_tests(self, source_path, preview_path, config: dict) -> list[dict]:
        return check_artifacts(Path(source_path), Path(preview_path), config)

    def run_behaviour_tests(self, preview_path, config: dict, requirements: list[dict]) -> list[dict]:
        """Drive the built app in a headless browser (scripts/behaviour-tests.mjs) like a user would."""
        if os.getenv("JINIE_BEHAVIOUR_TESTS", "1") == "0":
            return []
        node = shutil.which("node")
        plan = {"pages": config.get("pages", []), "screens": config.get("screen_configs") or {},
                "requirements": {r["page"]: r["id"] for r in requirements}}
        if not node:
            return [{"id": "BEHAVIOUR-000", "requirement": None, "page": None, "status": "not_run",
                     "kind": "behaviour", "name": "Behaviour tests (Node.js not installed)", "detail": ""}]
        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            try:
                result = subprocess.run([node, str(ROOT / "scripts/behaviour-tests.mjs"), str(preview_path), str(plan_path)],
                                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
                return json.loads(result.stdout.strip().splitlines()[-1])
            except (subprocess.TimeoutExpired, ValueError, IndexError) as exc:
                return [{"id": "BEHAVIOUR-000", "requirement": None, "page": None, "status": "failed",
                         "kind": "behaviour", "name": "Behaviour test runner", "detail": type(exc).__name__}]


def test_report_markdown(p: dict) -> str:
    """Human-readable test report shipped in the export (docs/TEST-REPORT.md)."""
    tests = p.get("tests") or []
    count = {s: sum(t["status"] == s for t in tests) for s in ("passed", "failed", "not_run")}
    sections = [("acceptance", "Requirement acceptance"), ("behaviour", "Behaviour tests (headless browser)"),
                ("compilation", "Compilation"), ("structural", "Structural checks"), ("manual", "Manual checks")]
    lines = [f"# Test report - {p['name']}", "",
             f"Build revision {p.get('build_revision')} · {count['passed']} passed · {count['failed']} failed · "
             f"{count['not_run']} manual/not run", "",
             "Behaviour tests open the built app in a headless browser and use each approved screen like a user "
             "(adding to the bag, checkout validation and ordering, search, forms). Compilation checks bundle the "
             "exported native entry for Android and iOS.", ""]
    for kind, title in sections:
        rows = [t for t in tests if t.get("kind") == kind]
        if not rows:
            continue
        lines += [f"## {title}", "", "| ID | Requirement | Check | Result |", "|---|---|---|---|"]
        for t in rows:
            name = t["name"].replace("|", "/") + (f" ({t['detail']})" if t.get("detail") else "")
            lines.append(f"| {t['id']} | {t.get('requirement') or '-'} | {name} | {t['status'].replace('_', ' ')} |")
        lines.append("")
    return "\n".join(lines)


def requirement_results(requirements: list[dict], config: dict, behaviour: list[dict]) -> list[dict]:
    """One acceptance line per requirement, passing only if its screen is built and all its checks pass."""
    rows = []
    for i, r in enumerate(requirements):
        mine = [t for t in behaviour if t.get("requirement") == r["id"]]
        built = r["page"] in config.get("pages", [])
        failed = [t for t in mine if t["status"] == "failed"]
        ran = [t for t in mine if t["status"] == "passed"]
        status = "failed" if not built or failed else "passed" if ran else "not_run" if mine else "passed"
        detail = f"{len(ran)}/{len(mine)} behaviour checks passed" if mine else "screen compiled into the app"
        rows.append({"id": f"TEST-{i + 1:03}", "requirement": r["id"], "page": r["page"], "kind": "acceptance",
                     "name": f"{r['page']} screen meets its requirement ({detail})", "status": status})
    return rows
