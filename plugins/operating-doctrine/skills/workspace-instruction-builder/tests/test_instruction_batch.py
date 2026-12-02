import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import instruction_batch as ib  # noqa: E402
import render_instructions as ri  # noqa: E402

ORG = """[HQ][V1.0] Organization Digest
Layer: organization
Owner: Chief HR Officer
Version: V1.0
Source: [HQ][V1.0] Organization Digest

Read the full Decision Log before relying on a prior decision.
Report honestly what was done, with links.
"""

COMPANY = {
    "ep": """[EP][V1.0] Company Digest
Layer: company
Owner: Chief Executive Officer
Version: V1.0
Source: [EP][V1.0] Company Digest

Expert Partners speaks in one voice across every channel.
""",
    "hq": """[HQ][V1.0] Company Digest
Layer: company
Owner: Chief Executive Officer
Version: V1.0
Source: [HQ][V1.0] Company Digest

HQ keeps company rules in Company Core.
""",
}

EMPLOYEE = """Layer: {layer}
Owner: {owner}
Version: V1.0
Source: [{tag}][V1.0] {name} Instructions

## Role and owner
You are the {name} for {company}.

## Invariants
- Act by default and finish the whole job.

## Authority and precedence
The newest Decision Log entry wins over this document.

## Decision rights
Decide drafting choices yourself and bring business calls as one question.

## Knowledge routing
Start in the {name} home folder.

## Skill routing
- Writing work uses brand-voice.

## Working standards
Keep sentences short and plain.

## Recovery
Name any source that cannot be read and continue with what is verified.
"""

EMPLOYEES = [
    {
        "id": "ep-marketing",
        "name": "Marketing Workspace",
        "company": "ep",
        "department": "marketing",
        "layer": "workspace",
        "source": {"title": "x", "docId": "d1"},
        "destinations": [
            {"platform": "claude-project", "projectId": "p1"},
            {"platform": "chatgpt-project", "projectId": "g1"},
        ],
    },
    {
        "id": "ep-cgo",
        "name": "Chief Growth Officer",
        "company": "ep",
        "department": "growth",
        "layer": "department",
        "source": {"title": "y", "docId": "d2"},
        "destinations": [{"platform": "claude-project", "projectId": "p2"}],
    },
    {
        "id": "hq-ops",
        "name": "Operations Lead",
        "company": "hq",
        "department": "operations",
        "layer": "department",
        "source": {"title": "z", "docId": "d3"},
        "destinations": [{"platform": "factory"}],
    },
]
ALL = {
    "ep-marketing/claude-project",
    "ep-marketing/chatgpt-project",
    "ep-cgo/claude-project",
    "hq-ops/factory",
}


def cli(*args):
    return subprocess.run(
        [sys.executable, SCRIPTS / "instruction_batch.py", *map(str, args)],
        text=True,
        capture_output=True,
        check=False,
    )


class BatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.sources, self.out, self.live = root / "src", root / "out", root / "live"
        (self.sources / "digests").mkdir(parents=True)
        (self.sources / "employees").mkdir()
        (self.sources / "digests" / "organization.md").write_text(ORG, encoding="utf-8")
        for company, text in COMPANY.items():
            (self.sources / "digests" / f"company-{company}.md").write_text(text, encoding="utf-8")
        for emp in EMPLOYEES:
            self.source(emp["id"]).write_text(
                EMPLOYEE.format(
                    layer=emp["layer"],
                    owner="Owner",
                    tag=emp["company"].upper(),
                    name=emp["name"],
                    company=emp["company"],
                ),
                encoding="utf-8",
            )
        self.manifest = root / "map.txt"
        self.manifest.write_text(
            "Department map export\nEMPLOYEE_MANIFEST_V1_BEGIN "
            + json.dumps({"employees": EMPLOYEES})
            + " EMPLOYEE_MANIFEST_V1_END\nmore map text\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def source(self, eid):
        return self.sources / "employees" / f"{eid}.md"

    def run_batch(self, scope=None, live=None):
        return ib.run(self.manifest, self.sources, self.out, scope, live)

    def render(self, key):
        return (self.out / "renders" / f"{key}.md").read_text(encoding="utf-8")

    def save_all(self, keys):
        """Simulate saving each rendering, reading it back, and recording it."""
        for key in keys:
            eid, platform = key.split("/")
            text = self.render(key)
            path = self.live / eid / f"{platform}.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text.replace("\n", "\r\n"), encoding="utf-8")
            self.assertTrue(
                ib.record(self.out, eid, platform, path.read_text(encoding="utf-8"))["match"]
            )

    def test_first_run_renders_every_target_with_digests(self):
        plan = self.run_batch()
        self.assertEqual(set(plan["ready"]), ALL)
        text = self.render("ep-marketing/claude-project")
        self.assertIn("## Organization digest", text)
        self.assertIn("one voice across every channel", text)
        self.assertNotIn("HQ keeps company rules", text)
        self.assertNotIn("[HQ][V1.0] Organization Digest\n", text.split("\n", 1)[1])
        self.assertIn("Includes [HQ][V1.0] Organization Digest version V1.0.", text)
        self.assertLess(text.index("## Company digest"), text.index("## Role and owner"))
        self.assertIn("HQ keeps company rules", self.render("hq-ops/factory"))
        state = json.loads((self.out / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(
            state["targets"]["ep-marketing/chatgpt-project"]["destination"], {"projectId": "g1"}
        )

    def test_resume_skips_saved_targets_and_retries_failed(self):
        self.run_batch()
        self.save_all(ALL - {"hq-ops/factory"})
        self.assertFalse(
            ib.record(self.out, "hq-ops", "factory", "a different saved text\n")["match"]
        )
        plan = self.run_batch()
        self.assertEqual(set(plan["unchanged"]), ALL - {"hq-ops/factory"})
        self.assertEqual(plan["ready"], ["hq-ops/factory"])

    def test_missing_source_fails_only_that_target(self):
        self.source("ep-cgo").unlink()
        plan = self.run_batch()
        self.assertEqual(plan["failed"], ["ep-cgo/claude-project"])
        self.assertEqual(set(plan["ready"]), ALL - {"ep-cgo/claude-project"})
        self.assertEqual(
            cli("run", self.manifest, "--sources", self.sources, "--out", self.out).returncode, 1
        )

    def test_shared_change_reaches_only_copies_that_include_it(self):
        self.run_batch()
        self.save_all(ALL)
        path = self.sources / "digests" / "company-ep.md"
        path.write_text(
            path.read_text(encoding="utf-8") + "Momentum Creator stays internal.\n",
            encoding="utf-8",
        )
        plan = self.run_batch()
        ep = {
            "ep-marketing/claude-project",
            "ep-marketing/chatgpt-project",
            "ep-cgo/claude-project",
        }
        self.assertEqual(set(plan["ready"]), ep)
        self.assertEqual(plan["unchanged"], ["hq-ops/factory"])
        scoped = self.run_batch("shared:company:ep")
        self.assertEqual(set(scoped["ready"]), ep)
        self.assertEqual(scoped["out_of_scope"], ["hq-ops/factory"])
        org = self.run_batch("shared:organization")
        self.assertEqual(org["out_of_scope"], [])

    def test_department_and_employee_scopes(self):
        plan = self.run_batch("department:marketing")
        self.assertEqual(
            set(plan["ready"]), {"ep-marketing/claude-project", "ep-marketing/chatgpt-project"}
        )
        self.assertFalse((self.out / "renders" / "ep-cgo").exists())
        plan = self.run_batch("employee:hq-ops")
        self.assertEqual(plan["ready"], ["hq-ops/factory"])
        self.assertEqual(len(plan["out_of_scope"]), 3)
        with self.assertRaises(SystemExit):
            self.run_batch("team:x")

    def test_live_edit_elsewhere_stops_instead_of_replacing(self):
        self.run_batch()
        self.save_all(ALL)
        live = self.live / "ep-cgo" / "claude-project.md"
        live.write_text(live.read_text(encoding="utf-8") + "Edited in the app.\n", encoding="utf-8")
        src = self.source("ep-cgo")
        src.write_text(
            src.read_text(encoding="utf-8").replace("short and plain", "short, warm and plain"),
            encoding="utf-8",
        )
        before = self.render("ep-cgo/claude-project")
        plan = self.run_batch(live=self.live)
        self.assertEqual(plan["changed_unexpectedly"], ["ep-cgo/claude-project"])
        self.assertEqual(self.render("ep-cgo/claude-project"), before)
        self.assertEqual(set(plan["unchanged"]), ALL - {"ep-cgo/claude-project"})
        result = cli(
            "guard",
            "--out",
            self.out,
            "--id",
            "ep-cgo",
            "--platform",
            "claude-project",
            "--live",
            live,
        )
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        other = self.live / "hq-ops" / "factory.md"
        result = cli(
            "guard", "--out", self.out, "--id", "hq-ops", "--platform", "factory", "--live", other
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_drift_report(self):
        self.run_batch()
        self.save_all(ALL - {"hq-ops/factory"})
        live = self.live / "ep-marketing" / "chatgpt-project.md"
        live.write_text(
            live.read_text(encoding="utf-8").replace("Act by default", "Wait for approval"),
            encoding="utf-8",
        )
        report = ib.drift(self.manifest, self.sources, self.live)
        status = {f"{r['id']}/{r['platform']}": r["status"] for r in report["rows"]}
        self.assertEqual(
            status,
            {
                "ep-marketing/claude-project": "match",
                "ep-marketing/chatgpt-project": "drift",
                "ep-cgo/claude-project": "match",
                "hq-ops/factory": "missing",
            },
        )
        row = next(r for r in report["rows"] if r["status"] == "drift")
        self.assertIn("Act by default", row["first_difference"]["expected"])
        self.assertFalse(report["clean"])
        self.assertEqual(
            cli("drift", self.manifest, "--sources", self.sources, "--live", self.live).returncode,
            1,
        )

    def test_unidentified_source_waits_without_failing(self):
        employees = [
            *EMPLOYEES,
            {
                "id": "hq-ai-experience",
                "name": "AI Experience Director",
                "company": "hq",
                "department": None,
                "layer": "workspace",
                "source": None,
                "destinations": [{"platform": "claude-project", "projectId": "p9"}],
            },
        ]
        self.manifest.write_text(json.dumps({"employees": employees}), encoding="utf-8")
        plan = self.run_batch()
        self.assertEqual(plan["no_source"], ["hq-ai-experience/claude-project"])
        self.assertEqual(set(plan["ready"]), ALL)
        self.assertEqual(plan["failed"], [])
        self.assertEqual(
            self.run_batch("department:marketing")["out_of_scope"][-1],
            "hq-ai-experience/claude-project",
        )
        rows = ib.drift(self.manifest, self.sources, self.live)["rows"]
        self.assertEqual(rows[-1]["status"], "no_source")

    def test_manifest_errors(self):
        bad = [
            dict(EMPLOYEES[0]),
            dict(EMPLOYEES[0], destinations=[{"platform": "gemini"}]),
            dict(EMPLOYEES[1], id="Bad Id"),
        ]
        self.manifest.write_text(json.dumps({"employees": bad}), encoding="utf-8")
        with self.assertRaises(SystemExit) as caught:
            ib.load_manifest(self.manifest)
        message = str(caught.exception)
        for part in ("appears twice", "unknown platform 'gemini'", "'Bad Id'"):
            self.assertIn(part, message)

    def test_long_digest_fails(self):
        path = self.sources / "digests" / "organization.md"
        path.write_text(ORG + " ".join(["word"] * 150) + "\n", encoding="utf-8")
        plan = self.run_batch()
        self.assertEqual(set(plan["failed"]), ALL)
        state = json.loads((self.out / "state.json").read_text(encoding="utf-8"))
        self.assertTrue(any("150" in e for e in state["targets"]["hq-ops/factory"]["errors"]))

    def test_retrieval_fits_chatgpt_counterpart_cap(self):
        src = self.source("ep-marketing")
        long = "\n".join(
            f"- Folder {i} holds campaign records for quarter {i}." for i in range(160)
        )
        text = src.read_text(encoding="utf-8").replace(
            "Start in the Marketing Workspace home folder.", long
        )
        src.write_text(text, encoding="utf-8")
        plan = self.run_batch("employee:ep-marketing")
        self.assertEqual(plan["failed"], ["ep-marketing/chatgpt-project"])
        src.write_text(
            text.replace(
                "Version: V1.0\n", "Version: V1.0\nRetrieve chatgpt-project: Knowledge routing\n", 1
            ),
            encoding="utf-8",
        )
        plan = self.run_batch("employee:ep-marketing")
        self.assertEqual(
            set(plan["ready"]), {"ep-marketing/claude-project", "ep-marketing/chatgpt-project"}
        )
        chatgpt = self.render("ep-marketing/chatgpt-project")
        self.assertLessEqual(len(chatgpt), 7000)
        self.assertIn(
            "Read the full Knowledge routing section in [EP][V1.0] Marketing Workspace Instructions",
            chatgpt,
        )
        self.assertIn("Folder 159", self.render("ep-marketing/claude-project"))
        always = text.replace(
            "Version: V1.0\n", "Version: V1.0\nRetrieve chatgpt-project: Invariants\n", 1
        )
        self.assertTrue(any("always loaded" in e for e in ri.check(always)[3]))


if __name__ == "__main__":
    unittest.main()
