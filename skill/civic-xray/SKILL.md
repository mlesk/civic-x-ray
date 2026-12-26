---
name: civic-xray
description: Build and question a Civic X-ray of a town, city or county. Collects council and board minutes, agendas, budgets and zoning votes, records who decided what with a source for every fact, and produces an interactive explorer for all residents (map of what is planned across the whole town, who decides, how members voted, where the money goes and how budgets, school costs, tax rates and home prices changed over the years). Use this whenever someone asks what is being built or planned near them, who decides something locally, how their council or planning board votes, what is in the town budget, how the school or police budget is split, what happened to property taxes, or wants to read, track, summarize or analyze local government minutes, zoning cases or municipal records, even if they never say "X-ray". Also use it to make the next edition of an X-ray that is published regularly, or to ask questions of one that exists, or to do this for every city and town of a state, compare towns with the state average, or make a page where people find their town by name or ZIP code.
---

# Civic X-ray

Turn a town's public records into something a resident can explore, and that you can answer questions from. The work has four stages: **find** the records, **read** them into structured facts, **check** the facts against the text, and **build** the explorer. The explorer covers the whole town and is written for any resident who opens it, so it never centers on one person's address, even when the person asking lives there. One folder per town holds all of it, so the work can stop and resume, and a later run reads only what is new.

People will use this to decide whether to show up at a hearing or how to vote. A wrong vote attributed to a real person does harm, and a gap that looks like "nothing happened" misleads just as much. That is why every fact carries a source, quotes are matched against the document by a script, and the explorer shows what was *not* read.

`X` below means `python3 <skill folder>/scripts/xray.py`. It needs only Python; `pdftotext` or `pypdf` for PDFs, `tesseract` for scans.

**Scripts collect, you read.** Finding new documents, state money tables, downloads, scans and checks are the same every time, so a town keeps them as *steps* in `recipe.json` and `X refresh` runs them. Spend your tokens on what needs judgement: what a vote was about, who it affects, what it means. Don't write a throwaway script for something a step does, and when you do write one that would be needed again, save it as a step.

## 0. Which case is this?

- **A question, and an X-ray folder exists:** read `dataset.json`, answer from it with record sources, and say how recent it is (`town.asOf`). No rebuild needed.
- **The next edition:** see *Editions* below.
- **A state, a county or a group of towns to compare:** read `references/states.md`. It lists every city and town, runs the stages below for each, and adds a state page and comparisons with the average.
- **A new town:** start at 1. If the person has not named the town and state, ask, and don't infer it from their time zone or an email address. Useful but optional: topics to cover in depth.

Default scope: the last 24 months of the council, the planning and zoning boards, the two latest budgets, the money history described in `platforms.md` as far back as it goes, and everything on the calendar ahead. If the person said "every", keep going back until the archive ends, newest first, so that the result is useful early.

## 1. Find the records

```
X init DIR --name "Town" --state ST --from YYYY-MM-DD --to YYYY-MM-DD
```

Then let the scripts take what they can:

```
X recipe DIR --site https://www.town.gov [--school "District name"]
X refresh DIR
```

`recipe` writes `recipe.json`: ready-made money steps for the state if `references/recipes/` has them, and the minutes if it recognises the town's document system. Correct its list of boards and their ids before the refresh. **Read `references/recipes.md`** for the kinds of step, and what to do when one fails. What no step covers, collect as follows, and turn it into a step if the next edition will need it again.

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

- For minutes, start with `X digest DIR ID ...`. It prints every passage with a motion, vote or decision and its page, at under half the length; on 445 quotes from three towns it left out one. Open the full text in `text/` when a passage needs its context, and for split votes and anything a finding will rest on. Mark a document read this way `motions`, not `read`.
- `X find DIR REGEX` looks through all documents and prints the passages with their page. Use it to follow one project or to find the page of a quote.
- Read the document, not just search hits. Votes hide in "motion carried, Smith opposed" at the end of a paragraph.
- Write `plain` as you would explain it to a neighbor: what changes, where, for whom. Leave out motives and praise.
- Quote the sentence that proves the outcome, word for word, with its page. The checker looks for it in the text.
- When the document doesn't say, leave the field out. Never fill in a likely vote; "passed unanimously" with no roll call is `voteType: "voice"` with no named votes.
- Police and fire records become counts, never cases, and an obituary becomes a name, a date and a link. *Police, fire and obituaries* in `records.md` has the rules.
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

The tabs are Overview, What is planned, Votes, Money, Property, Who decides and Sources. The `gaps` appear on Sources under "Information Qualifications". Each record and section has an address of its own, such as `#plans/p-belton` or `#money:schools`, so you can link to one. The page has a light and a dark setting: look at both when you check a build.

The page doesn't answer free-form questions. Answer those in the chat, from `dataset.json`.

Look at the result once on a narrow and a wide screen. Before it goes to residents, check that it is fit for the public:

- No resident, applicant or homeowner is named, in titles, summaries or quotes. Shorten a quote to leave a name out. An address is enough.
- Nothing speaks to one reader ("your street") or takes a side.
- Every finding still holds today, and every date under "coming up" is still ahead.
- The page says that it was written with AI from public records and is not from the town government. The template does this; don't remove it.

Making the page public is the person's step. Then tell the person, in this order: the most useful finding, anything they can still act on and by when, how much was read out of what was found, and what is missing.

## 5. Review how it was made

Do this at the end of every new town, and of any edition where a step broke. It is part of the job, not an extra: it is what makes the next run cheaper and the next town easier.

```
X review DIR
```

It lists what was collected by hand, groups that look like a step, figures no step feeds, and steps that broke. For each line decide, and do it now while you still know how the source works:

- **The same job again next edition:** add a step to `recipe.json`, or write `recipe/<id>.py` for this town. Run `X refresh DIR --only ID --baseline` to confirm that it gives what is already in the records.
- **Useful to other towns** (a document system, a state table): move it into `scripts/collectors.py` or `references/recipes/<state>.json`, with a test in the skill's repository if you have it.
- **Needs reading or happens once:** leave it by hand.

Tell the person in two or three sentences what is scripted now, what still needs reading and about how many tokens (`refresh` prints that), and what you left by hand.

## Editions

For an X-ray that is published regularly:

0. If all you have is the town's repository, work in its `data/` folder. `X refresh data` downloads the documents again, so quotes and figures can be checked. Its `.gitignore` keeps them out of the repository. When done, `X export data .` from the top of the repository.
1. `X refresh DIR`. It sets the dates of the edition, runs every step, adds new years to the money series, reports years the source restated, downloads new documents, reads scans, and looks again at project pages and coming agendas. Then it prints what is left for you: documents to READ, PAGEs that changed and how, items that have PASSED, explanations with figures in them to check.
2. **If it prints REBUILD, do that first, without asking.** The step already tried again as if it were its first run and the source has really changed. `repair/<id>.md` has what it was for, what it got, and what good output looks like. Find where the information is now, fix `recipe.json` or write `recipe/<id>.py`, and run `X refresh DIR --only <id>` until it passes. The last good data stays in place meanwhile. If the cause would hit other towns too, fix the skill's collector instead of the town's. BLOCKED means that a person has to allow an address: ask for it, and go on with the rest. LATER means that the site did not answer: try once more before you build.
3. Read the documents listed, and nothing else. Update the status and next step of every open project. Replace items that have passed with their result.
4. Rewrite `headline`, `findings` and `gaps` for this edition. Old findings read as news if they stay.
5. Validate, build and check as above. If the town belongs to a state X-ray, it has a `compare.json` with the averages; run `state-build` there afterwards so that both agree. Keep the `editions/` folder: the build compares with the last one to make the "New since" list. If the page is already public, an update reaches residents at once, so show the person what changed and wait for their go-ahead before you replace it. Keep the same address for every edition.

An X-ray made before recipes existed has no `recipe.json`: run `X recipe`, add its sources as steps, then `X refresh DIR --baseline`. That learns what is there, changes no record, and says what it would have added.

If a fact in an earlier edition was wrong, correct it and say so in `gaps`.

## Answering questions later

Answer from the records, cite them, and separate "the record shows" from your reading of it. Agreement rates and "always votes with" need the number of votes behind them; say so when it is under ten. If the dataset can't answer, name the document that would, and offer to read it.
