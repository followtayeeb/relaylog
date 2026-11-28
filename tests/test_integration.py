import json
import tempfile
import unittest
from pathlib import Path
from relaylog.integration import install_instructions, workflow_inventory


class EnrollmentTests(unittest.TestCase):
    def test_existing_rules_remain_and_second_init_is_idempotent(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            old = b"# Existing preferences\r\n"
            file = root / "AGENTS.md"
            file.write_bytes(old)
            install_instructions(root)
            first = file.read_bytes()
            self.assertTrue(first.startswith(old))
            install_instructions(root)
            self.assertEqual(first, file.read_bytes())
            self.assertIn("relaylog resume", (root / "CLAUDE.md").read_text())

    def test_environment_refs_and_absent_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            workflow = root / ".github/workflows/uat.yml"
            workflow.parent.mkdir(parents=True)
            workflow.touch()
            file = root / ".relaylog/environments.json"
            file.parent.mkdir()
            file.write_text(json.dumps({"UAT": {"workflow": ".github/workflows/uat.yml",
                "runbook": "docs/uat.md", "branch": "release-preview"}}))
            text = workflow_inventory(root)
            self.assertIn("release-preview", text)
            self.assertIn("uat.yml [present]", text)
            self.assertIn("uat.md [missing]", text)
            file.write_text('{"prod":{"branch":"main","workflow":"../offsite.yml"}}')
            self.assertIn("invalid repository-relative path", workflow_inventory(root))
