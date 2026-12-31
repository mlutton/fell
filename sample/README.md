# The sample project

These files are the data of Fell's made-up "sample project". They are written by hand, for the sample project only, and are never derived from a real read: nothing is taken from a real run, not even with the names replaced.

## What they are for

- the design of Fell's screens, which needs data to look at;
- tests, which need reads that are the same on every run;
- screenshots in the repository's documents, which must never show real work.

## The files

| File | Stands in for |
|---|---|
| `work-status-both.json` | the work-status read with the `both` view, as JSON |
| `work-status-spend.json` | the work-status read with the `spend` view, as JSON |
| `work-status-cost.json` | the work-status read with the `cost` view, as JSON |
| `plan-view.json` | the plan-view read, as JSON |
| `reads.json` | a manifest of read attempts: which feed, when, the exit code, and the file (or null) |
| `ticket-5011.json`, `ticket-5012.json`, `ticket-5033.json` | `ticket-view`, one ticket with its GitHub details, question, newest comment and scope |
| `answers.log` | an answer log with posted answers and a malformed line |

Each read has the `version` 1 shape that `fell/core/shapes.py` describes. The ticket files are read on request and use the manifest's clock. Everything in the sample is made up: ticket and pull request numbers run from 5000 to 5999, every repository is under `sample-org/`, and every date is in 2031.

The manifest gives a fixed `now`, so a test or a screen can tell a fresh read from a stale one without a clock. A good read (exit 0, or 3 when part was not read) names a file whose `read_at` equals its `at`. A failed read (exit 1 or 2) names no file.

## Checking them

```
python3 -m fell.shell.sample check sample
```

The command checks the JSON files' shapes, that the files agree with each other, that the manifest matches the polled reads, and that the sample shows a blocker of each kind, goals at different stages, three lanes, a pull request on another repository, a pull request that was not read, a limit line, a row that does not wait on the owner (`for_owner` false), and a fresh, a stale and a failed read. The ticket cases cover an open question, scope with a pull request, and a ticket with nothing written yet. The Answer log page reads `answers.log` on request.

## Choosing the sample

`FELL_SOURCE=sample` takes these files; `FELL_SOURCE=home` takes the real reads. With the setting unset, or set to anything else, Fell refuses to read. `FELL_SAMPLE_DIR` names another folder; it defaults to `sample`.

## Adding a case

1. Add the data by hand to the file it belongs in, keeping every number in the 5000 range and every time in 2031.
2. If it is a new kind of case, add its id to `CASES` in `fell/core/sample_check.py`, with a test that removes it and sees the check name it.
3. Run the command above, then the repository's check.
