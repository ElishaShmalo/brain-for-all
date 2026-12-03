# Setting up the fleet kit

These are the steps Claude walks through with the user when they run `python <brain folder>/brain.py kit setup fleet`
(on the Mac `python3`). One question at a time. The kit's job is written by setup but loaded or registered only in
the last step, and only when the user says yes.

The result is one file, `<brain folder>/local/fleet/supervisor/manifest.json`, made from
[manifest.example.json](manifest.example.json): the list of Codex threads the supervisor keeps going. Leave a `<...>`
value in any field not yet answered; the kit stays not set up until every placeholder is gone.

Below, `<sup>` is `<brain folder>/local/runtime/fleet/supervisor` and `<manifest>` is the file above.

## 1. What the supervisor is for

Say what it does in plain words: for each thread the user lists, until the time they give, it resumes the thread
whenever its terminal has stopped, every minute if need be, with nobody watching. The turns are read-only (codex's
sandbox denies writes) and never ask for approval; they spend tokens on the user's codex account. Ask whether they
want that. If not, stop here; the kit stays not set up.

## 2. What it needs

- Python's `psutil` for the Python the brain runs (`answers.json`, `python`): `python -m pip install psutil`.
- The codex CLI, signed in (`codex login`). On the Mac the Homebrew cask (`brew install --cask codex`) or the npm
  package (`npm install -g @openai/codex`); on Windows the npm package. The supervisor runs the native binary, never
  the node wrapper.
- The compute governor job on (`local.brain.governor` on the Mac, `ComputeGovernor` on Windows). Without its state
  file the supervisor launches nothing and writes `launch-paused-compute` in every roster row.

The job finds codex on its own PATH, which on the Mac is `/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin`, not the
shell's; step 4 checks under that PATH. If codex is elsewhere (nvm, a custom npm prefix), add `FLEET_NATIVE_CODEX_EXE`
with the native binary's full path to the job's `EnvironmentVariables` in
`~/Library/LaunchAgents/local.brain.fleet.supervisor.plist`, or set it for the user on Windows
(`setx FLEET_NATIVE_CODEX_EXE <path>`).

## 3. Enroll each thread

For each thread, ask, and fill one row:

- `thread_id`: the thread's id, a UUID. It is the end of the thread's transcript file name under `~/.codex/sessions`
  (`rollout-<time>-<id>.jsonl`). The newest ones: `ls -t ~/.codex/sessions/*/*/*/ | head` on the Mac,
  `Get-ChildItem -Recurse $HOME\.codex\sessions | Sort-Object LastWriteTime -Descending | Select-Object -First 5` on
  Windows. Ask which thread it is; never guess from recency.
- `cwd`: the folder the thread works in, as a full path (on Windows with backslashes, written `\\` in JSON).
- `mesh_agent_id`: the name the worker uses on the agent mesh (letters, digits and `. _ : -`).
- `task`: one line of what it continues. The supervisor adds that the turn is read-only; it cannot widen the task.
- `service_until`: when service ends, in UTC with a `Z` (`2030-01-31T18:00:00Z`). After it, the thread is left alone.
- `active_seconds_required`: 0 unless the user wants a minimum of observed working time as well.
- `enrollment_id`: a new UUID (`python3 -c "import uuid; print(uuid.uuid4())"`). A new id resets the row's counters.
- `enabled`: `true` to serve the row. Keep the rest of the row and set it to `false` to pause one thread.

Leave `controller` as it is unless the user asks: two turns at once at most (one while they are at the keyboard), a
roster row every 60 seconds.

## 4. Check it

    env PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin <python> <sup>/supervisor.py --manifest <manifest> --validate
    <python> <sup>/supervisor.py --manifest <manifest> --once --dry-run

`<python>` is the Python the job runs: the `python` in `<brain folder>/answers.json`, the first entry of the job's
`ProgramArguments` (on the Mac the PATH above is the job's own). On Windows, `<python> <sup>\supervisor.py --manifest
<manifest> --validate`, and the same for the second. The first prints how many workers are enrolled and the codex it will run. The second prints one roster row and the
launches it would make (`dry-run-launch`; `launch-paused-compute` instead means the governor's state is missing or
says to wait), and writes no state. `python3 <brain folder>/brain.py feature list` now
shows `fleet_supervisor_kit` as on. The kit's tests, against a fake codex:

    python3 <brain folder>/brain-data/tools/test_fleet_supervisor.py

## 5. Optional: the sandbox probe

    cd <sup> && python3 integration_probe.py

One real, throwaway codex turn (no thread is resumed) that tries to write two files under the read-only sandbox and
passes only if both writes are denied. It spends one turn's tokens; ask first. This is the only check here that runs
the real codex with the supervisor's flags.

## 6. Turn it on

With the user's yes:

- Mac: `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.brain.fleet.supervisor.plist`. Output and
  errors go to `<sup>/launchd.log`.
- Windows: `schtasks /create /tn "\FleetContinuitySupervisor" /xml "<brain folder>\local\scheduler\brain-fleet-supervisor.xml"`.
  Output and errors go to `<sup>\task.log`.

Then, after a minute, read the last row of `<sup>/events.jsonl` together: each worker's status (`queued`, `running`,
`complete`, `ambiguous`, `blocked`), and any `launched` or `adopted-live-process` event.

## Afterwards

- When every enrolled worker is done (or disabled), the supervisor turns itself off: on Windows it disables its task,
  on the Mac it writes `<sup>/STOP`. To serve new rows later, remove `STOP` (Windows: also
  `schtasks /change /tn "\FleetContinuitySupervisor" /enable`).
- `ambiguous` means the thread's transcript grew while no process the supervisor knows was running: someone else is
  working the thread. It is not launched again until the user looks; a new `enrollment_id` clears it.
- To stop everything: create `<sup>/STOP`, or `brain.py feature off fleet_supervisor_kit`.
