"""Read-only discovery of existing sessions in the current checkout."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from dataclasses import dataclass
from contextlib import closing
from pathlib import Path
from urllib.parse import unquote, urlsplit

TAIL_BYTES = 512 * 1024
SESSION_LIMIT = 40


@dataclass(frozen=True)
class HistoryLeads:
    text: str
    count: int


def _db(path):
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
    connection.row_factory = sqlite3.Row
    return connection


def _scoped(cwd, root):
    if not cwd or not isinstance(cwd, str):
        return False
    folder = Path(cwd)
    if not folder.is_absolute():
        return False
    folder = folder.resolve()
    if not folder.is_relative_to(root):
        return False
    while folder != root:
        if (folder / ".git").exists():
            return False
        folder = folder.parent
    return True


def _tail(path):
    if not path or not path.is_file():
        return []
    try:
        with path.open("rb") as stream:
            offset = max(0, stream.seek(0, 2) - TAIL_BYTES)
            stream.seek(offset)
            if offset:
                stream.readline(TAIL_BYTES)
            raw = stream.read(TAIL_BYTES)
    except OSError:
        return []
    rows = []
    for line in raw.splitlines():
        try:
            row = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _text(content):
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return " ".join(item["text"] for item in content
                    if isinstance(item, dict) and item.get("type") in {"text", "output_text", "input_text"}
                    and isinstance(item.get("text"), str))


def _visible_turns(provider, rows):
    question, answer = "", ""
    for row in rows:
        role, content = "", ""
        if provider == "Codex" and row.get("type") == "response_item":
            msg = row.get("payload") or {}
            if isinstance(msg, dict) and msg.get("type") == "message":
                role = msg.get("role")
                if role == "assistant" and msg.get("phase") not in (None, "final", "final_answer"):
                    continue
                content = _text(msg.get("content"))
        elif provider == "Claude Code" and not row.get("isSidechain"):
            role = row.get("type")
            msg = row.get("message") or {}
            if isinstance(msg, dict):
                content = _text(msg.get("content"))
        elif provider in {"Antigravity", "Antigravity CLI"} and row.get("status") == "DONE":
            if row.get("type") == "USER_INPUT" and row.get("source") == "USER_EXPLICIT":
                role = "user"
            elif row.get("type") == "PLANNER_RESPONSE" and row.get("source") == "MODEL" and not row.get("tool_calls"):
                role = "assistant"
            content = _text(row.get("content"))
        if not content.strip() or content.lstrip().startswith(("<", "# AGENTS.md instructions")):
            continue
        if role == "user":
            if question or answer:
                yield question, answer
            question, answer = content, ""
        elif role == "assistant":
            answer = content
    if question or answer:
        yield question, answer


def _codex(root, base):
    database = base / "state_5.sqlite"
    if not database.is_file():
        return
    with closing(_db(database)) as db:
        count = 0
        for row in db.execute("SELECT * FROM threads ORDER BY updated_at DESC"):
            keys = row.keys()
            if not _scoped(row["cwd"], root):
                continue
            if ("agent_path" in keys and row["agent_path"] not in (None, "/root")) or (
                "source" in keys and "subagent" in str(row["source"]).lower()
            ) or ("thread_source" in keys and row["thread_source"] == "subagent"):
                continue
            file = Path(row["rollout_path"] or "").resolve()
            title = row["name"] if "name" in keys and row["name"] else row["title"]
            yield title or "", row["id"], _tail(file) if file.is_relative_to(base.resolve()) else []
            count += 1
            if count >= SESSION_LIMIT:
                return


def _claude(root, base):
    # Claude's encoded directory name is a lookup hint. Verify cwd inside the session.
    slug = re.sub(r"[^a-zA-Z0-9-]", "-", str(root))
    directory = base / "projects" / slug
    files = sorted(directory.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in files[:SESSION_LIMIT]:
        if path.is_symlink() or not path.resolve().is_relative_to(base.resolve()):
            continue
        rows = _tail(path)
        checked = [r for r in rows if _scoped(r.get("cwd"), root) and not r.get("isSidechain")]
        if checked:
            yield "", path.stem, checked


def _file_uri_path(uri):
    parsed = urlsplit(uri)
    if parsed.scheme != "file" or parsed.netloc not in ("", "localhost"):
        return ""
    path = unquote(parsed.path)
    return re.sub(r"^/(?=[a-zA-Z]:/)", "", path) if os.name == "nt" else path


def _antigravity(root, base):
    database = base / "conversation_summaries.db"
    if not database.is_file():
        return
    with closing(_db(database)) as db:
        rows = db.execute("""
            SELECT conversation_id, title, workspace_uris FROM conversation_summaries
            WHERE nesting_depth = 0 AND COALESCE(parent_conversation_id, '') = ''
            ORDER BY last_modified_time DESC
        """)
        count = 0
        for row in rows:
            uris = json.loads(row["workspace_uris"] or "[]")
            if not isinstance(uris, list) or not any(
                _scoped(_file_uri_path(uri), root) for uri in uris if isinstance(uri, str)
            ):
                continue
            sid = row["conversation_id"]
            if not re.fullmatch(r"[a-zA-Z0-9-]+", sid):
                continue
            path = base / "brain" / sid / ".system_generated" / "logs" / "transcript.jsonl"
            yield row["title"] or "", sid, _tail(path) if path.resolve().is_relative_to(base.resolve()) else []
            count += 1
            if count >= SESSION_LIMIT:
                return


def _excerpt(value, length):
    value = re.sub(r"(?i)(?:https?|ssh)://[^/\s@]+@", "[credential omitted]@", value)
    value = re.sub(r"(?i)(?:bearer\s+|ghp_|github_pat_|sk-ant-|sk-proj-)[A-Za-z0-9_.-]{12,}",
                   "[credential omitted]", value)
    value = re.sub(r"(?i)([?&](?:token|key|signature|secret|code)=)[^\s&#]+",
                   r"\1[credential omitted]", value)
    text = " ".join(value.split())
    return text[:length - 1] + "…" if len(text) > length else text


def find_history(workspace_path, query="", *, related=(), home=None, require_answer=False):
    """Return up to two recent matching leads per provider, without saving transcripts."""
    root = Path(workspace_path).resolve()
    checkouts = (root, *related)
    home = Path.home() if home is None else Path(home)
    words = (query or "").casefold().split()
    providers = [
        ("Codex", _codex, Path(os.getenv("CODEX_HOME", home / ".codex"))),
        ("Claude Code", _claude, Path(os.getenv("CLAUDE_CONFIG_DIR", home / ".claude"))),
        ("Antigravity", _antigravity, home / ".gemini" / "antigravity"),
        ("Antigravity CLI", _antigravity, home / ".gemini" / "antigravity-cli"),
    ]
    result = ["Local history leads. Verify recorded statements against the checkout."]
    hits = 0
    for name, reader, base in providers:
        seen = set()
        for checkout in checkouts:
            try:
                for title, sid, rows in reader(checkout, base):
                    if sid in seen:
                        continue
                    turns = reversed(list(_visible_turns(name, rows)) or [("", "")])
                    for question, answer in turns:
                        haystack = f"{title} {question} {answer}".casefold()
                        if require_answer and not answer:
                            continue
                        if not haystack.strip() or not all(word in haystack for word in words):
                            continue
                        result.append(f"{name} | {_excerpt(title or question or answer, 80)} | {_excerpt(sid, 100)}")
                        if checkout != root:
                            result.append(f"  Different checkout: {_excerpt(str(checkout), 200)}")
                        if question:
                            result.append(f"  Request: {_excerpt(question, 140)}")
                        if answer:
                            result.append(f"  Response: {_excerpt(answer, 280)}")
                        seen.add(sid)
                        hits += 1
                        break
                    if len(seen) == 2:
                        break
            except (sqlite3.Error, ValueError, KeyError, IndexError, OSError, RuntimeError):
                result.append(f"{name}: local history unavailable or unsupported.")
                break
            if len(seen) == 2:
                break
    if not hits:
        result.append("No match in the supported recent history for this checkout.")
    return HistoryLeads("\n".join(result), hits)


def recover(workspace_path, query="", *, related=(), home=None):
    return find_history(workspace_path, query, related=related, home=home).text
