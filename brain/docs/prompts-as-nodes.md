# Requests as nodes

A research store holds what was found. It usually forgets what was asked. Months later nobody can say why a
card exists, whether a question was already put to the store, or whether an earlier answer was later refuted
and the question is open again. `math_brain.requests` keeps the requests.

## The model

Each request is a node in an append-only JSON-lines ledger: `requests.jsonl` in the working directory, unless
`--ledger` or the `MATH_BRAIN_REQUESTS` variable names another file. A request's id is `req_` plus twelve hex digits of the SHA-1 of the normalized text, so
the same question typed twice, with different case, spacing or punctuation, is one node with a count of two.

| field | meaning |
| --- | --- |
| `text` | the request, with e-mail addresses and home-directory paths removed before it is written |
| `role` | `researcher`, `agent` or `automation` |
| `first_asked`, `last_asked`, `times_asked` | when it was asked, and how often |
| `status` | `open`, `answered` or `dropped` |
| `links` | edges to store node ids or to other requests |

Four relations tie a request to the store:

- `asks_about`: the request concerns this card.
- `produced`: work on the request wrote this card.
- `answered_by`: this card answers the request. Adding the link marks the request answered.
- `follows`: the request continues an earlier request. A thread is everything reachable along `follows`.

The ledger is kept outside the SQLite store. The store's schema refuses node and edge kinds it does not know,
so a new kind inside it would stop older copies from opening the file. Requests and cards meet only through
ids in the links.

## Use

```
python -m math_brain.requests ask "Is the spectral gap of the Glauber dynamics bounded below at beta < 1?"
python -m math_brain.requests similar "spectral gap Glauber lower bound"
python -m math_brain.requests link req_3f0c9a1b2d4e claim_3d7e1176 produced
python -m math_brain.requests node claim_3d7e1176
python -m math_brain.requests open
python -m math_brain.requests backlog --days 30
python -m math_brain.requests show req_3f0c9a1b2d4e
python -m math_brain.requests status req_3f0c9a1b2d4e dropped --note "superseded by the beta < 1/2 question"
```

The ids above are examples. `link`, `show`, `status` and `made` take the id that `ask` printed; an id the ledger
does not hold stops with `no request ...`. `status` is how a request leaves the open list without an answer: set
it to `dropped` with a note saying why, and the note stays on the request.

`ask` prints the earlier requests that share most of their words with the new one. An agent should read those
before starting work: the question may already have an answer, or someone may be working on it.

`open` is one flat list. `backlog` groups the open requests by the day they were first asked, newest day first,
and within a day puts the ones asked most often on top. Each line says how many days have passed since anyone
touched the request (asked it again or linked a node to it) and whether it has produced anything yet; "nothing
produced" is a request nobody has started. That is the view to read when the question is "what did I ask this
week that is still waiting?"

## Starting from the prompts you already have

A new ledger knows nothing until someone asks, but most people who set one up already have months of prompts. The
framework's prompt archive (`framework/dreaming/prompt_archive.py` going forward, `backfill_prompts.py` for the
history in Claude Code and Codex transcripts) writes them to `PROMPTS.jsonl`. `import` turns that file into
requests:

```
python -m math_brain.requests --ledger requests.jsonl import PROMPTS.jsonl
```

It prints one line counting what happened to the rows: `added` (a new request), `again` (a request already in the ledger, asked once
more), `already` (an ask the ledger holds at that time, so running the import twice adds nothing), `automation`,
`short` and `unreadable`. Rows the archive marks `origin: automation` (a loop firing the same prompt every ten
minutes, a launcher's preamble) are left out, because they would turn one request into hundreds of asks; pass
`--automation` to keep them with the role `automation`. Rows with fewer than three content words ("ok do it",
"yes") are left out too, since they mean something only beside the prompt before them (`--min-words` to change
it). The archive writes local time without a zone; the import converts it to UTC on the machine that runs it, so
run it where the archive was written. After the import, `made` and the nightly pass work on the old requests as
on new ones.

## What the work made

A request is only useful later if it points at the cards the work produced, and agents forget to write the `produced`
link. `made` finds the candidates: store nodes made after the request was last asked whose title and text contain
most of the request's words.

```
python -m math_brain.requests made req_3f2a9c01b7de --store brain.sqlite            # list candidates
python -m math_brain.requests made req_3f2a9c01b7de --store brain.sqlite --link     # and record them as produced
```

The score is the share of the request's words a node contains (at least two words and 0.6 by default, `--threshold`
to change it), so a long card is not marked down for saying more than was asked. Nodes made before the latest ask
and nodes already linked are left out. Word overlap finds the obvious answer and misses a card that answers in other
words, so run it without `--link` first, or at the end of a session on the request that session worked on, where the
time window does most of the filtering.

## The nightly pass

`RequestLedger.consolidate(status_of=...)` is meant to run with the other consolidation steps. The status has
to be recomputed from authenticated evidence, so pass
`lambda node: recompute_current_status(store, node, verifier)` from `math_brain.verification`; the store's own
`current_status` refuses any claim that has verification events.

- an open request with a `produced` card that is now verified is marked answered by that card;
- an answered request whose answer is refuted, retracted or found to have a gap is reopened, with the reason in
  its note;
- a card whose status cannot be read is listed under `unresolved`, never counted as an answer;
- open requests untouched for fourteen days, and open requests asked more than once, are listed for a person.

Nothing is dropped automatically. Asking an answered request again reopens it, because a repeat means the
answer did not settle the question.

## At prompt time

`math_brain.request_hook` is a prompt hook for Claude Code and Codex. It reads the prompt, looks it up with
`similar`, and shows the agent at most three earlier requests with their status, how often they were asked and
the cards they produced, before the agent starts the work again:

```
MATH_BRAIN_REQUESTS=requests.jsonl python -m math_brain.request_hook          # Claude Code
MATH_BRAIN_REQUESTS=requests.jsonl python -m math_brain.request_hook --codex  # Codex wants a JSON envelope
```

It prints nothing when the ledger is not set, when nothing is similar enough, for prompts under four words, or
on any error. With `MATH_BRAIN_REQUESTS_RECORD=1` it also records the prompt, after the lookup, so a prompt never
matches itself. The hook entries for Codex and Claude Code are in
[codex-hooks-quickstart.md](codex-hooks-quickstart.md#the-request-hook-from-the-math-brain).

## In the graph

`RequestLedger.graph()` turns the ledger into records a recall or consolidation pass can walk: one
external-reference proxy per request and one `bridges_to` edge per link, from the card to the request's proxy
(and from a follow-up's proxy to the request it follows). The store is not written. Ids and times come from the
ledger, so the same ledger always gives the same records and an unchanged night stays unchanged. With
`--requests-in-graph`, the nightly pass consolidates them with the store's graph, so a card that a request
produced is no longer reported as an orphan, and its request is one step away:

```
python -m math_brain.nightly run --store brain.sqlite --queue queue.jsonl --requests requests.jsonl --requests-in-graph
```

The digest it prints ends with the open requests by day, as `backlog` shows them.

When `MATH_BRAIN_REQUESTS` is set, the math repository's `agent_tools/math_recall.py --id` (not the framework's copy in `dreaming/`) ends a walk with one `[request]` line for each request that asked about, produced or was answered by an opened card.

## Without installing the package

The field-brain starter (`examples/field_brain_starter/` in the math repository, [math-brain-public](https://github.com/{{UPSTREAM_OWNER}}/math-brain-public/tree/main/examples/field_brain_starter); a brain-for-all install does not include it) reads and writes the same ledger with the
standard library alone. `ledger.py` has
`ask`, `link`, `drop` and `list` (`--repeats` for the requests asked on two or more days), `recall.py` lists the
earlier requests that match a question after the records it found, and `hooks/request_hook.py` is the prompt
hook. A ledger can move between the two: the package reads what the starter wrote and the other way round. The
starter adds one event of its own, `seen`, the owner's mark that they have read a result
([brain-building/task-checklist.md](brain-building/task-checklist.md)); the package skips it.

## What it does not do

It does not decide that two differently worded requests mean the same thing. `similar` uses word overlap
(Jaccard on content words) and only proposes candidates; linking them with `follows` is a person's or an
agent's decision. It does not keep conversation transcripts, only the requests themselves.
