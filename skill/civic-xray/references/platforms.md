# Finding and reaching the records

Contents: recognise the system · per system · when access is refused · scans · budgets · police, fire and obituaries · zoning · where things are

Many of these are scripted. Look in `recipes.md` for a step before collecting by hand.

## Recognise the system

Open the town's "Agendas & Minutes" page and look at where the links go.

| Address contains | System |
|---|---|
| `*.legistar.com` | Legistar |
| `/AgendaCenter` | CivicPlus |
| `*.civicclerk.com` | CivicClerk |
| `*.primegov.com` | PrimeGov |
| `*.granicus.com/ViewPublisher.php` | Granicus |
| `*.escribemeetings.com` | eSCRIBE |
| `clerkshq.com`, `clerkbase.com` | ClerkBase, common in New England |
| `opengov.sos.ri.gov` | Rhode Island's statewide open meetings site |
| `boarddocs.com` | BoardDocs, common for school boards |
| `*.municodemeetings.com`, `novusagenda`, `iqm2` | others, usually plain links |
| none of these | the town's own pages, often a folder of PDFs per year |

A town can use two at once, and often switched systems a few years ago. Check whether older years live elsewhere.

## Per system

**Legistar.** `X legistar DIR CLIENT`, where CLIENT is the first part of the address (`CLIENT.legistar.com`). The API is `https://webapi.legistar.com/v1/{client}/events`, `/events/{id}/eventitems`, `/eventitems/{id}/votes`, `/matters`. It returns at most 1,000 rows a query, and the script pages through. Some towns require a token ("unauthorized"); then read the PDFs instead. Many small towns publish meetings here but never enter roll calls, so if `votes` come back empty, read the minutes that the script added to the ledger. Imported topics and kinds are keyword guesses: correct those on anything that matters, and add `plain`.

**CivicPlus.** `https://site/AgendaCenter` lists the boards. Links look like `/AgendaCenter/ViewFile/Minutes/_05042020-381`, with the date in the name. The page may show only the current year and load others on demand; `harvest` what it shows, then open the other years in a browser. Budgets are usually under `/DocumentCenter`.

**CivicClerk.** Older portals are at `TOWN.civicclerk.com/web/home.aspx`; newer ones are JavaScript apps. If `harvest` finds nothing, open the portal in a browser and watch its network requests for the JSON event list.

**PrimeGov.** JSON lists at `https://TOWN.primegov.com/api/v2/PublicPortal/ListUpcomingMeetings` and `.../ListArchivedMeetings?year=2025`. If one answers 404, look at the portal's own requests in a browser, since paths change between versions.

**Granicus.** `ViewPublisher.php?view_id=N` is one long table: `harvest` works. Try neighbouring `view_id` numbers for other boards.

**eSCRIBE, BoardDocs.** Both build pages with JavaScript. Use a browser and save each document's address with `X add --url`.

**ClerkBase.** `https://clerkshq.com/TOWN-ST` is a tree of folders. Minutes are often whole web pages under `/Content/TOWN-ST/...htm`, so the text is clean and needs no PDF step. Page numbers don't exist there; cite the quote alone.

**Rhode Island.** Every public body must post notices and minutes with the Secretary of State at `opengov.sos.ri.gov` (one meeting: `/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID=N`; its files: `/Common/DownloadMeetingFiles?FilePath=...`), so boards missing from the town's site are usually there. Postings filed as an "annual calendar" or "cancelled" look like meetings but aren't. Other states may have a similar site: search before giving up on a small board.

**Plain pages.** `harvest` each year's page. If names carry no date, `X status` still lists them; set `date` in `sources.json` as you read.

## When access is refused

1. Try the address with the session's web fetch tool, if it has one. Such tools often return a *summary* made by another model, not the text. Ask for verbatim passages, but mark the source `summarized`, since its quotes can't be checked.
2. Try a browser the session can drive: page text from a browser is verbatim. Save it to a file and `X add --file`, or download the PDF.
3. Ask the person to allow the exact hosts, in one request that lists all of them: the town's site and the records system.
4. Last, ask the person to download the files, and `X add --file` each.

Keep to public pages, one request at a time, with the default delay. Don't work around a login, a captcha or a block. Clerks are few and helpful: suggest a records request or a short email where minutes are not posted.

## Scans

Scans are read with `tesseract` when they are downloaded, if it is installed (`X ocr DIR` does the ones that waited). `needs-ocr` means that it is not installed or found no text. If the session can look at images, render pages (`pdftoppm -r 150 -png`) and read them; or use `ocrmypdf` or `tesseract`. Write the text to `text/<source-id>.txt` with `=== page N ===` marks, then mark the source `read`, or `figures` if you took only its tables. Names and numbers in OCR text need a second look.

## Budgets

Look for the adopted budget book, the annual audit (ACFR or CAFR) and the tax rate resolution. Take totals from the summary schedule, for all funds or for the general fund, and say which. Proposed, adopted and actual are different things and each line carries its `stage`. Transfers between funds count money twice: use the net total when the document has one.

## Money over the years

Residents ask how the budget, the tax rate and their bill have changed. The town's own site seldom goes back far, but these do:

- **Adopted budgets:** minutes of the meeting that adopted each one (a town meeting in New England, the council elsewhere) often print the whole table, 20 or more years back. The printed total catches misread digits: if the lines don't add up to it, look at the page image. When they still don't, say so on the point.
- **Annual financial report:** its statistical section near the end holds ten years of tax rates, assessed values, staff, tax bills sent and income. Two reports ten years apart give twenty years.
- **State finance or revenue department:** tax rates and tax levy by class of property for every town, by year.
- **State education department:** spending per student, counted the same way for every district. Prefer it to dividing a budget by enrollment, which leaves out grants.
- **Home sales:** the state Realtors' association often posts median price and number of sales by town and year. Take each year from its own report.
- **Household and family income:** Census survey tables, or the state labor department's copy of them. The Census API needs a key. Check whether a figure is for families or households; annual reports mix them up.

Watch for these: a fiscal year named for its first or its last calendar year, a "tax roll year" one behind the fiscal year, a department split in two partway (join them to keep the line comparable), and property values being reset. For a typical tax bill, divide the levy on homes by the number of homes billed, call it an estimate, and give the method. Say on the page that figures are not adjusted for inflation unless you adjusted them.

## Police, fire and obituaries

- **Annual town report** (New England): the police and fire chiefs each print a table of calls by type, and the town clerk prints the number of deaths. Often 20 years are online.
- **Annual financial report:** the page "Operating indicators by function" has ten years of arrests, service calls, accidents and ambulance responses.
- **Weekly police logs:** look under the police department's pages. Count them by type with a script; `samples/lexington-ma/data/recipe/police-log.py` in the skill's repository is a working example.
- **Obituaries:** the local funeral homes' own sites and the town's newspaper. Collection sites such as Legacy help to find names, but the notice itself decides whether the person lived in the town.

See *Police, fire and obituaries* in `records.md` for what may be shown.

## Zoning

Applications travel: application, staff report, planning board (often advisory), council or zoning board (final), sometimes appeal. The same project appears in several boards' minutes under a case number, an address or an applicant; use one project id for all of them. Also collect the comprehensive plan, the capital improvement plan (roads, pipes, schools for the next 5 years) and any public hearing notices: together these answer "what is planned near me" better than votes do.

## Map

`scripts/basemap.py DIR --bbox W,S,E,N --release R` draws the town outline, water and roads from Overture Maps, and `--find "12 Main Street"` looks up address points. The data is at `overturemaps-us-west-2.s3.amazonaws.com`; the current release name is in the Overture documentation. The page shows the credit that the license asks for.

Prefer these address points. The U.S. Census geocoder (`geocoding.geo.census.gov`, free, no key) estimates a position along the street and can be more than 500 m off on a long road. For a park or a school, use its own mapped position. If you only know the street, place the pin on it and set `approx: true`. If you know neither, leave it out: it stays in the list without a pin. A guessed pin tells people the wrong thing about their own block.
