# `private/brief.json`

The only file you edit. `check-brief.py <run> --init` writes an empty one, and `check-brief.py <run>` checks it and
renders `BRIEF.md` and, once `explain` is there, `OVERVIEW.html`. Write it with a script or a file tool, in the owner's
language, in full sentences that the client could read. All lists must exist, even empty.

A `PROBLEM` line has to be fixed. A `NOTE` line is something to look at: a page or paragraph that nothing cites, or a number
that is in a requirement but in none of its quotes.

## Top level

| Field | Content |
|---|---|
| `title` | Name of the work |
| `readiness` | See below |
| `summary` | At most 1000 characters. What the job is, the recommendation, and what is still uncertain |
| `sources` | `{id: "D1", revision, date, issuer}` for every extracted file. `"unknown"` is an answer |
| `explain` | What the owner reads first. Its own file: `explain.md`. `null` only while `readiness` is `draft` |
| `recommendation` | `{option: "O1", why, change_mind, risk_first, technology: [{for, pick, why, serves: ["R4"], claims}]}` or `null`. The option it names needs at least one claim, and `tradeoffs` that say what the owner accepts by choosing it. `serves` names the requirements that a technology is there for |
| `review` | `{kind: "independent" or "self", findings: [{severity: "major" or "minor", text, resolution}]}` |

| `readiness` | When |
|---|---|
| `draft` | Still working |
| `blocked` | A `blocking` question is open and everything that does not depend on it is done |
| `interpreted` | The reading is finished and reviewed; no research was asked for |
| `ready` | Nothing blocks, all three research topics are covered, one option is recommended, the review is settled |
| `no_viable_option` | The same, but every option fails a requirement |

## Lists

**`requirements`**

    {"id": "R1", "text": "...", "scope": "in", "origin": "stated", "status": "confirmed",
     "evidence": [{"source": "D1", "locator": "p3", "type": "text", "quote": "..."}],
     "acceptance": "..."}

- `scope`: `in`, `out` or `unclear`. An `unclear` one must be named in the `affects` of a question or an assumption.
- `origin`: `stated` needs a document, `owner` needs an answer (`{"source": "A1"}`), `inferred` needs `reason`.
- `status`: `confirmed`, `open` or `conflicting`. An `open` or `conflicting` one must be named in the `affects` of a
  question or an assumption. `conflicting` also needs evidence from both sides and `decider`, and before the brief can be
  `ready` an assumption that says which side the work follows until the client decides.
- `acceptance`: a result someone could check, such as "a scanned 20-page request shows its amount and applicant within a
  minute". If it cannot be written, put what is missing in `acceptance_missing` instead. It is as strict as the requirement:
  "all databases" is not accepted with two. If less would be fair, that is an assumption for the client to confirm.
- One requirement is one thing that can be accepted or refused by itself. Group small items that are accepted together:
  a brief with 25 good ones is read, one with 120 is not.

**Evidence** in a requirement, or in a question that a document settles:

- Text: the exact words in `quote`, from the unit in `locator`. They say the whole of what the entry says, also who does
  it and in which phase: "design and plan for AI in the next phase" is work now, and no proof that AI is out of scope. A
  run (`p1-p2`, `L10-L14`) or a cell range (`Sheet!A1:C4`) also works. Spaces and line breaks do not matter. Keep it to
  one sentence, at least 8 characters.
- Picture: `{"source": "D2", "locator": "p4", "type": "visual", "reads": "..."}`. Put your reading in `reads`. It must then
  be confirmed by a second reading that did not see the first (`reread`), or by the owner (`"confirmed_by": "A2"`). The two
  may differ in punctuation, spaces and tone marks, in nothing else. If they disagree, look again; if they
  still do, ask when it would change the work, and otherwise report the spot in `unread`.
- `p3.img` is the picture on a page that also has text. `extract.py --page` adds an image to any other page.
- `p3.note1` is a comment or a filled form field on a PDF page, and `p3.marks` shows marks without words, such as a line
  through a sentence. Somebody added them later, so they may overrule the text below.
- `~~30~~` was struck out in the original and probably no longer counts. `[?]` is a character that could not be read, and
  `10^6` a raised digit. Quote them as they stand in the text file; a quote from inside `~~ ~~` must carry the marks. A PDF
  does not say that a digit is raised, so look at the page when a number such as 106 or 1000 matters.
- `☑` and `☐` are ticked and empty boxes of a form, and a comment, a note or a form field that nobody cites is always reported,
  because it was added after the text around it.

**`questions`** (at most 5 without an answer, `open` and `assumed` together; the rest become assumptions. Only blocking ones
may go over 5, and then nothing else may be waiting)

    {"id": "Q1", "text": "...", "blocking": false, "status": "assumed", "assumption": "S1", "affects": ["R4"],
     "changes": "what a different answer would change", "decider": "who can answer", "by": "before the price is set",
     "listen_for": [{"answer": "yes", "means": "..."}, {"answer": "no", "means": "..."}]}

- `status`: `open`, `assumed` (needs `assumption`) or `answered` (needs an entry in `answers`, or `evidence`).
- `text` is ready to send: one question, with the choices if there are any, understandable without this brief.
- `changes` completes the sentence "the answer affects ...". `listen_for` has two or more likely answers that differ, and what
  each would mean for the work. Every answer must fit the question: when they answer two different things, it is two questions.
- `by` is optional: the moment after which the answer comes too late. Never write "go ahead at this price" when nobody has
  estimated the price.
- A blocking question cannot be settled by an assumption, and cannot be dropped later without an answer.

**The others**

| List | Fields |
|---|---|
| `answers` | `{id: "A1", date: "YYYY-MM-DD", who, question: "Q1" or null, text}`: the owner's or client's own words. Name the question only when this settles it, and set that question to `answered` |
| `gaps` | `{id: "G1", text, handling: "Q1" or "S1"}` |
| `assumptions` | `{id: "S1", text, affects: ["R4"], if_wrong, confirm: true or left out}`. The page shows all of them, so write both texts for the owner. `confirm` puts it on the list that goes to the client together with the questions: "we take it that ... , please correct us". Use it for every assumption that would hurt in the contract if the client sees it differently |
| `research` | `{id: "K1", topic: "internal", "prior_art", "tech" or "other", question, result: "answered", "not_found" or "skipped", claims: ["C1"], note, not_searched: [{place, why}]}`. `note` says what was searched when nothing was found. `not_searched` is needed on `internal`, may be empty, and is shown to the owner |
| `claims` | `{id: "C1", text, source, checked: "YYYY-MM-DD"}`. `source` starts with `https://`, `repo:`, `library:` (an entry in the team's knowledge library) or `ticket:` (a task on its board) |
| `options` | `{id: "O1", text, kind: "reuse", "buy", "build" or "mix", passes: true or false, cut_by: ["R2"], claims: ["C1"], tradeoffs}`. `cut_by` only when it fails, `tradeoffs` always for the one that is recommended |
| `viewed` | `{source, locator, note}`: a picture you looked at that no requirement uses |
| `unread` | `{source, locator, note}`: a part nobody could read, and why it matters |

`source` of a claim about a file on another machine: `repo:<machine>:<path>`.

The two results leave the documents' own words out. The checker refuses any text that repeats 40 characters or more of a
document, whether it was quoted or not, so say it in your own words. Official names of 25 characters or more, in `title` and
`issuer`, are allowed.

## What to look for

Go through this list once against the documents. Each line that matters here and is not answered becomes a requirement,
a gap with an assumption, or a question. Leave out what does not matter for this job.

**The deal**
- What is handed over, in what form, by when, and which milestones trigger payment. Look for the day the system itself must
  work: it often sits in a list under an earlier milestone, weeks before the last report
- A prototype or a first version with a date: what it must already do on that day. Follow the clauses it points to, one by one;
  "prototype" in a contract can mean most of the system
- Budget or ceiling, and whether it includes VAT and covers licences, cloud, devices, data entry and running costs. Rules for
  building the price: fixed multipliers, a breakdown by category, tax
- The small things that cost money because there are many: printed copies of every report and manual, drafts, training places,
  meetings and publicity without extra pay, equipment to hand over
- Penalties and the day they are counted from, advance payment, guarantees, warranty length, response times, who pays for changes
- Who owns the code and the data; whether open-source or existing products are allowed
- If this is a bid: whether anybody may bid or only those who are invited, the last day to submit, the budget year and whether
  it is still open; what is scored, with points that add up, and how a price becomes points; what goes into the envelopes, how
  many copies and who signs; and every condition a bidder must meet, the short ones too: staff, past work, certificates, the
  field it is registered for, electronic registration, joint ventures, links to other bidders. Say which the owner has, or
  that you do not know

**The users and the work**
- Who uses it, how many, how many at the same time, on which devices. Compare every group that is named anywhere (target
  groups, people to be trained, people who approve) with your list of users before you write that somebody does not use it
- What they do today, and which step hurts
- Roles, approvals, and what happens when someone rejects or makes a mistake
- Languages, accessibility, and training

**The data**
- Where it comes from, who may grant access, its quality and volume, and samples
- Data to move from an old system, and who cleans it
- Personal data: legal basis, retention, deletion, and where it may be stored

**The system**
- Systems to connect to, whether an interface exists, who controls it and its test environment
- Where it must run: the client's servers, a government cloud, a public cloud, an isolated network
- Numbers for speed, availability, backup and recovery, and whether they are testable as written
- Security standards, logs, and penetration tests
- For AI features: the accuracy that is acceptable, who checks the output, what happens when it is wrong, and whether
  data may go to an outside model

**Afterwards**
- Who runs it, who supports it, and what they need in order to take over
- How long it must last, and what happens to the data at the end

**Signs of trouble in the text**
- "at least", "such as", "including but not limited to", "as the committee sees fit", "all systems", "in real time": each
  is a scope without an end
- One feature described twice in different words, numbers that differ between body and annex, a deadline that does not fit
  the milestones
- A named product or version where a function was meant
- Text copied from another project: a wrong organisation name, a module nothing else mentions
- A goal or an objective that the list of work never comes back to, or the other way round
- Something the background chapter says already exists, and the scope asks for again
