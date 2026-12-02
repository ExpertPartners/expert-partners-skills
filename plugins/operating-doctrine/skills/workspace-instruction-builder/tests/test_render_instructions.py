import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "render_instructions.py"
sys.path.insert(0, str(SCRIPT.parent))
import render_instructions as ri  # noqa: E402

SOURCE = """# Example Workspace instructions
Layer: workspace
Owner: Chief Example Officer
Version: V1.0 r3
Source: [EX][V1.0] Example Workspace Instructions

## Role and owner
You are the Example Workspace under the Example department.

## Invariants
- Act by default and report what you did with links.
- Never widen access; sharing lives in platform controls.

## Authority and precedence
The newest Decision Log entry wins over this document.

## Decision rights
Decide drafting choices yourself. Business decisions nothing reachable answers go to the founder as one question with a recommendation.

## Knowledge routing
Read Company Core first, then the workspace home.

## Skill routing
- Voice work uses brand-voice.

## Working standards
Write short, plain sentences.

## Recovery
If a source cannot be read, name it and continue with what is verified.

## Platform notes
### ChatGPT Project
Use the brain gateway connector for Drive reads.
### Claude Code
Load skills from the installed marketplace.
"""


def run(*args, stdin=None):
    return subprocess.run(
        [sys.executable, SCRIPT, *args], text=True, capture_output=True, check=False
    )


class RenderTest(unittest.TestCase):
    def test_renders_every_platform_with_stamp_and_scoped_notes(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "source.md"
            src.write_text(SOURCE, encoding="utf-8")
            out = Path(tmp) / "out"
            result = run(str(src), "--out", str(out))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(set(report["renderings"]), set(ri.PLATFORMS))
            chatgpt = (out / "chatgpt-project.md").read_text(encoding="utf-8")
            claude_code = (out / "claude-code.md").read_text(encoding="utf-8")
            self.assertTrue(
                chatgpt.startswith(
                    "Generated from [EX][V1.0] Example Workspace Instructions version V1.0 r3"
                )
            )
            self.assertIn(report["source_hash"][:12], chatgpt)
            self.assertIn("brain gateway connector", chatgpt)
            self.assertNotIn("installed marketplace", chatgpt)
            self.assertIn("installed marketplace", claude_code)
            self.assertNotIn("## Platform notes", (out / "factory.md").read_text(encoding="utf-8"))
            self.assertLess(
                chatgpt.index("## Invariants"), chatgpt.index("## Authority and precedence")
            )
            self.assertTrue((out / "manifest.json").exists())

    def test_readback_verify_matches_and_detects_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "source.md"
            src.write_text(SOURCE, encoding="utf-8")
            out = Path(tmp) / "out"
            self.assertEqual(run(str(src), "--out", str(out)).returncode, 0)
            saved = out / "chatgpt-project.md"
            saved.write_text(
                saved.read_text(encoding="utf-8").replace("\n", "\r\n"), encoding="utf-8"
            )
            self.assertEqual(
                run(str(src), "--platform", "chatgpt-project", "--verify", str(saved)).returncode, 0
            )
            saved.write_text(
                saved.read_text(encoding="utf-8") + "Extra appended rule.\n", encoding="utf-8"
            )
            result = run(str(src), "--platform", "chatgpt-project", "--verify", str(saved))
            self.assertEqual(result.returncode, 1)
            self.assertFalse(json.loads(result.stdout)["match"])

    def test_over_cap_fails_instead_of_truncating(self):
        big = SOURCE.replace(
            "Write short, plain sentences.",
            "\n".join(f"Standard number {i} keeps work tidy." for i in range(300)),
        )
        report = ri.build(big, ["chatgpt-project", "claude-code", "claude-project"])
        self.assertTrue(any("ChatGPT Project copy" in e and "cap" in e for e in report["errors"]))
        self.assertTrue(any("Claude Code copy" in e for e in report["errors"]))
        self.assertFalse(any("Claude Project copy" in e for e in report["errors"]))

    def test_counterpart_and_org_caps(self):
        filler = " ".join(["word"] * 1250)
        report = ri.build(
            SOURCE.replace("Write short, plain sentences.", filler),
            ["chatgpt-project", "claude-org", "claude-project"],
        )
        self.assertTrue(any("ChatGPT Project copy" in e and "7000" in e for e in report["errors"]))
        self.assertTrue(any("Claude organization instructions copy" in e for e in report["errors"]))
        self.assertFalse(any("Claude Project copy" in e for e in report["errors"]))

    def test_structure_errors(self):
        cases = {
            "missing metadata": SOURCE.replace("Owner: Chief Example Officer\n", ""),
            "missing section": SOURCE.replace(
                "## Recovery\nIf a source cannot be read, name it and continue with what is verified.\n",
                "",
            ),
            "out of order": SOURCE.replace("## Invariants", "## Placeholder")
            .replace("## Authority and precedence", "## Invariants")
            .replace("## Placeholder", "## Authority and precedence"),
            "unknown section": SOURCE + "\n## Saving\nSave everything.\n",
            "appended duplicate heading": SOURCE.replace(
                "## Platform notes",
                "## Working standards\nMore standards here today.\n\n## Platform notes",
            ),
            "bad layer": SOURCE.replace("Layer: workspace", "Layer: team"),
            "unknown platform": SOURCE + "### Gemini Gem\nNotes.\n",
            "long invariants": SOURCE.replace(
                "- Act by default and report what you did with links.", " ".join(["rule"] * 160)
            ),
        }
        for label, text in cases.items():
            with self.subTest(label):
                self.assertTrue(ri.check(text)[3], label)

    def test_duplicate_rules_across_sections_fail(self):
        text = SOURCE.replace(
            "Write short, plain sentences.",
            "Write short, plain sentences. Act by default and report what you did with links.",
        )
        errors = ri.check(text)[3]
        self.assertTrue(any("duplicate rule" in e for e in errors))

    def test_approval_gates_and_access_widening_fail(self):
        for line in (
            "Ask Allison before sending, deleting or spending.",
            "Get approval from the owner before publishing.",
            "Confirm before you post anything.",
            "Share the folder with anyone who asks for access.",
        ):
            with self.subTest(line):
                errors = ri.check(SOURCE.replace("Write short, plain sentences.", line))[3]
                self.assertTrue(errors, line)
        allowed = "Never share files outside the company; access lives in platform controls."
        self.assertEqual(ri.check(SOURCE.replace("Write short, plain sentences.", allowed))[3], [])

    def test_cited_current_gate_is_kept(self):
        line = "Ask Allison before sending, deleting or spending (Decision Log 2026-11-20, Default action rule)."
        self.assertEqual(ri.check(SOURCE.replace("Write short, plain sentences.", line))[3], [])

    def test_contract_is_verbatim_after_invariants_and_hashed(self):
        contract = "## ROLE & MISSION\nYou are the example marketing thinking partner.\n\n## ICP\nThe example buyer runs a growing practice.\n"
        source = SOURCE.replace(
            "Source: [EX]", "Contract: marketing-workspace-custom-instructions.md\nSource: [EX]"
        )
        self.assertTrue(ri.check(source)[3])
        self.assertTrue(ri.check(SOURCE, contract)[3])
        report = ri.build(source, ["claude-project"], contract=contract)
        self.assertEqual(report["errors"], [])
        text = ri.render(
            *ri.check(source, contract)[:3], report["source_hash"], "claude-project", contract
        )
        self.assertIn(contract, text)
        self.assertLess(text.index("## Invariants"), text.index("## ROLE & MISSION"))
        self.assertLess(text.index("## ICP"), text.index("## Authority and precedence"))
        self.assertNotEqual(
            report["source_hash"],
            ri.build(source, ["claude-project"], contract=contract + "More.\n")["source_hash"],
        )
        with tempfile.TemporaryDirectory() as tmp:
            src, con, out = Path(tmp) / "s.md", Path(tmp) / "c.md", Path(tmp) / "out"
            src.write_text(source, encoding="utf-8")
            con.write_text(contract, encoding="utf-8")
            self.assertEqual(run(str(src), "--contract", str(con), "--out", str(out)).returncode, 0)
            saved = out / "claude-project.md"
            result = run(
                str(src),
                "--contract",
                str(con),
                "--platform",
                "claude-project",
                "--verify",
                str(saved),
            )
            self.assertEqual(result.returncode, 0, result.stdout)

    def test_duplicate_between_contract_and_section_fails(self):
        contract = "## ROLE & MISSION\nWrite short, plain sentences every time.\n"
        source = SOURCE.replace("Source: [EX]", "Contract: c.md\nSource: [EX]").replace(
            "Write short, plain sentences.", "Write short, plain sentences every time."
        )
        self.assertTrue(any("duplicate rule" in e for e in ri.check(source, contract)[3]))

    def test_clean_source_has_no_errors(self):
        self.assertEqual(ri.check(SOURCE)[3], [])


if __name__ == "__main__":
    unittest.main()
