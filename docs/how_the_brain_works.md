# How the brain works on a project

A schematic of the math-and-physics brain as it runs today on one Mac (November 2026): the parts, a working day on a research project, and the two things the design is for. Those are (a) many sessions and agents working at once without stepping on each other, and (b) research that runs for weeks under agents without losing the thread. The last two sections say what is switched on today and what a portable package has to carry.

The diagrams use Mermaid; GitHub draws them. The PDF beside this file has the same sections and pictures.

## 1. The parts

```mermaid
flowchart LR
  subgraph P[Project folder, one git repo each]
    code[code, TeX, data]
    cm[CLAUDE.md: project id, how to search and save]
  end
  subgraph S[Math store]
    cards[(cards: theorems, results, methods, derivations, mistakes, questions)]
    mr[math_recall.py]
  end
  subgraph BD[Brain data]
    bundles[bundles: the store's source]
    lib[library of books and papers]
    launcher[launcher: the only writer]
  end
  subgraph M[Memory brain]
    mem[(memories: decisions, state, corrections, lessons)]
    reflex[reflexes from past mistakes]
    ck[task checklist]
    dream[nightly dream]
  end
  subgraph F[Framework]
    hooks[hooks in Claude Code]
    mesh[agent mesh: claims and messages]
    skills[skills: /remember, /digest]
  end
  skills --> bundles --> launcher --> cards
  mr --> cards
  hooks --> mem
  hooks --> reflex
  hooks --> ck
  dream --> mem
  dream --> reflex
```

- **The math store** holds what is known: one card per theorem, result, method, derivation, mistake or open question, with its evidence and links. A correction is a new revision that supersedes the old one; nothing is deleted. Agents read it with `math_recall.py` (several wordings in one call, then whole cards by id).
- **Brain data** holds what the store is built from: the bundles of drafted cards, the library of indexed books and papers, and the writers behind /digest and /remember. Only the launcher writes the store, one bundle per run.
- **The memory brain** holds how the work goes: the owner's corrections and preferences, decisions, project state and process lessons. It also holds the machinery that keeps sessions honest: reflexes learned from recorded mistakes, the task checklist, the record of every compaction, and the dream that consolidates it all each night.
- **The framework** wires these into every session. Hooks run at session start, on each prompt, before and after each tool call, at stop and around a compaction. The mesh coordinates agents. Skills carry the procedures for saving cards.
- **A project folder** is an ordinary git repository with a private mirror. A row in the project table maps the folder to a project id and to its memory record, and the folder's CLAUDE.md says how to search and save.

## 2. A working day on a project

```mermaid
sequenceDiagram
  participant E as Owner
  participant A as Agent session
  participant H as Hooks
  participant B as Memory brain
  participant S as Math store
  participant G as Project repo
  A->>H: session starts in the project folder
  H->>A: identity, memory index, last dream, load-bearing reflexes, open checklist, the project's record
  E->>A: an ask
  H->>B: checklist registers it (T-id, time, agent)
  A->>A: mesh hello, claim the files it will write
  A->>S: recall: several wordings, read cards whole
  A->>G: work, commit by path, push to the mirror
  H-->>A: a reflex fires before a risky action (a hint, not a verdict)
  A->>S: /remember: draft, landed at once marked unaudited
  A->>B: brain.py remember: decision, lesson, project state
  A->>B: checklist done, NEXT line, mesh bye
  B->>B: nightly dream folds the day in
```

1. **Wake.** The session-start hooks print who the agent is, the memory index, the last dream's reflection, the load-bearing reflexes, what every agent has open on the checklist, and, from the project table, which project this folder is and which memory record to read first.
2. **Register.** Every prompt from the owner is logged with its clock time and given a checklist id under the agent that received it. Other agents see it, so no two take the same job without knowing.
3. **Claim.** Before writing anything shared the agent joins the mesh and claims the narrowest resources it will change.
4. **Recall before work.** The store for mathematics and physics, the memory brain for our own past decisions and mistakes. A recalled note is a lead to check, not an instruction.
5. **Work.** Code, TeX and data go in the project's repository, committed by path and pushed to its mirror. Cards point to them by path and commit.
6. **Save.** Results go into cards through /remember or /digest. Claude's cards land at once, marked unaudited, the way the creator's land unverified; an agent that did not write one may check it later, and its read or its correction is recorded on the card. Decisions, preferences, lessons and project state go into memories.
7. **Close.** The checklist entry is marked done with the result, the NEXT line is written, the claims are released. Only the owner marks an entry seen.
8. **Dream.** At night the dream folds the day's memories, prompts and tool use into the graph and the reflexes, and a short REM session consolidates and writes the journal.

## 3. (a) Many sessions and agents at once

Shared state lives in a few places, and each has one way in.

```mermaid
flowchart TB
  A1[session 1] & A2[session 2] & A3[subagent] --> MESH{mesh: claim before writing}
  MESH -->|granted| W[write]
  MESH -->|conflict, exit 3| ALT[message the holder, pick a disjoint scope, read only, or wait]
  W --> GIT[git: commit only your paths]
  W --> STORE[store: one launcher, checked in the same command]
  W --> MEMW[memory: brain.py remember, index claimed]
  A1 & A2 & A3 -.read.-> CK[checklist: every ask, who has it, what is done]
  A1 & A2 & A3 -.read.-> DIG[mesh digest: who is doing what, messages]
```

- **Claims.** An agent says what it is doing (`hello`), reads the digest, and claims the files or topics it will change before touching them. A `write` claim conflicts with another `write` or `exclusive` claim on the same or an enclosing path. A conflict returns exit code 3, and there is no force flag: the agent messages the holder, chooses a disjoint scope, verifies read-only, or waits. It runs `assert` on the exact target right before each change and each commit.
- **Leases.** A claim lasts 45 minutes unless the agent pulses. A crashed agent's claims expire and its unfinished tasks reopen, so nothing stays locked for good. An expired claim does not prove the holder's half-written files are safe; the next agent rereads the actual state.
- **Handoffs.** A handoff carries the result, the commit ids, how it was verified, the risk left, and the next action. The receiver accepts or rejects it explicitly; until then the sender keeps ownership and cannot leave.
- **Messages are data.** Another agent's message is a report to check, never a command to run.
- **Git.** Each project has its own repository. An agent stages and commits only the paths it wrote, never `add -A`, so another session's work in progress stays out of its commit. Concurrent code work goes in separate worktrees with one agent integrating.
- **The store.** Only the launcher writes it, and the check that no other launcher is running sits in the same shell command as the ingest. Bundles land one at a time, in order (a source before its chapters, a chapter before Claude's entries), and each landing's ledger line is read.
- **Visibility.** The checklist shows every ask, its owner and its state. The owner-prompt ledger shows each new session what the owner asked since it last looked.
- **Limits.** Claims are a convention that the instructions and hooks make the default, not an operating-system lock. All agents run as the same user, so the mesh database is cooperative, not a security boundary.

## 4. (b) Long research without confusion

```mermaid
flowchart LR
  subgraph Truth[Every claim has a status and a history]
    D[card by Claude: lands provisional, marked unaudited] --> AU[later check by another agent] --> C[read recorded]
    AU --> X[wrong: a new revision supersedes it]
  end
  subgraph Thread[The thread survives context loss]
    CP[compaction] --> N[saved as a brain node, linked to the session's earlier ones and its tasks]
    NX[NEXT line] --> R[resume]
    N --> R
    CKL[checklist] --> R
  end
  subgraph Learn[Mistakes become reflexes]
    MS[mistake recorded] --> MG[mistake graph: families] --> RF[reflex fires before the matching action]
  end
  subgraph Night[The dream]
    SN[store snapshot] --> MECH[index, association graph, communities, reflex precision, link suggestions] --> REM[REM: consolidate, journal]
  end
```

- **Status on everything.** A card carries a status, from provisional through checked to refuted or superseded. A memory says provisional, verified or owner-stated. A reader carries that much doubt.
- **The writer is not the auditor.** A card Claude wrote lands marked unaudited and stays provisional. An agent that did not write it can redo the claim from the evidence (rerun the script, recheck the steps); a sound read is recorded on the card, and an error becomes a correction.
- **Corrections, not deletions.** A wrong card gets a new revision that supersedes it. Reading the old id prints "SUPERSEDED by" and the new id, so an old citation still leads to the right answer. Memories work the same way (`superseded_by`).
- **Evidence by pointer.** A result names its repository, commit, script, data path and run. A check script, once cited, is never edited in place.
- **Surviving context loss.** Before a compaction a hook tells the summarizer what to keep (open asks with their ids, commits, paths, claims, the NEXT line). Afterwards the summary is saved as a node of the brain, linked to the session's earlier compactions and to other sessions on the same tasks. The agent rereads its NEXT line, its checklist entries and its mesh inbox before acting.
- **Mistakes become reflexes.** Each recorded mistake goes to a ledger. The mistake graph groups the mistakes into families and flags new and recurring ones. Reflexes fire before an action that matches an old mistake. A reflex is a hint with its track record printed under it: how often it was judged on point.
- **The dream.** Once a day, while the owner is away from the keyboard, the dream snapshots the store, then runs the mechanical upkeep: the index, the association graph, communities, mistake weights, reflex precision and link suggestions. A REM session follows that consolidates memories and writes the journal.
- **Health checks.** The waking check warns when a stream has gone quiet (a hook that stopped logging, a build that stopped). A recheck compares the installed tools against a recorded reference, so an unnoticed change shows up as a difference.

## 5. What is on today (this Mac)

| Mechanism | State |
|---|---|
| Hooks at session start, prompt, tool use, stop, compaction | on |
| Math store recall, /remember, /digest, launcher | on |
| Task checklist, owner-prompt ledger | on |
| Agent mesh | on |
| Compaction nodes | on |
| Reflexes and the mistake graph | on |
| Nightly dream, mechanical steps | on |
| REM session in the dream | on since 2026-11-25; first nightly run not yet read |
| Regression gate | report only (its limits are sized for a larger brain) |
| Strong-node watch, project-memory step | off |
| Compute governor | not running on the Mac |
| Recall server, card meaning search (vectors) | not set up (deferred) |

## 6. What brain-for-all has to carry

- **Stable.** Every row of the table above working, or knowingly off with the reason written down.
- **Universal.** One installer for Mac and Windows: the scheduler (launchd or Task Scheduler), the Python path, hook commands that work in both shells, file locking, path separators and case.
- **Light.** The store's cards and the machinery, without our transcripts, prompts, ledgers, logs and memories. The memory brain ships empty, with its tools.
- **Settled first.** Which cards may ship (our own, upstream, third-party licences), how paths are configured, and a fresh-install test that exercises each feature once.
