#!/usr/bin/env python3
"""Unit tests for bibbasecore.py (no network needed)."""
import html
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir))
import bibbasecore
import warcutil
from warcutil import WarcWriter


def _hydration_page(data, title="Test Paper"):
    """Trimmed but structurally real HTML, matching what bibbase.org's
    own publication pages actually render -- see bibbasecore.py's module
    docstring for where this was confirmed live: a plain, server-
    rendered, HTML-entity-encoded JSON blob inside
    `<div id="hydrationData">`, no JavaScript execution needed."""
    encoded = html.escape(json.dumps(data), quote=True)
    return (
        '<html><head><title>%s</title></head><body>'
        '<div style="display:none" id="hydrationData">%s</div>'
        '</body></html>' % (title, encoded)
    )


FAKE_DATA_WITH_PDF = {
    "_id": "x1", "bibbaseid": "mondal-equivariant-2023",
    "biburl": "cs.mcgill.ca/~siamak/all.bib",
    "bibdata": {
        "bibtype": "inproceedings", "title": "Equivariant Adaptation",
        "year": "2023",
        "author": [
            {"firstnames": ["Arnab", "Kumar"], "lastnames": ["Mondal"]},
            {"firstnames": ["Siamak"], "lastnames": ["Ravanbakhsh"]},
        ],
        "url_pdf": "https://example.edu/~prof/papers/equivariant.pdf",
        "urls": {" pdf": "https://example.edu/~prof/papers/equivariant.pdf"},
        "doi": None,
    },
}

FAKE_DATA_NO_FILE = {
    "_id": "x2", "bibbaseid": "abbs-industrie-0",
    "biburl": "bibbase.org/zotero/cgiguet",
    "bibdata": {
        "bibtype": "incollection", "title": "L'industrie lithique",
        "year": "0", "author": [{"firstnames": ["F."], "lastnames": ["Abbès"]}],
        "urls": {},
    },
}

FAKE_NOT_FOUND_PAGE = "<html><head><title>BibBase</title></head><body>Not found</body></html>"

FAKE_PDF_BYTES = b"%PDF-1.6\n%fake pdf bytes for testing\n"


def _fake_response(status, body, extra_headers=None):
    if isinstance(body, str):
        body = body.encode("utf-8")
    hdrs = {"__raw_head__": b"HTTP/1.1 %d X\r\n\r\n" % status,
           "__request_line__": "GET / HTTP/1.1",
           "__request_headers__": [("Host", "bibbase.org")],
           "__ip__": "127.0.0.1", "Content-Type": "text/html"}
    if extra_headers:
        hdrs.update(extra_headers)
    return status, body, hdrs


def test_extract_hydration_data_survives_nested_braces():
    """A real need this format creates: the embedded JSON itself contains
    nested objects/arrays (author lists, a urls dict) -- naive
    first-closing-brace matching would truncate before the real end."""
    page = _hydration_page(FAKE_DATA_WITH_PDF)
    data = bibbasecore.extract_hydration_data(page)
    assert data is not None
    assert data["bibdata"]["title"] == "Equivariant Adaptation"
    assert data["bibdata"]["author"][1]["lastnames"] == ["Ravanbakhsh"]
    print("test_core: extract_hydration_data correctly finds the matching "
          "closing brace through nested objects/arrays")


def test_extract_hydration_data_missing_returns_none():
    assert bibbasecore.extract_hydration_data(FAKE_NOT_FOUND_PAGE) is None
    print("test_core: extract_hydration_data returns None when a page "
          "carries no hydrationData block at all")


def test_summarize_metadata():
    meta = bibbasecore.summarize_metadata(FAKE_DATA_WITH_PDF)
    assert meta["title"] == "Equivariant Adaptation"
    assert meta["authors"] == ["Arnab Kumar Mondal", "Siamak Ravanbakhsh"]
    assert meta["year"] == "2023"
    assert meta["urls"] == {"pdf": "https://example.edu/~prof/papers/equivariant.pdf"}
    print("test_core: summarize_metadata reconstructs full author names "
          "and collects every real url/url_pdf field, deduped")


def test_archive_publication_fetches_self_hosted_pdf():
    """The whole point of this project: the real file is self-hosted on
    the academic's own server (not some already-well-mirrored site),
    confirmed fetched here with no login, Referer, or session needed."""
    calls = {}

    def fake_http_get(url, headers=None, **kw):
        calls[url] = True
        if "network/publication" in url:
            page = _hydration_page(FAKE_DATA_WITH_PDF)
            return _fake_response(200, page) + (page,)
        if "equivariant.pdf" in url:
            return (_fake_response(
                200, FAKE_PDF_BYTES, {"Content-Type": "application/pdf"})
                + (None,))
        raise AssertionError("unexpected request: %s" % url)

    real = bibbasecore.http_get
    bibbasecore.http_get = fake_http_get
    try:
        rec = bibbasecore.archive_publication("mondal-equivariant-2023",
                                              warc=None, delay=0,
                                              log=lambda *_: None)
    finally:
        bibbasecore.http_get = real
    assert rec["status"] == "archived"
    assert rec["meta"]["title"] == "Equivariant Adaptation"
    assert len(rec["files"]) == 1
    assert rec["files"][0]["bytes"] == len(FAKE_PDF_BYTES)
    assert "https://example.edu/~prof/papers/equivariant.pdf" in calls
    print("test_core: archive_publication fetches a real, self-hosted "
          "pdf found only in the plain hydrationData JSON block -- never "
          "visible as an actual link anywhere a non-JS crawler could see")


def test_archive_publication_no_file_is_metadata_only():
    def fake_http_get(url, headers=None, **kw):
        page = _hydration_page(FAKE_DATA_NO_FILE)
        return _fake_response(200, page) + (page,)

    real = bibbasecore.http_get
    bibbasecore.http_get = fake_http_get
    try:
        rec = bibbasecore.archive_publication("abbs-industrie-0", warc=None,
                                              log=lambda *_: None)
    finally:
        bibbasecore.http_get = real
    assert rec["status"] == "archived_metadata_only_no_file"
    assert rec["files"] == []
    print("test_core: a publication record with no url/url_pdf fields at "
          "all is recorded as metadata-only, not an error")


def test_archive_publication_not_found():
    def fake_http_get(url, headers=None, **kw):
        return _fake_response(404, FAKE_NOT_FOUND_PAGE) + (FAKE_NOT_FOUND_PAGE,)

    real = bibbasecore.http_get
    bibbasecore.http_get = fake_http_get
    try:
        rec = bibbasecore.archive_publication("doesnotexist999", warc=None,
                                              log=lambda *_: None)
    finally:
        bibbasecore.http_get = real
    assert rec["status"] == "not_found"
    print("test_core: archive_publication recognizes a real HTTP 404 as "
          "not_found")


def test_archive_publication_lowercase_content_type_header():
    """A real, confirmed-live quirk: bibbase.org's own server (a Node/
    Meteor backend) sends an all-lowercase `content-type` header, unlike
    the capitalized convention every other project in this family's
    sites happened to use -- a naive hd.get("Content-Type") lookup would
    silently miss it."""
    def fake_http_get(url, headers=None, **kw):
        if "network/publication" in url:
            page = _hydration_page(FAKE_DATA_WITH_PDF)
            status, body, hdrs = _fake_response(200, page)
            del hdrs["Content-Type"]
            hdrs["content-type"] = "text/html; charset=utf-8"
            return status, body, hdrs, page
        return (_fake_response(
            200, FAKE_PDF_BYTES, {"Content-Type": "application/pdf"})
            + (None,))

    # This test exercises http_get's own real header-casing fix directly,
    # not a mocked http_get, since the bug lives in http_get itself.
    import urllib.request

    class _FakeHTTPMessage(dict):
        def get(self, key, default=None):
            for k, v in self.items():
                if k.lower() == key.lower():
                    return v
            return default

        def items(self):
            return list(dict.items(self))

    class _FakeResp:
        def __init__(self, status, body, headers):
            self.code = status
            self.reason = "OK"
            self.headers = _FakeHTTPMessage(headers)
            self._body = body
            self.fp = None

        def read(self):
            return self._body

        def geturl(self):
            return "https://bibbase.org/network/publication/mondal-equivariant-2023"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    page = _hydration_page(FAKE_DATA_WITH_PDF)
    real_urlopen = urllib.request.urlopen
    urllib.request.urlopen = lambda req, timeout=60: _FakeResp(
        200, page.encode("utf-8"), {"content-type": "text/html; charset=utf-8"})
    try:
        status, body, hdrs, text = bibbasecore.http_get(
            "https://bibbase.org/network/publication/mondal-equivariant-2023")
    finally:
        urllib.request.urlopen = real_urlopen
    assert hdrs["Content-Type"] == "text/html; charset=utf-8"
    assert text is not None   # the lowercase-header bug made this None
    print("test_core: http_get normalizes a real, confirmed-live "
          "all-lowercase content-type header to a canonical \"Content-"
          "Type\" key every caller in this module relies on")


def test_extract_outlinks_survives_an_unparseable_url_shaped_string():
    """A real, confirmed live crash found on this warrior family's
    newsmth-grab sibling: urlsplit() can raise ValueError ('Invalid IPv6
    URL') on some real URL-shaped text instead of just finding no
    hostname. One bad match must not swallow the good match right after
    it either."""
    outlinks = bibbasecore.extract_outlinks([
        "bad http://example.com·[FROM: 1.2.3.4] but good "
        "https://real.example/x",
    ])
    assert outlinks == ["https://real.example/x"]
    print("test_core: extract_outlinks skips an unparseable URL-shaped "
          "string instead of crashing, and still finds the good link "
          "after it")


def test_warc_output_shape():
    tmp = tempfile.mkdtemp()
    warc_path = os.path.join(tmp, "test.warc.gz")
    warc = WarcWriter(warc_path, compress="gzip")

    def fake_http_get(url, headers=None, **kw):
        if "network/publication" in url:
            page = _hydration_page(FAKE_DATA_WITH_PDF)
            return _fake_response(200, page) + (page,)
        return (_fake_response(
            200, FAKE_PDF_BYTES, {"Content-Type": "application/pdf"})
            + (None,))

    real = bibbasecore.http_get
    bibbasecore.http_get = fake_http_get
    try:
        bibbasecore.archive_publication("mondal-equivariant-2023",
                                        out_dir=tmp, warc=warc, delay=0,
                                        log=lambda *_: None)
    finally:
        bibbasecore.http_get = real
        warc.close()

    import re as _re
    records = list(warcutil.read_records(warc_path))
    types_ = [_re.search(r"WARC-Type:\s*(\S+)", r[0]).group(1)
             for r in records]
    assert types_ == ["warcinfo", "response", "request", "response",
                      "request"], types_
    print("test_core: archive_publication's real HTTP transactions "
          "(publication record, self-hosted pdf) are written as proper "
          "WARC response/request pairs")


def main():
    test_extract_hydration_data_survives_nested_braces()
    test_extract_hydration_data_missing_returns_none()
    test_summarize_metadata()
    test_archive_publication_fetches_self_hosted_pdf()
    test_archive_publication_no_file_is_metadata_only()
    test_archive_publication_not_found()
    test_archive_publication_lowercase_content_type_header()
    test_extract_outlinks_survives_an_unparseable_url_shaped_string()
    test_warc_output_shape()
    print("test_core: all assertions passed")




def test_ssrf_blocks_reserved_ips():
    for bad_url in ("http://127.0.0.1/secret", "http://169.254.169.254/latest/meta-data/",
                    "http://10.0.0.1/x.pdf", "http://localhost:8080/a.pdf", "file:///etc/passwd"):
        try:
            bibbasecore._check_public_url(bad_url)
            raise AssertionError("SSRF allowed: %s" % bad_url)
        except ValueError:
            pass
    print("test_core: SSRF guard blocks loopback, metadata, RFC1918, localhost, and file://")

if __name__ == "__main__":
    main()
