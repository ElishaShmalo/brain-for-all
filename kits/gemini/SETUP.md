# Connecting Gemini CLI to the brain

For a user who also runs Google's Gemini CLI. Claude walks through these steps when the user asks. `<brain>` is the
brain folder.

## 1. Gemini CLI is installed

`gemini --version` prints a version. If it does not, install Gemini CLI first (its own instructions); this kit only
connects it.

## 2. Wire the hooks

    python3 <brain>/brain.py kit setup gemini          (Windows: python)

This merges one adapter, `gemini_brain_hook.py`, into `~/.gemini/settings.json` for three events: before the agent
plans (`BeforeAgent`), before each tool (`BeforeTool`) and after the agent's turn (`AfterAgent`). The adapter speaks
Gemini's hook format on one side and runs the brain's lanes (reflexes, the proof and math notes, recall) on the other,
one process per event. Settings already in the file are kept, nothing is added twice, and an existing file is copied
to `settings.json.bak-<date>` first.

## 3. Check it

    python3 <brain>/local/runtime/dreaming/gemini_brain_hook.py --selftest

`python3 <brain>/brain.py feature list` shows `gemini_kit` as on once the settings file names this brain. If a
Gemini session shows no notes from the brain, the Gemini CLI in use may need hooks turned on: see its documentation
on hooks for the version installed (`gemini --version`).

For many Gemini workers at once, `GEMINI_BRAIN_LANES=light` runs only the reflexes and the proof and math notes.

## Removing it

Delete the brain's three entries from `~/.gemini/settings.json`, or put the backup back. Uninstalling the brain
removes the file only if the kit created it and it is unchanged.
