# A whole state

Contents: What it makes · Before you start · 1 List · 2 Collect · 3 Read · 4 Combine · 5 Publish · Next edition · When the averages mislead

## What it makes

- `state.json`: every city and town, with residents, ZIP codes, official site and how far it is.
- `towns/<id>/`: one ordinary X-ray folder per town. Everything in SKILL.md works on it.
- `site/index.html`: the state page. Search by name or ZIP code, all towns side by side, one figure at a time with its trend, projects and hearings of all towns together.
- `site/towns/<id>/index.html`: a page per town. Its Overview has "How ... compares", and the charts for tax, home prices, schools and spending carry the average.

It also works for a few chosen towns: a county, a school region, or a made-up group for a test.

## Before you start

A state is hundreds of runs. The scripts cost no tokens, reading does. Do three to five towns of different size first, all the way to the end. Then tell the person: how many towns there are, how long a town took, and how many tokens its unread documents hold (`state-run` prints it), times the number of towns. Let them choose between **figures for every town, minutes for some** and **everything**. Don't start on reading a whole state without that answer.

## 1. List

```
X state-init DIR --state MA
X state-init DIR --towns "Lexington, MA; Boxborough, MA; Barrington, RI" --name "Sample State" --sample "Why this is not a real state."
```

The list is every active government in the Census Bureau's population file: cities, towns, villages, boroughs, townships. Compare the count with the state's own (351 in Massachusetts, 39 in Rhode Island, 564 in New Jersey come out right). In some states a village lies inside a town, or a township has little say: `--kinds city,town` keeps only some. Where places overlap, their residents are counted twice in a sum.

Then fill in what a script can't know, in each town's entry:

- `site`: known for places on the public .gov list. Look up the rest, from the state's own directory if it has one. Without it a town gets no minutes.
- `school`: the district's name if it differs from the town's, such as a regional one.

`--sample` marks a group that is not a real state. Every page then says so, and calls the average a "sample average".

## 2. Collect

```
X state-run DIR --limit 5      then without the limit
X state-run DIR --only ID
X state-status DIR
X state-add DIR ID FOLDER [--url ADDRESS]
```

`state-run` starts each town, writes its recipe, runs the steps and builds the page. It saves after every town, so stop and start it as you like; a town that is done is passed over. One town failing doesn't stop the others. The same step failing in every town does: fix that once, in the skill's collector or `recipes/<state>.json`, and go on with `--again`. For a single town with REBUILD, follow its `repair/` note as usual. The output of each run is in the town's `run.log`.

If the state has no `recipes/<state>.json` yet, write that first. It is what makes the towns comparable: the same table for all of them.

`state-add` takes a town whose X-ray exists already, from its workspace or its repository. With `--url` the state page links to that address and no copy is made.

## 3. Read

Town by town as in SKILL.md, stages 2 and 3, largest towns first unless the person says otherwise. A town without decisions still has a page with its figures, and counts in the averages. Work in batches and run `state-build` after each, so there is always a finished state.

## 4. Combine

```
X state-build DIR [--local]
```

Facts come from the towns' built pages, so only what has passed the checks counts. What is compared is in `references/comparisons.json`; add your own under `metrics` in `state.json` in the same form. The rules:

- One year for all towns: the newest that at least four in five of them have.
- Every town counts once, whatever its size. The page also gives the middle value when there are more than four.
- Totals of large and small towns are never compared. They are divided by residents first (`per`).
- Fewer than three towns with a figure: no average.
- Projects, votes and police counts are added up or left out, not averaged. Records don't reach equally far in every town.

Then write in `state.json`: `headline`, three to six `findings` with `text`, `gaps`, and

- `notes`, by the id of a comparison: every difference in how towns or states count it, and every figure that is an estimate. It appears with that comparison on all pages.
- `leaveOut`, by id: a sentence on why it is not compared. For an id in `comparisons.json` this also removes it.

`state-build` prints figures far from the average. Look at each: it is a real difference, a wrong unit, or another definition.

`--local` links to the pages built here, also for towns published elsewhere. Use it to look at the result before publishing.

## 5. Publish

```
X state-export DIR REPO
```

The state page is at the top, the towns under `towns/`, the lists and records under `data/`. A town with a `url` gets its new page in its own folder instead; that repository has to be published too. Set `url` in `state.json` to the address of the state page, for the link back. A town page is about half a megabyte, and a GitHub Pages site may hold 1 GB, which is enough for any state's towns.

If town pages are public already, show the person the result before you replace them.

## Next edition

In the repository's `data/` folder: set `asOf` in `state.json` to today, `X state-run data`, read what is new, `X state-export data .` from the top. Rewrite the headline and findings.

## When the averages mislead

- **Two states in one group:** definitions differ. Check spending per student, assessed values (reset every year or every few years), and whether school health insurance is in the school budget.
- **Adopted against actual:** a budget and a report of spending are not the same thing. Say which is which in `notes`.
- **Regional services:** a town that pays into a regional school district or dispatch center has that cost somewhere else.
- **Few towns:** each one is a large part of the average it is held against. Say how many there are.
