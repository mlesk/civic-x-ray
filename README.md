# civic-x-ray

A Claude skill that turns a town's public records into a website residents can explore: what is planned and where, who decides it, how members voted, where the money goes, and how budgets, taxes and home prices have changed.

It finds the minutes, agendas, budgets and zoning cases, records each fact with its source, checks quotes and figures against the documents, and builds one HTML file that runs on any static host.

## What is here

| Folder | What it holds |
| --- | --- |
| `skill/civic-xray/` | The skill: instructions in `SKILL.md`, reference notes, the page template and the Python scripts |
| `tests/` | What must happen when a source changes under a script. `python3 -m unittest discover tests` |
| `sample-town/` | A finished run for Alder Falls, a made-up town. Open `sample-town/site/index.html` to see the result |
| `samples/lexington-ma/` | A finished run for a real town, Lexington, Massachusetts: [see the page](https://mlesk.github.io/civic-x-ray/samples/lexington-ma/) |
| `samples/three-towns/` | Lexington, Boxborough and Barrington treated as one made-up state, to show how a state page and the comparisons work: [see the page](https://mlesk.github.io/civic-x-ray/samples/three-towns/) |

Apart from the Lexington sample, results for real towns live in repositories of their own, such as `x-ray-ri-barrington`. The sample is a snapshot from December 2026 and is not kept up to date.

## Install the skill

For Claude Code, copy the folder into your skills:

```
cp -r skill/civic-xray ~/.claude/skills/
```

For the Claude apps, zip `skill/civic-xray` and upload it where you manage your skills.

## Make a site for a town

Ask Claude: "Make a Civic X-ray of Milltown, Ohio." The skill does the research and builds the page. To put the result in a repository:

```
python3 skill/civic-xray/scripts/xray.py export WORK_FOLDER ../x-ray-oh-milltown
```

The export holds the page and the structured records. It leaves out the downloaded documents, because minutes contain the names and addresses of residents who only spoke at a meeting.

## Do a whole state

Ask Claude: "Run the Civic X-ray for every town in Massachusetts." The skill lists all cities and towns, runs the collection for each, and builds a state page where residents find their town by name or ZIP code. Every town page then shows how the town compares with the state average. All data goes into one SQLite database, `xray.db`, with the date it was collected. The pages show the latest, and `state-build --as-of DATE` shows any earlier day.

```
python3 skill/civic-xray/scripts/xray.py state-init STATE_FOLDER --state MA
python3 skill/civic-xray/scripts/xray.py state-run STATE_FOLDER --limit 5
python3 skill/civic-xray/scripts/xray.py state-build STATE_FOLDER
```

The scripts bring in the figures for each town. Reading every town's minutes takes Claude far longer, so try a few towns first. `skill/civic-xray/references/states.md` has the details.

## Make the next edition

Each town keeps a `recipe.json`: the steps a script can repeat, such as finding new minutes and adding the latest tax rate.

```
python3 skill/civic-xray/scripts/xray.py refresh data
```

This runs the steps, checks what comes back, and lists what is left for Claude to read. When a town or state changes its website, a step first runs again as if for the first time. If that isn't enough, it leaves the last good figures in place and writes a note from which Claude rebuilds it.

## Needs

Python 3 and no extra packages. `pdftotext` or `pypdf` reads PDFs, and `tesseract` reads scans.

The page uses the Public Sans and Source Serif 4 fonts, under the license in `skill/civic-xray/assets/OFL.txt`.
