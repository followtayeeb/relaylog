import json
import os
import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from relaylog.recovery import recover


class LocalHistoryTests(unittest.TestCase):
    def test_three_sources_and_project_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            root = home / "checkout"
            root.mkdir()
            ag = home / ".gemini/antigravity"
            path = ag / "brain/abc-123/.system_generated/logs/transcript.jsonl"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(dict(type="PLANNER_RESPONSE", status="DONE", source="MODEL",
                                            content="release verified on staging", thinking="private reasoning")))
            with closing(sqlite3.connect(ag / "conversation_summaries.db")) as db, db:
                db.execute("CREATE TABLE conversation_summaries(conversation_id,title,workspace_uris,nesting_depth,parent_conversation_id,last_modified_time)")
                db.execute("INSERT INTO conversation_summaries VALUES(?,?,?,0,'',1)",
                           ("abc-123", "release", json.dumps([root.as_uri()])))
            codex = home / ".codex"
            codex.mkdir()
            rollout = codex / "session.jsonl"
            rollout.write_text(json.dumps(dict(type="response_item", payload=dict(type="message",
                role="assistant", phase="final_answer", content="release checked by codex"))))
            with closing(sqlite3.connect(codex / "state_5.sqlite")) as db, db:
                db.execute("CREATE TABLE threads(id,cwd,rollout_path,title,updated_at,source)")
                for sid, directory, title, source in [
                    ("good", root, "release deploy", "cli"), ("wrong", home, "release unrelated", "cli"),
                    ("child", root, "release agent-only", "subagent")]:
                    db.execute("INSERT INTO threads VALUES(?,?,?,?,0,?)",
                               (sid, str(directory), str(rollout), title, source))
            claude = home / ".claude"
            folder = claude / "projects" / re.sub("[^A-Za-z0-9-]", "-", str(root))
            folder.mkdir(parents=True)
            rows = [
                dict(type="assistant", cwd=str(root), message=dict(content=[
                    dict(type="thinking", text="private reasoning"),
                    dict(type="text", text="release documented by claude")])),
                dict(type="user", cwd=str(home), message=dict(content="release unrelated")),
                dict(type="assistant", cwd=str(root), isSidechain=True, message=dict(content="release agent-only")),
            ]
            (folder / "history.jsonl").write_text("\n".join(map(json.dumps,rows)))
            with patch.dict(os.environ, {"CODEX_HOME": str(codex), "CLAUDE_CONFIG_DIR": str(claude)}):
                result = recover(root, "release", home=home)
                other = recover(root / "another", "release", home=home)
            for expected in ("release verified", "checked by codex", "documented by claude"):
                self.assertIn(expected, result)
                self.assertNotIn(expected, other)
            for excluded in ("private reasoning", "release unrelated", "release agent-only"):
                self.assertNotIn(excluded, result)
