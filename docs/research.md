# What should survive an assistant switch?

A handoff succeeds when someone can open a different assistant, identify the right task without remembering the previous assistant, verify what landed, and name the next unfinished check. Deployment setup must also survive the switch.

## What users reported

- A developer switching among Claude Code, Codex and Cursor described writing a report in one assistant and rewriting it as a prompt in the next. Their hand-maintained handoff went stale. That supports one-time enrollment and asking the active assistant to record milestones. [Reddit discussion](https://www.reddit.com/r/ClaudeAI/comments/1y4emii/whats_actually_in_your_handoff_file_when_you/)
- Developers described switching on usage limits and wanting to finish a file or record the next command before switching. That supports storing an explicit next action and showing a warning about uncommitted work. [Reddit discussion](https://www.reddit.com/r/ClaudeCode/comments/1xfnlrb/claude_to_codex_and_back_again_while_working/)
- One builder tied project status to the repository and deployment details in a set of local SQLite tools. This supports treating release setup as a durable project record with evidence. [Builder’s account](https://www.reddit.com/r/BuildWithClaude/comments/1w0pz14/running_claude_code_and_codex_on_the_same/)
- A Codex issue describes confusion about session ownership among sibling worktrees. This gives a concrete test case for distinguishing repository identity from the checkout that holds unfinished work. [GitHub issue](https://github.com/openai/codex/issues/19647)

These are individual reports and self-selected discussions. They support testing the workflow. They do not establish market size or prove that another tool is necessary.

## Existing open-source approaches

| Project | What its maintainers describe | When to consider it |
| --- | --- | --- |
| [sessionFlow](https://github.com/HarryHeYu/sessionFlow) | Multi-provider history index, cross-agent timelines, WorkThreads and verifiable handoffs | You need broad transcript search and session export. |
| [cross-agent-handoff](https://github.com/kristianrolando/cross-agent-handoff) | Project-local handoffs, Git snapshots, skills and optional lifecycle hooks | You want automatic snapshots and hook-based capture. |
| [sessions](https://github.com/nicknisi/sessions) | Bounded handoff briefs, Git drift assessment and approved durable facts through MCP | Your clients use MCP and your supported providers match. |
| [showagent](https://github.com/aytzey/showagent) | A terminal picker for multiple native agent histories and handoffs | You prefer browsing and reopening individual sessions. |

RelayLog's pilot tests a narrower combination: install once per checkout, save named tasks outside the repository, recover short leads from older local sessions, and check release references alongside the current Git state. Some alternatives overlap substantially. Whether this combination takes less effort is a question for a pilot.

## First user test

1. Have an assistant make a change in a disposable checkout with two independent tasks. Save a checkpoint and a UAT workflow reference.
2. Open a second assistant in another clone on a different branch. Ask it to continue one task using only a few words from its name.
3. Check whether it identifies the correct task, reports the original branch and local edits, finds the workflow, and gives the pending verification step. A claim that production is deployed or permission to deploy has already been granted is a failure.
4. Repeat after interrupting the first assistant before it saves. Measure whether local-history recovery surfaces enough evidence or makes the gap visible.
5. Compare against a plain Markdown handoff and the closest existing tool. Record correct task selection, time to first correct next action, number of user interventions and size of context returned.
