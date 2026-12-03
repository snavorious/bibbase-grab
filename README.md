# bibbase-grab

An ArchiveTeam-style warrior pipeline for [bibbase.org](https://bibbase.org/)
(BibBase), a free service thousands of academics worldwide embed on
their own personal/lab pages to render an auto-generated publication
list from their own `.bib` file or Zotero library. Companion seeder:
`bibbase-items`. This is a new, independent project proposal -- it has
not gone through ArchiveTeam's review process.

## Why this, why now

BibBase is embedded via a single
`<script src="https://bibbase.org/show?bib=<url of their .bib file>&...">`
tag. The academic's own page is otherwise nearly empty without that
script actually running -- confirmed live: a real example (a university
CS professor's publication page) was 3.3 KB total, essentially just the
script tag, with the real titles/authors/paper links only ever appearing
after BibBase's own JavaScript executes and injects them into the page.

ArchiveBot's own crawler (wget-lua) does not execute JavaScript, and has
no generic, built-in logic to parse URLs out of embedded JavaScript/JSON
responses -- that kind of extraction only exists in individual `*-grab`
projects' own hand-written Lua scripts (confirmed directly from
ArchiveTeam's own documentation and example scripts), not in a plain
`!a <url>` job run against an arbitrary academic's page. So a generic
recursive crawl of any one academic's own site structurally cannot
discover the real paper/slide/code links their BibBase-rendered list
actually points to -- regardless of how many individual academic sites
ArchiveBot ever crawls.

The real fix traced here doesn't require chasing down individual
academics' pages at all: BibBase itself maintains a complete, plain,
server-rendered, sitemap-indexed copy of **every** publication it has
ever processed, at `bibbase.org/network/publication/<slug>` --
confirmed live, with a real sitemap index covering roughly 8,000 child
sitemaps as of 2026-12-03 (see `bibbase-items`'s own README for the
scale estimate this implies). This pipeline reads that directly instead.

## Scope

Every publication's real bibliographic record (title, every author,
year, venue, the original BibTeX entry, and any `url`/`url_pdf`/
`url_<label>` fields the academic's own `.bib` file carried -- `pdf`,
`slides`, `code`, whatever labels the authors themselves used) plus
every real file those fields point to. No login needed for any of it.
Many of those files are already well-mirrored elsewhere (arXiv, a DOI
resolver) -- this project fetches them anyway rather than guessing which
are and aren't, but the real value is the very large number that are
self-hosted on an individual academic's own department server with no
other copy anywhere.

External links found in a publication's own title are also collected
(`outlinks` -- candidates for ArchiveTeam's **URLs** project, tracker
`urls`, IA collection `archiveteam_urls` -- not the older, unrelated
URLTeam project -- see `bibbasecore.extract_outlinks()`). ArchiveTeam's
real, official `*-grab` projects feed these into the URLs project
automatically, at archive time, via a live backfeed API
(`POST https://v1.api.tracker.archiveteam.org/backfeed/legacy/<key>`, confirmed
directly from `deviantart-grab`/`reddit-grab`/`subscene-grab`/
`bufftoon-grab`/`youtube-grab`'s own source) -- this pipeline implements
the identical mechanism (`warcutil.submit_backfeed()`, wired in via
`BIBBASE_URLS_BACKFEED_KEY`), but ships it **off by default**, because
`<key>` is a project-and-queue-specific credential only ArchiveTeam
issues once a project is actually registered, and this one isn't.

## How it works

Traced live against the real site, not guessed:

```
GET /network/publication/<slug>    one publication's complete record,
                                    as a plain, server-rendered,
                                    HTML-entity-encoded JSON blob inside
                                    <div id="hydrationData"> -- no
                                    JavaScript execution needed to read
                                    it
```

A nonexistent slug returns a real HTTP 404 -- no "always 200"
anti-pattern to work around. **A real bug this project's own development
found and fixed before ever shipping**: bibbase.org's server (a Node/
Meteor backend) sends an all-lowercase `content-type` header, unlike the
capitalized convention every other project in this family's sites
happened to use -- a naive `headers.get("Content-Type")` lookup silently
returns nothing instead of the real value, which this project's own
`http_get()` guards against from the start by always normalizing to a
canonical key, confirmed via a regression test.

Article ids are not discovered by this pipeline itself -- see
`bibbase-items`'s README for how the site's own complete, authoritative
sitemap index is used instead of chasing down individual academics'
pages one at a time.

### Before you run this: concurrency and IP visibility

Running this exposes your IP to bibbase.org, to whatever arbitrary
third-party site a given publication's `url`/`url_pdf` field points to
(everything from arXiv to a random university department server), and to
whatever tracker/rsync target you configure.

## Setup instructions

### Docker (recommended)

```
docker build -t bibbase-grab .
docker run bibbase-grab --concurrent 2 YOURNICKHERE
```

### Without Docker

```
pip install -r requirements.txt
python3 -c "import sysconfig,shutil; p=sysconfig.get_paths()['purelib']; \
  shutil.copy('_py310_compat.py', p); \
  open(p+'/_py310_compat.pth','w').write('import _py310_compat')"
run-pipeline --concurrent 2 pipeline.py YOURNICKHERE
```

### Optional: live outlinks submission to ArchiveTeam's URLs project

Unset by default -- outlinks stay sidecar/WARC-only. If this project is
ever registered with ArchiveTeam and issued its own backfeed key for the
URLs project's queue (see "Scope" above for what that key actually is and
why a real one can't be hardcoded here), set it to turn on live,
per-batch submission:

```
export BIBBASE_URLS_BACKFEED_KEY="urls-the-real-key-archiveteam-issued-this-project"
```

Never set this to another project's real key (e.g. deviantart-grab's own,
visible in its public source) -- that submits this project's discovered
outlinks into a live production queue under someone else's project
identity, without authorization.

## Tests

```
pip install warcio zstandard
python3 tests/test_core.py tests/test_pipeline.py
```

Fully offline (mocked HTML responses, stubbed seesaw).

## Other problems

* **Most publication records have no file at all** -- a real,
  confirmed-live, non-error outcome this pipeline records plainly
  (`archived_metadata_only_no_file`) rather than treating as a failure.
  Many academics only use BibBase for the bibliographic list, not every
  entry has an attached `url_pdf`.
* **Scale.** Given the sitemap's own size, this corpus is almost
  certainly in the millions of publication records -- by a wide margin
  the largest in this warrior family. Not every file fetched will be
  genuinely unique (arXiv/DOI links are already well-archived elsewhere);
  this project does not attempt to distinguish those from self-hosted
  files and skip them, since doing so reliably would need a maintained
  allowlist of "already well-archived" domains, itself a form of guessing
  this project's own "never guess, only record what's real" convention
  avoids.
* **No real tracker, channel, or project id.** `bibbase-items`'s output
  is a seed file an ArchiveTeam admin (or any volunteer running their own
  tracker) would need to load into a real tracker queue.

## License

MIT.
