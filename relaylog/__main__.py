"""RelayLog command-line interface."""

import argparse
import json
import sqlite3
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from . import store
from .workspace import Workspace, discover


def _workspace_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--workspace", type=Path, default=argparse.SUPPRESS, help="directory to inspect (default: current directory)")
    parser.add_argument("--project", default=argparse.SUPPRESS, help="stable custom project ID shared by your checkouts")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="relaylog", description="Save and resume local project handoffs.")
    _workspace_options(parser)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="initialize storage and install assistant instructions")
    inspect = commands.add_parser("inspect", help="inspect local assistant workflow files")
    save = commands.add_parser("save", help="append a task checkpoint")
    resume = commands.add_parser("resume", help="show the latest checkpoint for a project task")
    setup = commands.add_parser("setup", help="save or list durable project setup notes")
    recover = commands.add_parser("recover", help="find relevant local assistant context")
    for command in (init, inspect, save, resume, setup, recover):
        _workspace_options(command)
    save.add_argument("--task", required=True, help="task to update or create")
    save.add_argument("--done", required=True, help="verified progress or current status")
    save.add_argument("--next", required=True, help="next action or completion state")
    save.add_argument("--source", help="optional author or originating assistant")
    setup_action = setup.add_mutually_exclusive_group(required=True)
    setup_action.add_argument("--note", help="project setup detail that will remain useful")
    setup_action.add_argument("--list", dest="list_notes", action="store_true", help="show up to three setup notes")
    setup.add_argument("--before", type=int, help="show earlier setup notes using the last displayed setup note ID")
    for command in (save, setup):
        command.add_argument("--ref", action="append", default=[], help="evidence pointer (repeat up to three times)")
    resume.add_argument("query", nargs="?", help="task name, partial name, or evidence keywords")
    resume.add_argument("--history", action="store_true", help="show the three most recent checkpoints for the selected task")
    resume.add_argument("--before", type=int, help="show an earlier history page using the last displayed checkpoint ID")
    resume.add_argument("--saved-only", action="store_true", help="skip searching local assistant logs")
    recover.add_argument("query", nargs="?", help="keyword to match against local assistant context")
    return parser


def _validate(value: str, label: str, limit: int, *, single_line: bool = False) -> str:
    value = " ".join(value.split()) if single_line else value.strip()
    if not value or len(value) > limit:
        raise ValueError(f"{label} must contain between 1 and {limit} characters.")
    if any(unicodedata.category(char) in {"Cc", "Cf", "Cs"} and char not in "\t\n\r" for char in value):
        raise ValueError(f"{label} contains an unsupported control character.")
    return value


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _save(args: argparse.Namespace, workspace: Workspace, path: Path) -> None:
    if len(args.ref) > 3:
        raise ValueError("Use at most three --ref arguments per entry.")
    refs = json.dumps([_validate(ref, "Reference", 240, single_line=True) for ref in args.ref], ensure_ascii=False)
    saved_at = _timestamp()
    if args.command == "setup":
        note = _validate(args.note, "Setup note", 600)
        with store.database(path, write=True) as connection:
            connection.execute(
                "INSERT INTO setup_notes (project, note, refs, saved_at) VALUES (?, ?, ?, ?)",
                (workspace.key, note, refs, saved_at),
            )
        print("Saved project setup note.")
        return

    task = _validate(args.task, "Task name", 100, single_line=True)
    done = _validate(args.done, "Done", 750)
    next_step = _validate(args.next, "Next", 500)
    source = _validate(args.source, "Source", 80, single_line=True) if args.source is not None else None
    with store.database(path, write=True) as connection:
        store.remember_checkout(connection, workspace.key, workspace.root, saved_at)
        connection.execute(
            """INSERT INTO checkpoints
            (project, task_key, task, done, next_step, source, refs, checkout, branch, head, dirty, saved_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (workspace.key, task.casefold(), task, done, next_step, source, refs, str(workspace.root),
             workspace.branch, workspace.head, workspace.dirty, saved_at),
        )
    print(f"Saved checkpoint for {task}.")


def _field(label: str, value: str) -> None:
    lines = value.splitlines()
    if lines:
        print(f"  {label}: {lines[0]}")
        for line in lines[1:]:
            print(f"    {line}")


def _refs(values: str) -> None:
    for ref in json.loads(values):
        _field("Ref", ref)


def _show_setup(notes: list[sqlite3.Row], *, show_id: bool = False) -> None:
    print("\nProject setup:")
    for note in notes[:3]:
        _field(note["saved_at"], note["note"])
        _refs(note["refs"])
        if show_id:
            _field("Setup note ID", str(note["id"]))
    if len(notes) > 3:
        command = f"setup --list --before {notes[2]['id']}" if show_id else "setup --list"
        print(f"  Use {command} to review earlier setup notes.")


def _list_setup(workspace: Workspace, path: Path, before: int | None) -> None:
    if not path.is_file():
        print("No project setup notes saved.")
        return
    with store.database(path, write=False) as connection:
        notes = store.recent_setup(connection, workspace.key, 4, before)
    if notes:
        _show_setup(notes, show_id=True)
    else:
        print("No earlier setup notes." if before is not None else "No project setup notes saved.")


def _git_summary(branch: str | None, head: str | None, dirty: int | None) -> str:
    changes = {0: "clean", 1: "dirty", None: "status unavailable"}[dirty]
    revision = head[:12] if head else "no commit detected"
    return f"{branch or 'detached or unavailable'} · {revision} · {changes}"


def _show_checkpoint(checkpoint: sqlite3.Row, workspace: Workspace, *, compare: bool) -> None:
    print(f"\nTask: {checkpoint['task']}")
    _field("Saved", checkpoint["saved_at"])
    if checkpoint["source"]:
        _field("Source", checkpoint["source"])
    _field("Done", checkpoint["done"])
    _field("Next", checkpoint["next_step"])
    _refs(checkpoint["refs"])
    _field("Saved checkout", checkpoint["checkout"])
    if any(checkpoint[field] is not None for field in ("branch", "head", "dirty")):
        _field("Saved Git", _git_summary(checkpoint["branch"], checkpoint["head"], checkpoint["dirty"]))
    if not compare:
        return
    if Path(checkpoint["checkout"]) != workspace.root:
        print("  Check: This checkpoint was saved in a different checkout or worktree.")
    if checkpoint["branch"] != workspace.branch:
        print("  Check: The branch differs from the saved branch.")
    if checkpoint["head"] != workspace.head:
        print("  Check: HEAD differs from the saved commit.")
    if checkpoint["dirty"]:
        print("  Check: The saved checkout had local changes. The checkpoint contains text and pointers only.")
    if checkpoint["branch"] != workspace.branch or checkpoint["head"] != workspace.head or checkpoint["dirty"]:
        print("  Verify the target checkout and current release evidence before deployment.")


def _resume(args: argparse.Namespace, workspace: Workspace, path: Path) -> int:
    from .integration import workflow_inventory

    query = _validate(args.query, "Task query", 100, single_line=True).casefold() if args.query is not None else ""
    if args.before is not None and (not query or not 1 <= args.before <= 2**63 - 1):
        raise ValueError("Use --before with a task query and a positive checkpoint ID.")
    print(f"Workspace: {workspace.root}")
    print(f"Project identity: {workspace.identity_kind}")
    if workspace.git:
        _field("Current Git", _git_summary(workspace.branch, workspace.head, workspace.dirty))
    else:
        _field("Current Git", "no Git checkout detected")
    print(workflow_inventory(workspace.root))
    if not path.is_file():
        print("\nNo checkpoints or setup notes saved for this project.")
        return _resume_from_history(args, workspace, path, query)

    selected = None
    with store.database(path, write=False) as connection:
        if query:
            exact = store.task_history(connection, workspace.key, query, 1)
            matches = store.latest_tasks(connection, workspace.key, query) if not exact else []
            if not exact and not matches:
                matches = store.tasks_matching_evidence(connection, workspace.key, query)
            if len(matches) > 1:
                print("\nSeveral tasks match. Supply one of these task names:")
                for task in matches[:5]:
                    print(f"  {task['task']}")
                if len(matches) > 5:
                    print("  More matches exist. Use a more specific query.")
                return 2
            if exact:
                selected = query
            elif matches:
                selected = matches[0]["task_key"]
        else:
            matches = store.latest_tasks(connection, workspace.key)
            if matches:
                selected = matches[0]["task_key"]

        notes = store.recent_setup(connection, workspace.key, 4)
        if selected is not None:
            history = args.history or args.before is not None
            checkpoints = store.task_history(connection, workspace.key, selected, 4 if history else 2, args.before)
            for index, checkpoint in enumerate(checkpoints[:3 if history else 1]):
                _show_checkpoint(checkpoint, workspace, compare=index == 0)
                if history:
                    _field("Checkpoint ID", str(checkpoint["id"]))
            if not checkpoints:
                print("\nNo earlier checkpoints for this task.")
            elif history and len(checkpoints) > 3:
                print(f"\nMore checkpoints are available with --before {checkpoints[2]['id']}.")
            elif not history and len(checkpoints) > 1:
                if checkpoints[0]["checkout"] != checkpoints[1]["checkout"]:
                    print("\nThe previous checkpoint used a different checkout or worktree.")
                print("\nUse --history to review earlier checkpoints for this task.")
        else:
            print("\nNo matching task." if query else "\nNo checkpoints saved for this project.")
        if not query and len(matches) > 1:
            print("\nOther recent tasks:")
            for task in matches[1:5]:
                print(f"  {task['task']}")
            if len(matches) > 5:
                print("  More tasks exist. Supply a task query.")
        if notes:
            _show_setup(notes)
    return _resume_from_history(args, workspace, path, query) if selected is None else 0


def _related_checkouts(workspace: Workspace, path: Path) -> list[Path]:
    if workspace.identity_kind != "Git origin" or not path.is_file():
        return []
    with store.database(path, write=False) as connection:
        candidates = store.known_checkouts(connection, workspace.key)
    matches = []
    for candidate in candidates:
        if candidate == workspace.root or not candidate.is_dir():
            continue
        try:
            checked = discover(candidate, read_status=False)
        except (OSError, ValueError, RuntimeError):
            continue
        if checked.key == workspace.key and checked.root == candidate:
            matches.append(candidate)
    return matches


def _resume_from_history(args: argparse.Namespace, workspace: Workspace, path: Path, query: str) -> int:
    if not args.saved_only and not args.history and args.before is None:
        from .recovery import find_history

        related = _related_checkouts(workspace, path)
        leads = find_history(workspace.root, query, related=related, require_answer=True)
        print(f"\n{leads.text}")
        if leads.count:
            return 0
    return 1 if query else 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        project = getattr(args, "project", None)
        if project is not None:
            project = _validate(project, "Project ID", 100, single_line=True)
        workspace = discover(getattr(args, "workspace", Path.cwd()), project)
        path = store.database_path()
        if args.command == "recover":
            from .recovery import recover

            query = _validate(args.query, "Recovery query", 100, single_line=True) if args.query is not None else ""
            print(recover(workspace.root, query, related=_related_checkouts(workspace, path)))
            return 0
        if args.command == "resume":
            return _resume(args, workspace, path)
        if args.command == "init":
            from .integration import install_instructions

            instructions = install_instructions(workspace.root)
            with store.database(path, write=True) as connection:
                store.remember_checkout(connection, workspace.key, workspace.root, _timestamp())
            print(f"RelayLog storage: {path}")
            print(instructions)
            print('In a fresh project chat, ask: "Continue the task about <topic>."')
        elif args.command == "inspect":
            from .integration import workflow_inventory

            print(workflow_inventory(workspace.root))
        elif args.command == "setup" and args.list_notes:
            if args.ref:
                raise ValueError("Use --ref with setup --note.")
            if args.before is not None and not 1 <= args.before <= 2**63 - 1:
                raise ValueError("Use a positive setup note ID with --before.")
            _list_setup(workspace, path, args.before)
        else:
            if args.command == "setup" and args.before is not None:
                raise ValueError("Use --before with setup --list.")
            _save(args, workspace, path)
        return 0
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"RelayLog: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
