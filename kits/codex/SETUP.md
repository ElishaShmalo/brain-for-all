# Connecting Codex to the brain

For a user who also runs OpenAI's Codex CLI. Claude walks through these steps when the user asks. `<brain>` is the
brain folder.

## 1. Codex is installed

`codex --version` prints a version. If it does not, install Codex first (its own instructions); this kit only
connects it.

## 2. Wire the hooks

    python3 <brain>/brain.py kit setup codex          (Windows: python)

This renders the brain's Codex wiring (`framework/hooks/hooks.codex.template.json`) for this brain and merges it into
`~/.codex/hooks.json`:

- hooks already in that file are kept, and nothing is added twice (running it again adds 0);
- an existing file is copied to `hooks.json.bak-<date>` first;
- a hook whose script this package leaves out is not written, and the setup names it.

What the hooks do in a Codex session: the reflexes and danger sense before a tool call, the task checklist, the
compaction nodes, the stop guard and the summary at the end of a turn, the same lanes a Claude session gets.

## 3. Trust the hooks in Codex

Codex asks before it runs new or changed hooks. Start `codex`, type `/hooks`, review the brain's hooks and trust them.
An older Codex that does not run hooks at all needs them turned on in `~/.codex/config.toml`:

    [features]
    codex_hooks = true

## 4. Check it

`python3 <brain>/brain.py feature list` shows `codex_kit` as on once `~/.codex/hooks.json` names this brain. In a
Codex session, the first prompt should bring back the brain's notes (a reflex, a checklist line).

## Removing it

Delete the brain's entries from `~/.codex/hooks.json`, or put the backup back. Uninstalling the brain removes the
file only if the kit created it and it is unchanged; a file that was there before stays, with its backup.
