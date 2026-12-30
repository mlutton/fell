# The screen design

Mock-ups of Fell's screens, as plain HTML pages on one stylesheet. Open `screens/now.html` in a browser and follow the links. The pages are only for looking at: they read no data and post nothing. Their one script makes the Copy buttons work.

The design settles the layout, the navigation and the look. It does not settle the shape of the data or what counts as blocked.

## The files

| Path | What it is |
|---|---|
| `fell.css` | the whole look: colours, type, spacing and every component, light and dark, desk and phone |
| `screens/style.html` | the style sheet to look at: each colour with its one meaning, the type sizes, the spacing, each component with its class names |
| `screens/now*.html` | what needs the owner: with items, empty, stale read, failed read, empty then a failed read, no read yet, and every kind of item |
| `screens/work*.html` | work in progress by lane: full, empty, stale, failed |
| `screens/ticket*.html` | one ticket and the answer box: full, nothing written yet, stale, failed, answer posted, answer not posted |
| `screens/plan.html`, `spend.html`, `sessions.html` | the next three areas, far enough to fix the navigation |
| `screens/*-dark.html`, `*-phone.html`, `*-phone-dark.html` | the same screens in dark and at phone width |

Decisions and History have a place in the navigation and no screen.

## What a build keeps

- **The theme.** `.fell` is light; `data-theme="dark"` on the same element is dark.
- **The width.** `.fell` is a size container. Below 680 px of its own width the phone layout applies, so a narrow pane gets it too.
- **The read line.** Every screen says when its data was read and how old that is. A screen fed by two reads names both. When the screen's main read fails, the line becomes a solid band across the page; a second read that fails is a plain line. On Now and Work the heading moves to the past tense ("4 things needed you at 11:58").
- **Empty is not failed.** "Nothing needs you" appears only after a good read.
- **Gold is rare.** It marks the count in the navigation and the longest wait: the bar in light, the bar and its time in dark. With nothing waiting there is no count and no wait, and in dark the heading "Nothing needs you" takes the gold instead. There is no red: a failure is the solid band.
- **The marks.** Part woven is under way, fully woven is done, bare threads are blocked, a dashed outline is not started, a filled square waits on the owner. The words always stand beside the mark.
- **One action.** Posting an answer on the Ticket screen. Recheck now, on the Now screen, is a second button and only reads. Merging is a link to GitHub; releasing a ticket and opening a session are commands shown as text to copy.

## The data

Everything shown comes from the files in `sample/`, or is more of the same made-up kind:

- The stale and failed screens for Now, Work and Ticket use later times and failed attempts that `sample/reads.json` does not hold.
- `now-every-kind.html` adds two items the sample does not hold: a session gone quiet, and a wait that ended with no answer.
- The text in the answer box is made up.

Grouping by lane, and a ticket's title on a running session, come from joining the work read to the plan read by ticket number. "Blocks" on the Ticket screen is the plan's blocked-by list read from the other side.

## Fields the screens need and the sample does not hold

A dashed box or a word in brackets stands where each belongs. The Ticket mock-ups also still show dashed boxes for the current scope and the newest comment from a session, which `sample/ticket-*.json` now holds as `scope` and `newest`.

- Ticket, after posting: the link to the new comment.
- Now: the command that releases a ticket, and the one that opens a session.
- Sessions: the size of each pool, how many places are free, and where each session runs.
- Spend: the owner's own wait time per ticket, and the weekly quota readings (`quota` is empty).
- Work: a lane on each running session. The lanes shown are the plan's goals.

## Open points

- Nothing in the data says when a read is stale. The mock-ups use 9 minutes, three missed reads if a read is made every 3 minutes.
- A read can be good but partial: one repository is not read, and the read line says so. The mock-ups still say "Nothing needs you" then, though an item in that repository would be missed.
- In the sample, pull request 5041 waits to be merged from 09:10 but was opened at 10:10.
- The mock-ups load the Manrope typeface from Google Fonts. The app does not: it serves the font file itself from `fonts/` (stored as base64 text, `manrope.woff2.b64`, with its `OFL.txt` licence), so that a page asks nothing of another site.
