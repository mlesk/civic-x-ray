---
name: civic-xray
description: Build and question a Civic X-ray of a town, city or county. Collects council and board minutes, agendas, budgets and zoning votes, records who decided what with a source for every fact, and produces an interactive explorer for all residents (map of what is planned across the whole town, who decides, how members voted, where the money goes and how budgets, school costs, tax rates and home prices changed over the years). Use this whenever someone asks what is being built or planned near them, who decides something locally, how their council or planning board votes, what is in the town budget, how the school or police budget is split, what happened to property taxes, or wants to read, track, summarize or analyze local government minutes, zoning cases or municipal records, even if they never say "X-ray". Also use it to make the next edition of an X-ray that is published regularly, or to ask questions of one that exists.
---

# Civic X-ray

Turn a town's public records into something a resident can explore, and that you can answer questions from. The work has four stages: **find** the records, **read** them into structured facts, **check** the facts against the text, and **build** the explorer. The explorer covers the whole town and is written for any resident who opens it, so it never centers on one person's address, even when the person asking lives there. One folder per town holds all of it, so the work can stop and resume, and a later run reads only what is new.

People will use this to decide whether to show up at a hearing or how to vote. A wrong vote attributed to a real person does harm, and a gap that looks like "nothing happened" misleads just as much. That is why every fact carries a source, quotes are matched against the document by a script, and the explorer shows what was *not* read.

`X` below means `python3 <skill folder>/scripts/xray.py`. It needs only Python; `pdftotext` or `pypdf` for PDFs.

## 0. Which case is this?

- **A question, and an X-ray folder exists:** read `dataset.json`, answer from it with record sources, and say how recent it is (`town.asOf`). No rebuild needed.
- **The next edition:** see *Editions* below.
- **A new town:** start at 1. If the person has not named the town and state, ask, and don't infer it from their time zone or an email address. Useful but optional: topics to cover in depth.

Default scope: the last 24 months of the council, the planning and zoning boards, the two latest budgets, the money history described in `platforms.md` as far back as it goes, and everything on the calendar ahead. If the person said "every", keep going back until the archive ends, newest first, so that the result is useful early.

## 1. Find the records

```
X init DIR --name "Town" --state ST --from YYYY-MM-DD --to YYYY-MM-DD
```

1. Find the official site, then the list of boards. Decisions are often spread out: council, planning board, zoning board of appeals, finance committee, school board, county, water district. Record which of them has the *final* say; residents often lobby a board that only advises.
2. Work out which records system the town uses and collect from it. **Read `references/platforms.md`** for how to recognise and reach each one. In short:
   - Legistar: `X legistar DIR CLIENT` brings meetings and roll calls as data.
   - Pages with links: `X harvest DIR URL --type minutes --body council`, once per board and type.
   - Single documents: `X add DIR --url ... --title ... --type budget`.
3. `X fetch DIR` downloads and extracts text. `X status DIR` shows the ledger.

If the network refuses a host, use whatever other access the session has (a web fetch tool, a browser), as `platforms.md` explains, before asking the person to allow it.

List documents that ought to exist but can't be found, too: `X add` them, then `X mark DIR ID missing --note "minutes not posted"`. Missing minutes are a finding.

## 2. Read into records

**Read `references/records.md` first**: it has the record format, a worked example, and the judgement calls (consent agendas, voice votes, amendments, continuances).

Read each document in `text/` and write `records/<source-id>.json`, then `X mark DIR <source-id> read`. If you took in every motion and vote but only skimmed the debate, mark it `motions` instead: the explorer then says so to the reader. Use `figures` for a document read only for its numbers. One record file per document means nothing is lost if the work stops, and reading can be split between helpers if the person wants that. Order: budgets, then council minutes newest first, then planning and zoning, then agendas for upcoming items.

- Read the document, not just search hits. Votes hide in "motion carried, Smith opposed" at the end of a paragraph.
- Write `plain` as you would explain it to a neighbor: what changes, where, for whom. Leave out motives and praise.
- Quote the sentence that proves the outcome, word for word, with its page. The checker looks for it in the text.
- When the document doesn't say, leave the field out. Never fill in a likely vote; "passed unanimously" with no roll call is `voteType: "voice"` with no named votes.
- Name officials acting in office. Leave out residents who spoke or applied for something at their own home: write "a resident" or "the homeowner". Public record is not the same as fair game.

If there are more documents than you can read now, finish the newest across all boards first, leave the rest as `fetched`, and tell the person the count. Don't sample silently.

## 3. Check

```
X validate DIR
```

Errors are contradictions: a quote not in the text, a tally that disagrees with the names, budget lines that don't add up to the stated total, a figure that its document doesn't contain. Go back to the document and correct the record; don't delete a quote to silence the check. Read the warnings: each is a gap to fix or to state.

Then reread, against the text, every decision a finding rests on and every split vote. These are what people will repeat.

Last, fill in `town.json`: `headline` (one sentence with the most useful thing found), 3 to 6 `findings` each with `refs`, `gaps` (what an honest reader should know is missing), a few `landmarks`, and `contact` if the person gave an address for corrections. Draw the town with `scripts/basemap.py` (see *Map* in `platforms.md`). Spread the findings across the town and its boards. Findings state what the record shows, not what is suspected: "voted against all four housing applications", not "is anti-housing".

## 4. Build and hand over

```
X build DIR
```

It refuses to build while there are errors. It writes `site/index.html`, the whole explorer in one file: records, font and code are inside, so it runs on any static host, opens from a disk, and asks no other site for anything. To look at it, open that file.

- **GitHub Pages:** keep each town in a repository of its own, apart from this skill, named like `x-ray-ri-barrington`. `X export DIR REPO` puts the page at the top of that folder and the records in `data/`; then, under Settings, Pages, choose the main branch and the root folder. All links inside are relative, so a project address such as `name.github.io/x-ray-ri-barrington/` works. The export leaves out `docs/` and `text/`, since those are full documents with residents' names in them. Don't add them. A Pages site is open to everyone, so creating one is the person's decision.
- **An artifact**, if you can make them: the same `index.html`. It starts private; leave sharing to the person.

The page doesn't answer free-form questions. Answer those in the chat, from `dataset.json`.

Look at the result once on a narrow and a wide screen. Before it goes to residents, check that it is fit for the public:

- No resident, applicant or homeowner is named, in titles, summaries or quotes. Shorten a quote to leave a name out. An address is enough.
- Nothing speaks to one reader ("your street") or takes a side.
- Every finding still holds today, and every date under "coming up" is still ahead.
- The page says that it was written with AI from public records and is not from the town government. The template does this; don't remove it.

Making the page public is the person's step. Then tell the person, in this order: the most useful finding, anything they can still act on and by when, how much was read out of what was found, and what is missing.

## Editions

For an X-ray that is published regularly:

0. If all you have is the town's repository, work in its `data/` folder: `X fetch data --missing` downloads the documents again so quotes and figures can be checked. Its `.gitignore` keeps them out of the repository. Scans need their text recognized again. When done, `X export data .` from the top of the repository.
1. `X status DIR` gives the latest document read per board. Keep the `editions/` folder: the build leaves a snapshot there and compares with the last one to make the "New since" list.
2. Set `asOf` and `period.to` in `town.json`. Collect and read only new documents, and fetch agendas again, since they change until the meeting. Add the new year to each money series, and check whether the source restated earlier years.
3. Update the status and next step of every open project. Delete upcoming items that have passed and add their result.
4. Rewrite `headline`, `findings` and `gaps` for this edition. Old findings read as news if they stay.
5. Validate, build and check as above. If the page is already public, an update reaches residents at once, so show the person what changed and wait for their go-ahead before you replace it. Keep the same address for every edition.

If a fact in an earlier edition was wrong, correct it and say so in `gaps`.

## Answering questions later

Answer from the records, cite them, and separate "the record shows" from your reading of it. Agreement rates and "always votes with" need the number of votes behind them; say so when it is under ten. If the dataset can't answer, name the document that would, and offer to read it.
