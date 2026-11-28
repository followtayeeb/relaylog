# RelayLog

Pick up a coding task in a different assistant, even when you forget which one worked on it. Ask “continue the checkout validation task” in a fresh project chat. RelayLog gives the assistant the saved result, next action, evidence, and Git state from the previous checkout.

RelayLog is a local Python CLI for Claude Code, Codex, and Antigravity sessions that can run shell commands. It has zero runtime dependencies, makes no model calls, and works offline. MIT licensed.

## Try it

Requires Python 3.10+ and Git for repository-aware handoffs. Install once on your machine:

```sh
uv tool install git+https://github.com/followtayeeb/relaylog.git@v0.2.0
```

If you use pipx, replace `uv tool install` with `pipx install`. From a local clone of RelayLog, either installer also accepts `.`. Open a project you work on, then run:

```sh
relaylog init
```

This enrolls the checkout and adds a short instruction block to `AGENTS.md` and `CLAUDE.md`. Commit the instruction files if other checkouts should inherit them. Enroll an older checkout once if you also want RelayLog to find local transcripts created there. Each contributor installs the CLI on their own computer.

In your usual assistant, work normally. At a milestone the instructions ask the assistant to save what it verified and what remains. In a fresh chat in the same project, ask **“Continue the checkout validation task. What still needs checking?”** The assistant can call RelayLog itself. It may need your approval to run the local command on its first use.

### What crosses the handoff

Suppose Codex tested a checkout fix in UAT, and you open Claude the following morning. These commands show the underlying exchange; the example uses fictional paths and run numbers.

```sh
relaylog setup --note "UAT deploys from staging. Production promotion needs release-owner approval." --ref docs/release.md
relaylog save --task "checkout validation" --done "UAT passed the guest checkout smoke test on build 118." --next "Repeat with a returning customer before requesting production approval." --source Codex --ref "UAT run 118"
relaylog resume "checkout validation"
```

The resume output includes the saved branch, commit, local changes, author and references alongside the current checkout. If you open a second clone at another commit, you can find the same task and see where the original changes actually live. A handoff carries observations and evidence pointers. Moving uncommitted edits requires Git or access to the original checkout.

## Recover an older task

`relaylog resume` automatically checks recent local conversations when it finds no saved checkpoint. It looks for a recorded assistant answer and ignores unanswered prompts such as the new chat's own request. It searches the active checkout and up to eight known checkouts whose Git origin identity still matches. `--saved-only` reads the checkpoint database alone.

Run `relaylog recover "guest checkout"` to search conversations directly. Recovery reads supported local **Codex**, **Claude Code**, and **Antigravity** history and labels results from different checkouts. It returns up to two leads per provider with short excerpts and session IDs. It checks up to 40 recent sessions per checkout and provider and the last 512 KiB per transcript. Earlier turns, unsupported storage formats, and cloud-only chats can be missing.

## Remember how a repository ships

`relaylog inspect` lists GitHub Actions workflow files in the current checkout. Add `.relaylog/environments.json` when your project has agreed mappings for UAT, staging or production. Start with the [example](examples/environments.json) and use the real branch, workflow and runbook paths. Check in the mapping to share it with collaborators. The CLI reports missing reference files and shows the mapping on resume. It reads declarations locally. Live deployments, environment protection rules, account permissions and secrets remain with the hosting service.

## Useful commands

| Command | Purpose |
| --- | --- |
| `relaylog resume` | Latest task and other recent tasks for the current project |
| `relaylog resume "checkout" --history` | Earlier checkpoints, including the originating assistant and checkout |
| `relaylog resume "returning customer"` | Find a task by words from its latest result, next step or evidence when the name is unclear |
| `relaylog recover "checkout"` | Look for pre-existing local conversation leads |
| `relaylog setup --note "..." --ref "..."` | Record a project convention and where to verify it |
| `relaylog setup --list` | Read saved setup notes, with a cursor for older entries |
| `relaylog inspect` | Read workflow and environment references in this checkout |
| `relaylog --workspace /path/to/project resume` | Look up a project from another folder |
| `relaylog --project sample-service resume` | Use the same explicit identity you supplied when saving |

### Where the data lives

RelayLog identifies a repository using its normalized Git origin. HTTPS and SSH clones of the same repository share task history on the same machine. A local Git repository uses its common Git directory when there is no recognized origin. A plain folder uses its resolved path. Use the same explicit `--project` value across commands to group aliases or distinguish environments with the same origin.

`relaylog init` prints the database path. Set `RELAYLOG_HOME` to choose a different local data directory. Checkpoints and notes are ordinary, unencrypted SQLite data. Save a link to a credential manager entry or a runbook if needed. Keep passwords, access tokens, private keys, and signed links out of notes and references. Anyone with read access to the database can read its contents.

### Pilot scope

RelayLog supports fresh-chat handoffs **on one machine**. Assistants discover the CLI through project instruction files and save at milestones when they follow those instructions. After an abrupt quota cutoff, recovery can surface the latest accessible answered turn. The receiver still checks Git for partial edits. Native chat migration, hosted web chats, and live GitHub configuration remain distinct from a local handoff. See [research notes](docs/research.md).

## Contribute

Run `python -m unittest discover -s tests -v`. A small synthetic fixture for an unsupported transcript format, an unusual Git layout, or a failed handoff makes a good first contribution. See [CONTRIBUTING.md](CONTRIBUTING.md).
