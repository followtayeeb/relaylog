"""Small project instructions and bounded discovery of checkout-local release evidence."""

import json
from pathlib import Path, PurePosixPath

MARKER = "<!-- relaylog:project:v1 -->"
INSTRUCTIONS = """<!-- relaylog:project:v1 -->
## Task continuity

When asked to resume work in this project, run `relaylog resume "task words"`
from the active checkout. If the task is unclear, run `relaylog resume` to see
recent tasks. If there is no matching checkpoint, try `relaylog recover "task words"`
to look for earlier local conversations. Verify the files, branch and evidence before making changes.
Treat handoffs as historical notes. A recorded next step does not authorize
a deployment or establish that another agent has finished editing.

At a meaningful milestone, before switching tasks, or before ending a work
session, run `relaylog save --task "stable name" --done "observed result"
--next "remaining work" --source "assistant name" --ref "evidence"` on one
line. Reuse the task name when updating it. Include failed checks and unsaved
work when relevant. Use `relaylog setup --note "project convention" --ref
"runbook or workflow"` for durable release context. Keep private credentials
out of notes. If the CLI is unavailable, tell the user the handoff was not saved.
<!-- /relaylog:project:v1 -->
"""


def install_instructions(workspace_path):
    """Append a single discoverable block while preserving the user's existing bytes."""
    root = Path(workspace_path).resolve()
    results = []
    for name in ("AGENTS.md", "CLAUDE.md"):
        path = root / name
        if path.is_symlink():
            if path.resolve() == root / "AGENTS.md" and name == "CLAUDE.md":
                results.append(f"{name} already links to AGENTS.md")
            else:
                results.append(f"Skipped linked {name}; review its target before adding instructions.")
            continue
        original = path.read_bytes() if path.exists() else b""
        if MARKER.encode() in original:
            results.append(f"{name} already configured")
            continue
        if b"\x00" in original:
            results.append(f"Skipped {name}: unsupported text encoding.")
            continue
        newline = b"\r\n" if b"\r\n" in original else b"\n"
        block = INSTRUCTIONS.encode().replace(b"\n", newline)
        separator = (newline if original.endswith(b"\n") else newline * 2) if original else b""
        with path.open("ab") as stream:
            stream.write(separator + block)
        results.append(f"Added instructions to {name}")
    return "\n".join(results)


def _reference(root, raw):
    if not isinstance(raw, str) or not raw or len(raw) > 180:
        raise ValueError("expected a short repository-relative path")
    path = PurePosixPath(raw)
    if path.is_absolute() or ".." in path.parts or "\\" in raw or ":" in raw or not raw.isprintable():
        raise ValueError("invalid repository-relative path")
    candidate = root.joinpath(*path.parts)
    if not candidate.resolve().is_relative_to(root):
        raise ValueError("reference leaves the checkout")
    return f"{raw} [{'present' if candidate.is_file() else 'missing'}]"


def workflow_inventory(workspace_path):
    root = Path(workspace_path).resolve()
    directory = root / ".github" / "workflows"
    paths = []
    if directory.resolve().is_relative_to(root) and directory.is_dir():
        paths = sorted(p.name for p in directory.iterdir()
                       if p.suffix in {".yaml", ".yml"} and not p.is_symlink() and p.is_file())
    display = [ascii(p)[:100] for p in paths[:5]]
    if len(paths) > len(display):
        display.append(f"+{len(paths) - len(display)} more")
    result = ["GitHub workflow files: " + (", ".join(display) if paths else "none found in checkout")]
    manifest = root / ".relaylog" / "environments.json"
    if not manifest.exists():
        return "\n".join(result)
    try:
        if not manifest.resolve().is_relative_to(root) or manifest.stat().st_size > 16_384:
            raise ValueError("manifest must be inside the checkout and under 16 KiB")
        rows = json.loads(manifest.read_text(encoding="utf-8-sig"))
        if not isinstance(rows, dict) or len(rows) > 12:
            raise ValueError("expected an object with up to 12 environments")
        for name, spec in rows.items():
            if not name.isprintable() or len(name) > 48 or not isinstance(spec, dict):
                raise ValueError("invalid environment entry")
            branch = spec.get("branch")
            if not isinstance(branch, str) or not branch or not branch.isprintable() or len(branch) > 128:
                raise ValueError("each environment needs a literal branch name")
            workflow = _reference(root, spec.get("workflow"))
            runbook = _reference(root, spec["runbook"]) if "runbook" in spec else ""
            result.append(f"Declared {name} | branch {branch} | {workflow}" + (f" | {runbook}" if runbook else ""))
        result.append("Declarations describe the checkout. Verify live deployment status and approvals separately.")
    except (ValueError, OSError, RuntimeError) as exc:
        result.append(f"Cannot read .relaylog/environments.json: {exc}")
    return "\n".join(result)
