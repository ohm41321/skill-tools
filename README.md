<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-en-dark.png">
    <img src="docs/assets/banner-en-light.png" width="100%" alt="project-discovery: understand the project before you plan it. A page of a client's terms of reference with three highlighted phrases, each with a plain note beside it: its vendor is gone, ask how to connect before you quote; work without an end, get a limit in writing; almost the whole system by day 45, no first payment without it.">
  </picture>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Claude_Code-skill-1f4396" alt="Claude Code skill">
  <img src="https://img.shields.io/badge/Codex-skill-1f4396" alt="Codex skill">
  <img src="https://img.shields.io/badge/Python-3.9%2B-1f4396" alt="Python 3.9 or newer">
  <img src="https://img.shields.io/badge/reads-PDF_%C2%B7_Word_%C2%B7_Excel_%C2%B7_PowerPoint-5a5f6b" alt="Reads PDF, Word, Excel and PowerPoint">
</p>

<div align="center">

**English** · [ภาษาไทย](README.th.md)

[What you get](#what-you-get) · [How it works](#how-it-works) · [Install](#install) · [Use it](#use-it) · [What leaves your computer](#what-leaves-your-computer) · [Limits](#limits)

</div>

---

A client sends a long terms of reference, a few chat messages and a spreadsheet. Somebody has to walk into the meeting
next week, say what the job is, and not promise the wrong thing.

`project-discovery` is a skill for **Claude Code** and **Codex** that reads all of it and explains the project to that person
first. Then it looks for what your team has already built, what others have built, and which technology fits, and recommends
one approach. It works on its own and stops only for an answer that would change the direction of the work.

## What you get

| File | For | Answers |
|---|---|---|
| `OVERVIEW.html` | You, before the meeting | What it is, what they want, what to build, how it works, what is out of scope, what is hidden, what to ask, who did it before, how to build it, how hard it is |
| `BRIEF.md` | Whoever plans and builds | Every requirement with its source and an acceptance example, assumptions, options and evidence |

The pictures below come from [a made-up example](examples/room-booking/): an invented client wants to replace its paper
book for meeting rooms. The page is in Thai, the language this skill was made for first.

**The project in plain words, with one case from start to finish**

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/page-what-dark.png">
    <img src="docs/assets/page-what-light.png" width="100%" alt="Top of the overview page: title, a stamp that says ready to plan, budget, go-live day, number of room displays and closing date, then a short explanation and an example of one person booking a room">
  </picture>
</p>

**What a quick reader would miss, what it could cost, and what to do about it**

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/page-hidden-dark.png">
    <img src="docs/assets/page-hidden-light.png" width="100%" alt="Three hidden points: the word prototype means almost the whole system, the personnel system has no vendor any more, and at least 14 room displays are missing with nobody named to buy them">
  </picture>
</p>

**One case through the finished system**

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/page-flow-dark.png">
    <img src="docs/assets/page-flow-light.png" width="100%" alt="Swimlane drawing of one booking: staff member, booking system, approver and building office, with the two points where it goes back to the first step">
  </picture>
</p>

Further down the page are the questions for the client, each with what a yes or a no would mean for the work, and a button
that copies them all, ready to send.

## How it works

```mermaid
flowchart LR
  A[Documents<br>and chat] --> B[Understand<br>and explain]
  B --> D1[Your own<br>earlier work]
  B --> D2[Others who<br>did it]
  B --> D3[Technology<br>that fits]
  D1 --> E[Recommend<br>one approach]
  D2 --> E
  D3 --> E
  E --> F[Review by<br>fresh agents]
  F --> G[OVERVIEW.html<br>BRIEF.md]
  G ~~~ H[ ]
  style H fill:none,stroke:none
```

- **You can read before it is finished.** The explanation comes before the research, so a wrong reading is caught early.
- **Three searches run at the same time.** The one for earlier work covers this computer, the machines in your SSH
  configuration, your GitHub repositories and your old agent chats.
- **What could not be searched is on the page.** "Not found" is only claimed for places that were really looked at.
- **Two fresh agents check the result.** One reads only the page and tells the project back. The other tries to refute the
  brief against the documents. In the example it found that the booking software recommended at first had a double-booking
  report that was closed without a fix. The recommendation changed.

### Quotes are checked by a script, not by a promise

Everything is kept in one file, and `check-brief.py` refuses to write the two results until it passes.

| The script proves | It cannot prove |
|---|---|
| Each quote stands in the document, at the place that is cited | That the reading is right |
| No page that could not be read is kept quiet | That a web page supports the claim made from it |
| Every requirement and abbreviation is explained | That the explanation is clear |
| A blocking question cannot disappear without an answer | That an answer was really given |
| The two results do not copy long passages from the documents | |

The second column is the work of the two agents above, and yours.

## Install

You need Python 3.9 or newer and [uv](https://docs.astral.sh/uv/). [gh](https://cli.github.com/) and SSH are optional and
only used to look for earlier work.

```sh
git clone https://github.com/ohm41321/skill-tools.git
cd skill-tools
```

**Claude Code**

```sh
mkdir -p ~/.claude/skills
ln -s "$PWD/project-discovery" ~/.claude/skills/project-discovery
```

**Codex**

```sh
mkdir -p ~/.codex/skills
ln -s "$PWD/project-discovery" ~/.codex/skills/project-discovery
```

Start a new session afterwards. `git pull` updates both.

## Use it

Call it by name and give it the files. With many skills installed the descriptions in the list are cut short, so the name is
the safe way.

```text
/project-discovery  ~/Downloads/TOR.pdf ~/Downloads/data.xlsx          Claude Code
$project-discovery  explain TOR.pdf, we meet the client on Monday      Codex
```

Other things to ask for:

- "Only explain what this document means." It stops before the research.
- "The client answered: 90 days, and they buy the displays." It changes what depends on that and draws the page again.
- "Explain R5" or "Why ask Q2?" It answers in plain words, then the technical side, with the page it comes from.

The result is a folder in your project: `scope/<date>-<name>/`. The next step is a plan from `BRIEF.md`, with whatever you use
for planning. It works well next to [Luciazero](https://github.com/ohm41321/luciazero), and does not need it.

## What leaves your computer

Read this before you use it on a client's documents.

- **Your agent reads the documents**, so their text goes to the model provider you use with Claude Code or Codex, as with any
  file you open there.
- **Search words** go to web search and GitHub code search. The skill tells its agents to use general words and never a
  client's name, a project name or a sentence from the documents. That is an instruction, not a technical barrier.
- **Your other machines are searched.** `find-work.py` signs in to every host in `~/.ssh/config`, lists project folders and
  searches in files. It only reads, prints paths and not contents, and leaves out files and folders that hold secrets by their
  names. To leave out a machine, name it in `~/.config/project-discovery/places.json`: `{"skip": ["that-host"]}`.
- **Copies of the documents** stay in `private/` inside the result folder, which keeps itself out of git. The two results hold
  no long quotes, but can still hold client information. Look before you share them.

## Limits

- Tried from start to finish on one real terms of reference and on the made-up example. It has not been compared with a plain
  prompt on finished projects yet, so nobody can say how much it helps.
- The headings and labels of `OVERVIEW.html` are in Thai. What the agent writes on it is in your language.
- Scanned pages are read by the agent from a picture. This was tested only on scans made for the test.
- Made and tested on macOS. The search was also tried against Linux servers. Nobody has tried it on Windows.

[DESIGN.md](DESIGN.md) has the reasons behind the design, what went wrong on the way and the known gaps, in Thai.

## In this repository

```text
project-discovery/
  SKILL.md          the steps, and when to stop and ask
  references/       how to explain, what a brief holds, the prompts for the agents
  scripts/          extract.py, check-brief.py, overview.py, find-work.py
  test.sh           every self-test, about 10 seconds
examples/           a made-up project: the documents and both results
docs/assets/        the pictures on this page, and the script that draws them
```

After a change, run the tests:

```sh
./project-discovery/test.sh
```
