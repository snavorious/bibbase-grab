# Submission notes: bibbase-grab

## 0. Why this, why now

Found while looking for other sites structurally similar to this warrior
family's kci-grab/scienceon-grab siblings, starting from a real example
of a university research lab's own publication page
(mtg.upf.edu/biblio) that ArchiveBot had already successfully archived.
That specific site turned out to be plainly crawlable (a Drupal site
using the old "biblio" module, with real `<a href>` links straight to
PDFs) -- but looking at what "similar" institutional/academic publication
listings exist more broadly surfaced BibBase: a free, enormously widely
used service (thousands of individual academics across countless
universities embed it on their own personal pages) that is structurally
the opposite of MTG's plain-HTML case.

A BibBase-embedding academic's own page is nearly empty without
JavaScript (confirmed live: a real example was 3.3 KB total, essentially
just a `<script src="https://bibbase.org/show?bib=...">` tag) -- the
real titles, authors, and paper/slide/code links only exist after that
script executes and injects them into the page. ArchiveBot's crawler
(wget-lua) does not execute JavaScript and has no generic, built-in logic
to extract URLs from embedded JavaScript/JSON responses (confirmed
directly from ArchiveTeam's own wiki/example Lua scripts: that kind of
extraction only exists in individual `*-grab` projects' own hand-written
Lua, not in a plain `!a <url>` job). So no amount of crawling individual
academics' own pages, however many, would ever surface the real files.

## 1. The much better fix: BibBase's own complete database, not individual academics' pages

Rather than trying to discover which of the enormous number of academic
personal pages across the web use BibBase, this project goes straight to
BibBase's own `bibbase.org/network/publication/<slug>` pages -- a
complete, plain, server-rendered copy of every publication BibBase has
ever processed from anyone's `.bib` file or Zotero library, confirmed
live to be fully sitemap-indexed (`bibbase.org/sitemap-index.xml.gz`,
explicitly `Allow`-ed in `robots.txt` even though most crawlers including
GPTBot are `Disallow`-ed elsewhere). See `bibbase-items`'s own README for
the full scale estimate this sitemap implies (likely millions of
publications, the largest corpus in this warrior family by a wide
margin).

Two repositories, the same two-stage shape every project in this warrior
family uses:

* `bibbase-items` (seeder): walks the real, complete sitemap index (an
  index of ~8,070 child sitemaps, confirmed live) and emits every real
  publication slug it lists.
* `bibbase-grab` (this repo): consumes `publication:<slug>` items and
  archives each publication's complete bibliographic record plus every
  real file (`url`/`url_pdf`/`url_<label>`) its own record reports.

## 2. A real bug found and fixed before ever shipping

Live-testing against the real site, `archive_publication()` initially
returned `unparseable` for a publication confirmed (by hand, via direct
curl) to have a perfectly good record. Root cause: bibbase.org's server
(a Node/Meteor backend) sends an all-lowercase `content-type` HTTP
header, unlike the capitalized convention every other project in this
family's sites happened to use -- `dict(resp.headers)` preserves
whatever case the server actually sent, so a plain
`headers.get("Content-Type")` lookup silently returned nothing instead
of the real value, which this module's own `is "html" in ctype` check
then failed, leaving `text` as `None`. Fixed in `http_get()` by always
pinning a canonically-cased `Content-Type` key from the original,
properly case-insensitive `email.message.Message` object before it ever
gets converted to a plain dict -- confirmed fixed via a live re-run, and
covered by a dedicated regression test
(`test_archive_publication_lowercase_content_type_header`).

## 3. Test status

```
$ python3 tests/test_core.py      # 9 test functions, all pass
$ python3 tests/test_pipeline.py  # 8 test functions, all pass
```

(`bibbase-items` has its own `tests/test_items.py`, 4 test functions, all
pass.) All three suites are fully offline (mocked HTML responses, stubbed
seesaw) and pass on a fresh clone.

**Live-verified against the real site, not just unit-tested**:
`bibbasecore.archive_publication()` was run directly against several
real publications during development --
`mondal-panigrahi-kaba-rajeswar-ravanbakhsh-...` (a real 2023 NeurIPS
paper with a real `url_pdf` field, successfully fetched) and
`abbs-lindustrielithiquedejerfelahmar-0` (a real archaeology publication
confirmed to have no `url`/`url_pdf` field at all, a real non-error
outcome). A nonexistent slug correctly returned `not_found` via a real
HTTP 404. `bibbase_items.py`'s own discovery functions were run directly
against the live sitemap, confirming the ~8,070-child-sitemap structure
and the wide (2 to 4,719 urls) per-child size variance cited above.

**The actual, unmodified ArchiveTeam Warrior appliance (`run-warrior3`)
was run against this project, live, end to end** -- the same standard
this warrior family's other projects' SUBMISSION.md documents, reusing
the exact same mock-tracker/real-rsync-daemon harness. Only those
AT-infrastructure endpoints were mocked; the live bibbase.org site (and
whatever third-party site a given publication's own file url pointed at)
was left completely untouched. Three separate runs:

* `publication:mondal-panigrahi-kaba-rajeswar-ravanbakhsh-...` --
  registered, archived (real pdf-labeled file fetched from the url the
  publication's own record reported), uploaded a valid WARC via the real
  rsync daemon under the correct naming convention, got a tracker `done`
  confirmation.
* `publication:abbs-lindustrielithiquedejerfelahmar-0` -- same full
  cycle, correctly recorded as `archived_metadata_only_no_file`
  (`files: []`) since this real publication has no linked file, counted
  as archived (its real bibliographic record was captured) rather than a
  failure.
* `publication:doesnotexist999xyz` (nonexistent) -- correctly raised
  "all 1 sub-item(s) failed; first error: not found / deleted", which
  seesaw correctly treated as a failed item to retry/requeue, never a
  silent false success.

All WARCs confirmed via `warcio`'s own `ArchiveIterator` to carry proper
response/request record shapes. The manifest's own `archiver` field
correctly reads `bibbase-grab/0.1 (warcio/1.8.2)` from the very first run
(no copied-template residue -- the bug this family's piapro-grab/
tianya-grab/newsmth-grab/ogauploader-grab validation rounds found and
fixed in themselves, checked for here from the start).

## 4. Still open

* **No real tracker, channel, or project id.** `bibbase-items`'s output
  is a seed file an ArchiveTeam admin (or any volunteer running their own
  tracker) would need to load into a real tracker queue.
* **Scale.** Likely millions of publications -- this project's job was to
  make the pipeline correct and ready, not to run the full corpus alone.
* **Not every fetched file is genuinely unique.** Some `url`/`url_pdf`
  fields point to already well-archived sites (arXiv, DOI resolvers).
  This project fetches them anyway rather than maintaining an "already
  archived elsewhere" allowlist, which would itself be a form of guessing
  this project's "never guess, only record what's real" convention
  avoids -- see README's "Other problems" for the full reasoning.
