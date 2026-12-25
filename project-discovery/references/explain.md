# Explaining the project to its owner

`explain` in `private/brief.json` becomes `OVERVIEW.html`. The reader runs the work, may never have done a project like this
one, and will sit across from the client. They should come away able to say what it is, ask good questions, and understand
the answers.

Explain it the way three people at one table would: a senior business analyst (what hurts, for whom, what changes), a
researcher (who tried this and how it went), and a solution architect (what the parts are, which one is hard, what to try
first).

## Fields

    "explain": {
      "what":       "2 to 4 sentences: what it is, who uses it, what it does for them",
      "example":    "one named person, one real case, from start to finish",
      "problem":    "what is wrong today, and why it matters now",
      "goal":       "what is different once this works",
      "difficulty": "how hard it is as a whole, and where the difficulty sits",
      "facts":      [{"label": "Budget", "value": "4,500,000 baht", "refs": ["R2"]}],
      "people":     [{"who": "...", "does": "..."}],
      "parts":      [{"name", "does", "how", "difficulty": "easy | medium | hard", "difficulty_why", "requirements": ["R1"]}],
      "flows":      [{"title", "kind": "new | today", "steps": [{"who", "does", "note"?, "else"?: {"when", "to": 3}}]}],
      "map":        {"zones": [{"name", "nodes": [{"id", "name", "does"?}]}], "links": [{"from", "to", "label"}]},
      "milestones": [{"when", "what", "note"?, "refs": ["R9"]}],
      "hidden":     [{"text", "why", "do", "refs": ["G1", "R8"]}],
      "ours":       [{"name", "did", "lesson", "claims": ["C10"]}],
      "examples":   [{"name", "did", "lesson", "claims": ["C20"]}],
      "terms":      [{"term", "means", "here"?}]
    }

`people`, `facts`, `map` and `milestones` may be left out when the job has none. `refs` of a fact or a milestone names the
entries that say it (a requirement, an answer, an assumption or a claim), and every number in it must stand in one of them:
these are the numbers the owner repeats in the meeting. Two things the page needs live elsewhere:

- `listen_for` on every question without an answer: `[{"answer": "...", "means": "..."}]`, at least two. It is what lets the
  owner react in the meeting instead of only writing the answer down.
- `recommendation.technology`: `[{"for": "...", "pick": "...", "why": "...", "serves": ["R4"], "claims": ["C30"]}]`. Without
  `claims` the page marks it as your opinion. Every hard part needs a technology, or a sentence that says it is people's work.
- `confirm: true` on an assumption, and `by` on a question. The page collects the questions and these assumptions behind one
  button, ready to send. Whatever could end the job or change its price must be on that list: a warning under "hidden" that
  the client never hears about helps nobody.

The rest of the page (what is out of scope, the questions, the assumptions with what happens if they are wrong, the options,
what could not be read) comes from the entries you already have. Do not repeat them in `explain`.

## The first three minutes

`what`, `example`, `problem` and `goal` are what the owner reads before anything else, at most 2,500 characters together.

- Start with what the thing does for somebody, not with the organisation, the law or the technology.
- Use the words people say. "A web page where officers check what the computer read" before "data validation interface".
- The example is a story you made up from the documents, with a person, a thing they want, one thing that goes wrong, and
  how it ends. Say in it that it is made up. It uses only what is in scope now: a handy extra in the story, or a feature that
  the documents leave for later, is heard as a promise.
- Say what the system does **not** do when a reader would assume otherwise ("people still decide").

## The parts

- Five to nine parts, named after what they do. Every requirement that is in scope or unclear belongs to one.
- `does` is for the owner: what comes in, what comes out, who touches it. `how` is for the technical conversation: the kind of
  component and the one decision that matters.
- `difficulty_why` names the cause. "Hard, because scanned tables are misread and nobody said how many errors are allowed"
  helps; "hard, because it is complex" does not. Judge difficulty for this team: what they have built before is easier.

## The pictures

- **Flow:** follow one case, not the whole organisation. Five to nine steps, two to four people or systems. `else` shows where
  it can go wrong and where it goes back to. A second flow is worth it only when another case is really different.
- **`today`:** only when the documents or the owner tell how the work goes now. Do not invent it; if knowing it matters, it is
  a question for the client.
- **Map:** when more than one system is involved. Two to four zones from left to right (what exists, what we build, who uses
  it), at most ten boxes. Mark what is not known yet in the box itself.
- Something else explains better, such as a sketch of the main screen, a page of the document or a chart? Make it and show it
  next to the page. A diagram that is in the document can be drawn with `extract.py --page`.

## What is hidden

The points that a quick reader of the documents would miss, each with what it could cost: money, time, a fight at
acceptance, or a second system. Usual places: a number that is missing, a law that is not named, the same thing asked for
twice in different words, text copied from another project, work without payment after the last instalment.

`do` is the next step: ask (Q1, or a question of its own), have it written into the contract, add it to the price, or test it
first. A warning without a next step leaves the owner worried and no wiser.

At most eight, worst first: the page repeats the first one at its very top. State what is known and what you conclude: "probably copied from an older document" is honest.

## Our own work, and examples of others

`ours` is what the team already has that helps here: what it does today, and what can be taken over or was learned the hard
way. It is needed as soon as the research on `internal` found something. Say in plain words what the thing is; its repository
is in the claim. If the owner may not hand it over (a licence, another client's code), that is part of the lesson.

`examples` are two to four organisations or products: what they did, what happened, and what it means for this job. Choose
them for the lesson. When nothing close was found, leave the list empty and let the research entry say what was searched.

## Terms

- Every abbreviation on the page needs an entry; the checker refuses the page otherwise. Add ordinary words that carry a
  special meaning here as well, such as "prototype" in a contract.
- `means` explains it without another technical word, in one sentence. `here` says what it is in this job.
- One name for each party on the whole page. When the documents use several ("the office", "the fund"), say once who is who
  and who signs.
- A number needs its meaning: "88 of 100 letters right" sounds good until the page says that this is 12 errors in every 100.
- Names of the team's own repositories, tools and libraries mean nothing to the client or to a new colleague. Say what the
  thing does; the name can follow.
- A term nobody needs is better taken out of the text than explained.

## Check it before showing it

Look at the page as a picture, wide and narrow, when a browser is at hand. Read it once for contradictions: does each picture
show the same path as the text, is the same person doing the checking everywhere, does something listed as unclear appear in a
drawing as if it were settled, does the recommendation still fit every requirement? These are easy to miss, because each
sentence is right on its own:

- The reasons to refuse the job are the same ones in the questions, the assumptions and the recommendation.
- Every `by` comes before the work that uses the answer. What decides the price is asked before the quote.
- The parts of a sum add up, or the text says what the rest is.
- An acceptance example does not rest on something that is still an assumption without saying so.
- An own work that is not switched on, or was tried on made-up data only, says so in `did`.

Then ask of each section: could the owner say this to the client in their own words? A simplification may leave things out,
but must not make them surer or easier than the documents do. In step 6 a cold reader tests exactly this.

## Answering the questions that follow

The owner may ask about any point, often by its number ("explain R5", "why ask Q2", "what is ETL").

1. Answer in one or two plain sentences first.
2. Give an example from this project, not from a textbook.
3. Then the technical side, as deep as they want, and why it matters for price, time or risk.
4. Say where it comes from: the page and clause for a requirement, the source for a claim. Read the original text again
   instead of answering from memory. When the documents do not say, say so.

Use a small drawing or a table when there are more than three things that relate to each other. When the same point has to be
explained twice, the page is unclear there: improve `explain` and render it again. When the answer turns up something new, it
goes into the brief as a requirement, a gap or a question, not only into the chat.
