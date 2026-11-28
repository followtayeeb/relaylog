# Contributing

Start with a reproducible handoff. Describe the operating system, Python version, assistant surface, whether you switched folders, branches or clones, what you expected to recover, and what RelayLog returned. Replace identifying names and paths with fictional examples. Use synthetic transcripts for fixtures.

Clone the repository, make a focused change and run:

```sh
python -m unittest discover -s tests -v
python -m relaylog --help
```

Exercise the CLI from the normal command entry point. For a new history reader, include a saved root conversation and a similarly named conversation from a different project. Assert the latter is excluded. For a Git identity change, test two clones, a worktree, and unrelated repositories.

Open a pull request describing the original failure, your fix and what you verified. Changes should preserve local operation, bounded output, and read-only access to native histories. Contributors license their changes under the project's MIT license.
