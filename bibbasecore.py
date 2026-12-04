"""bibbasecore.py - archives one BibBase (bibbase.org) publication record,
and whatever paper/slides/code files its own entry links to, via plain
unauthenticated HTTP requests -- no browser, no login, no session needed.

Why this, why now: BibBase is a free service thousands of academics
embed on their own personal/lab pages via a single
`<script src="https://bibbase.org/show?bib=<their .bib file>&...">` tag
to render an auto-generated publication list. The academic's own page is
otherwise nearly empty without that script actually running (confirmed
live: a real example was 3.3 KB total, essentially just the script tag) --
ArchiveBot's own crawler (wget-lua) does not execute JavaScript and has
no generic, built-in logic to parse URLs out of embedded JavaScript/JSON
blobs (that kind of extraction only exists in individual `*-grab`
projects' own hand-written Lua scripts, not in a plain `!a <url>` job).
So a generic recursive crawl of an individual academic's own page
structurally cannot discover the real paper URLs their BibBase-rendered
list actually links to.

The much better fix traced here: BibBase itself maintains a complete,
plain, server-rendered, sitemap-indexed copy of every publication it has
ever processed, at `bibbase.org/network/publication/<slug>` -- no need
to chase down individual academics' own pages or raw `.bib` files one at
a time at all. Confirmed live:

  GET /sitemap-index.xml.gz                a real sitemap index (~8,070
                                            child sitemaps as of
                                            2026-12-03), explicitly
                                            `Allow`-ed in robots.txt even
                                            though most crawlers
                                            (including GPTBot) are
                                            `Disallow`-ed elsewhere on
                                            this site
  GET /network/publication/<slug>          one publication's full
                                            record -- real, standard
                                            bibliographic metadata
                                            (title, every author, year,
                                            venue, the original BibTeX
                                            entry, and any `url`/
                                            `url_pdf`/`url_<label>`
                                            fields the academic's own
                                            `.bib` file carried) embedded
                                            as a plain, server-rendered,
                                            HTML-entity-encoded JSON
                                            blob inside
                                            `<div id="hydrationData">`
                                            -- no JavaScript execution
                                            needed to read it, confirmed
                                            live by parsing it directly.
                                            A nonexistent slug returns a
                                            real HTTP 404, no "always
                                            200" anti-pattern to work
                                            around.

Whatever `url`/`url_pdf`/`url_<label>` values a publication's own record
carries point anywhere on the open web -- sometimes an already
well-mirrored site (arXiv, a DOI resolver), but very often a paper or
slide deck self-hosted on the academic's own department server with no
other copy anywhere. This module fetches every one found, records what
actually came back, and never guesses at content a record doesn't
report.
"""
import html
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import warcutil

BASE = "https://bibbase.org"
_OUTLINK_RE = re.compile(r'https?://[^\s<>"\')\]]+')
UA = ("Mozilla/5.0 (compatible; bibbase-grab/1.0; "
     "+https://github.com/snavorious/bibbase-grab)")

PUBLICATION_URL_FMT = BASE + "/network/publication/%s"
HYDRATION_MARKER = 'id="hydrationData">'


import ipaddress as _ipaddress
import socket as _socket


def _is_reserved_ip(ip_str):
    try:
        addr = _ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if getattr(addr, "ipv4_mapped", None):
        addr = addr.ipv4_mapped
    return (addr.is_private or addr.is_loopback or addr.is_link_local
            or addr.is_multicast or addr.is_reserved or addr.is_unspecified)


def _check_public_url(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Unsupported URL scheme or host: %r" % url)
    host = parsed.hostname
    if host.lower() in ("localhost", "localhost.localdomain") or host.lower().endswith(".local"):
        raise ValueError("Blocked reserved host: %s" % host)
    try:
        _ipaddress.ip_address(host)
        if _is_reserved_ip(host):
            raise ValueError("Blocked reserved IP: %s" % host)
        return
    except ValueError as exc:
        if "Blocked reserved" in str(exc):
            raise
    try:
        for res in _socket.getaddrinfo(host, None):
            ip = res[4][0]
            if _is_reserved_ip(ip):
                raise ValueError("Blocked reserved IP %s for %s" % (ip, host))
    except _socket.gaierror:
        pass


def http_get(url, headers=None, retries=4, timeout=60, backoff=3.0):
    """GET returning (status, body_bytes, headers_dict, text). Never
    raises on a plain HTTP error status -- only on a genuine network
    failure after retries."""
    hdrs = {"User-Agent": UA, "Accept": "*/*"}
    if headers:
        hdrs.update(headers)
    parsed = urllib.parse.urlsplit(url)
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    request_line = "GET %s HTTP/1.1" % path
    request_headers = ([("Host", parsed.netloc)] + list(hdrs.items())
                       + [("Accept-Encoding", "identity"), ("Connection", "close")])

    _check_public_url(url)
    last_exc = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=hdrs)
            try:
                resp = urllib.request.urlopen(req, timeout=timeout)
            except urllib.error.HTTPError as exc:
                resp = exc
            with resp:
                body = resp.read()
                status = resp.code if hasattr(resp, "code") else resp.status
                hd = dict(resp.headers)
                reason = getattr(resp, "reason", "") or ""
                lines = ["HTTP/1.1 %s %s" % (status, reason)]
                for k, v in resp.headers.items():
                    lines.append("%s: %s" % (k, v))
                hd["__raw_head__"] = ("\r\n".join(lines) + "\r\n\r\n").encode(
                    "utf-8", "replace")
                hd["__request_line__"] = request_line
                hd["__request_headers__"] = request_headers
                try:
                    hd["__ip__"] = resp.fp.raw._sock.getpeername()[0]
                except Exception:
                    hd["__ip__"] = None
                # A real, confirmed-live need: bibbase.org's own server
                # sends an all-lowercase `content-type` header (it's a
                # Node/Meteor backend, not the Apache/nginx-style
                # capitalized convention every other project in this
                # family's sites happened to use) -- dict(resp.headers)
                # preserves whatever case the server actually sent, so a
                # plain hd.get("Content-Type") lookup silently returns
                # nothing instead of the real value. resp.headers itself
                # (an email.message.Message) is properly case-insensitive;
                # pin a canonically-cased key here so every downstream
                # hd.get("Content-Type", ...) call in this module (and in
                # pipeline.py/tests) can rely on it regardless of how the
                # server actually capitalized it.
                hd["Content-Type"] = resp.headers.get("Content-Type", "")
                ctype = hd["Content-Type"]
                text = (body.decode("utf-8", "replace")
                       if "text" in ctype or "html" in ctype else None)
                if (status == 429 or status >= 500) and attempt + 1 < retries:
                    time.sleep(backoff * (attempt + 1))
                    continue
                return status, body, hd, text
        except (urllib.error.URLError, TimeoutError, OSError,
               http.client.HTTPException) as exc:
            last_exc = exc
            if attempt + 1 < retries:
                time.sleep(backoff * (attempt + 1))
    raise last_exc


def _record(warc, rtype, url, body, hdrs, ctype="text/html; charset=UTF-8"):
    if warc is None:
        return None
    return warc.write_record(rtype, url, body, ctype,
                             http_head=hdrs.get("__raw_head__"),
                             ip=hdrs.get("__ip__"),
                             request_line=hdrs.get("__request_line__"),
                             request_headers=hdrs.get("__request_headers__"))


def extract_hydration_data(html_text):
    """The real, full publication record: a plain, server-rendered,
    HTML-entity-encoded JSON blob inside `<div id="hydrationData">...`.
    Returns the parsed dict, or None if the page carries no such block
    (should not happen for a real, existing publication slug)."""
    i = html_text.find(HYDRATION_MARKER)
    if i == -1:
        return None
    start = i + len(HYDRATION_MARKER)
    depth = 0
    pos = start
    n = len(html_text)
    while pos < n:
        c = html_text[pos]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                pos += 1
                break
        pos += 1
    else:
        return None
    raw = html_text[start:pos]
    try:
        return json.loads(html.unescape(raw))
    except ValueError:
        return None


def summarize_metadata(data):
    """A flat, manifest-friendly summary of the parts of a hydrationData
    record worth recording directly (the full record is kept verbatim in
    the WARC response body regardless -- this is just for the per-item
    JSON manifest's own quick-glance fields)."""
    bibdata = data.get("bibdata") or {}
    authors = []
    for a in bibdata.get("author") or []:
        name = " ".join(a.get("firstnames") or []) + " " + " ".join(a.get("lastnames") or [])
        authors.append(name.strip())
    urls = {}
    for label, url in (bibdata.get("urls") or {}).items():
        if url:
            urls[label.strip() or "url"] = url
    if bibdata.get("url_pdf") and bibdata["url_pdf"] not in urls.values():
        urls["pdf"] = bibdata["url_pdf"]
    if bibdata.get("url") and bibdata["url"] not in urls.values():
        urls.setdefault("url", bibdata["url"])
    return {"title": bibdata.get("title"), "authors": authors,
           "year": bibdata.get("year"), "bibtype": bibdata.get("bibtype"),
           "biburl": data.get("biburl"), "doi": bibdata.get("doi"),
           "urls": urls}


def extract_outlinks(texts):
    """Same convention as this warrior family's tstorage.info/bowlroll.net/
    deviantart.com siblings: external links found in whatever free text a
    page exposes -- candidates for ArchiveTeam's URLs project (tracker
    `urls`; NOT the unrelated URLTeam project). Collected only; getting
    them INTO that project automatically needs a project-specific backfeed
    key this project doesn't have -- see warcutil.submit_backfeed's
    docstring and pipeline.py's BIBBASE_URLS_BACKFEED_KEY."""
    seen, out = set(), []
    for text in texts:
        if not text:
            continue
        for url in _OUTLINK_RE.findall(text):
            url = url.rstrip(").,;:!?’'\"")
            # A real, confirmed live crash found on this warrior family's
            # newsmth-grab sibling: some real free text produces a
            # URL-shaped substring urlsplit() raises ValueError on
            # ("Invalid IPv6 URL") rather than just finding no hostname.
            # Never let failing to extract one outlink abort the whole
            # archive.
            try:
                host = (urllib.parse.urlsplit(url).hostname or "").lower()
            except ValueError:
                continue
            if not host or host == "bibbase.org" or host.endswith(".bibbase.org"):
                continue
            if url not in seen:
                seen.add(url)
                out.append(url)
    return out


def write_outlinks_sidecar(page_url, outlinks, out_dir, name_prefix, warc):
    if not outlinks:
        return
    path = os.path.join(out_dir, name_prefix + ".outlinks.txt")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(outlinks) + "\n")
    if warc:
        body = ("\n".join(outlinks) + "\n").encode("utf-8")
        warc.write_record("resource", page_url + "#outlinks.txt", body,
                          "text/plain")


def archive_publication(slug, out_dir=None, warc=None, delay=0.0, log=print):
    """Archive one BibBase publication record, plus every real file
    (paper, slides, code, ...) its own `urls`/`url_pdf` fields report --
    see this module's docstring for why this is the real, complete
    record a generic recursive crawl of the academic's own page could
    never discover on its own."""
    rec = {"id": slug, "status": None, "page_url": None, "meta": None,
          "files": [], "outlinks": []}
    page_url = PUBLICATION_URL_FMT % slug
    rec["page_url"] = page_url
    status, body, hdrs, text = http_get(page_url)
    _record(warc, "response", page_url, body, hdrs)
    if status == 404:
        rec["status"] = "not_found"
        return rec
    if status != 200:
        rec["status"] = "http_%d" % status
        return rec

    data = extract_hydration_data(text or "")
    if not data:
        rec["status"] = "unparseable"
        return rec
    meta = summarize_metadata(data)
    rec["meta"] = meta
    log("%s: %s" % (slug, meta["title"]))

    if not meta["urls"]:
        rec["status"] = "archived_metadata_only_no_file"
        rec["outlinks"] = extract_outlinks([meta.get("title")])
        if out_dir:
            write_outlinks_sidecar(page_url, rec["outlinks"], out_dir,
                                  "publication_%s" % slug, warc)
        return rec

    any_ok = False
    seen_urls = set()
    for label, url in meta["urls"].items():
        if url in seen_urls:
            continue
        seen_urls.add(url)
        if delay:
            time.sleep(delay)
        try:
            _check_public_url(url)
            fstatus, fbody, fhdrs, _ftext = http_get(url)
        except Exception as exc:
            rec["files"].append({"label": label, "url": url, "status":
                                 "error: %s" % exc, "bytes": None})
            continue
        ctype = fhdrs.get("Content-Type", "application/octet-stream")
        if fstatus == 200:
            _record(warc, "response", url, fbody, fhdrs, ctype)
            rec["files"].append({"label": label, "url": url,
                                 "status": "archived", "bytes": len(fbody),
                                 "content_type": ctype})
            any_ok = True
        else:
            _record(warc, "response", url, fbody, fhdrs, ctype)
            rec["files"].append({"label": label, "url": url,
                                 "status": "http_%d" % fstatus, "bytes": None})

    rec["status"] = "archived" if any_ok else "archived_metadata_only_all_files_failed"
    rec["outlinks"] = extract_outlinks([meta.get("title")])
    if out_dir:
        write_outlinks_sidecar(page_url, rec["outlinks"], out_dir,
                              "publication_%s" % slug, warc)
    return rec
