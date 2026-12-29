#!/usr/bin/env python3
"""Optional local revision metadata check. This does NOT read or approve the article itself."""
from __future__ import annotations
import json
import sys
from datetime import datetime
from urllib.parse import urlencode
from urllib.request import Request, urlopen

PAGE = "Википедия:Признаки сгенерированности текста"
USER_AGENT = "LivingEditor/0.4.4 (Russian-language editorial quality; Wikimedia Action API)"
ENDPOINT = "https://ru.wikipedia.org/w/api.php"

def extract_revision(payload: dict) -> dict:
    pages = payload.get("query", {}).get("pages", [])
    if isinstance(pages, dict):
        pages = list(pages.values())
    if len(pages) != 1:
        raise ValueError("Expected exactly one page")
    p = pages[0]
    if "missing" in p or p.get("title") != PAGE:
        raise ValueError("Expected the requested, existing Wikipedia page")
    revs = p.get("revisions", [])
    if not isinstance(revs, list) or len(revs) != 1:
        raise ValueError("Expected exactly one revision")
    rev = revs[0]
    revid = rev.get("revid")
    timestamp = rev.get("timestamp")
    if type(revid) is not int or revid <= 0:
        raise ValueError("Invalid positive revision ID")
    if not isinstance(timestamp, str):
        raise ValueError("Invalid timestamp")
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset().total_seconds() != 0:
            raise ValueError("Revision timestamp must be UTC")
    except (ValueError, OverflowError, AttributeError, TypeError) as exc:
        raise ValueError("Invalid UTC revision timestamp") from exc
    return {"revision_id": revid, "revision_timestamp_utc": timestamp, "title": PAGE}

def fetch_revision(timeout: int = 12) -> dict:
    params = {"action": "query", "prop": "revisions", "titles": PAGE, "rvlimit": "1", "rvprop": "ids|timestamp", "format": "json", "formatversion": "2"}
    url = ENDPOINT + "?" + urlencode(params)
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urlopen(req, timeout=timeout) as response:
        data = json.load(response)
    return extract_revision(data)


# Bind article wikitext, byte size, revision and provenance to one MediaWiki response.
# The old metadata helper is preserved for backward compatibility, but it does
# not establish REVISION_MATCH and is not sufficient for a verified source.
from datetime import timezone

def _utc(value: str, label: str) -> datetime:
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError(f"Invalid UTC {label}")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, OverflowError, ValueError):
        raise ValueError(f"Invalid UTC {label}") from None
    if parsed.tzinfo is None or parsed.utcoffset().total_seconds() != 0:
        raise ValueError(f"Invalid UTC {label}")
    return parsed

def extract_current_source(payload: dict, now: datetime | None = None, max_age_seconds: int = 300) -> dict:
    """Validate a single server-timestamped response with one text-bearing revision.

    A fresh API response is source evidence, not proof of original authorship or
    of any Wikipedia editorial claim. The server time rejects cached responses.
    """
    if not isinstance(payload, dict) or payload.get("error") or payload.get("errors"):
        raise ValueError("Missing or erroneous MediaWiki response")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Caller clock must be timezone aware")
    server_string = payload.get("curtimestamp")
    server_time = _utc(server_string, "curtimestamp")
    seconds = (now.astimezone(timezone.utc) - server_time).total_seconds()
    if abs(seconds) > max_age_seconds:
        raise ValueError("Stale or future server timestamp")
    rev = extract_revision(payload)
    rev_time = _utc(rev["revision_timestamp_utc"], "revision timestamp")
    if rev_time > server_time:
        raise ValueError("Revision timestamp after server response")
    pages = payload["query"]["pages"]
    if isinstance(pages, dict):
        pages = list(pages.values())
    entry = pages[0]["revisions"][0]
    main = entry.get("slots", {}).get("main", {})
    if not isinstance(main, dict) or main.get("contentmodel") != "wikitext":
        raise ValueError("Missing main wikitext slot")
    article = main.get("content")
    if not isinstance(article, str) or not article.strip():
        raise ValueError("Missing article text")
    declared_size = entry.get("size")
    if type(declared_size) is not int or declared_size <= 0:
        raise ValueError("Missing or invalid revision byte size")
    if len(article.encode("utf-8")) != declared_size:
        raise ValueError("Article text does not match revision byte size")
    return {
        "title": PAGE,
        "revision_id": rev["revision_id"],
        "revision_timestamp_utc": rev["revision_timestamp_utc"],
        "api_query_utc": server_string,
        "read_at_utc": now.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "article_size_bytes": declared_size,
        "revision_match": "VERIFIED",
        "freshness_status": "VERIFIED",
        "article_text": article,
    }

def fetch_current_source(timeout: int = 12, now: datetime | None = None) -> dict:
    params = {
        "action":"query", "format":"json", "formatversion":"2",
        "curtimestamp":"1", "prop":"revisions", "titles":PAGE,
        "rvlimit":"1", "rvslots":"main", "rvprop":"ids|timestamp|size|content",
        "maxage":"0", "smaxage":"0",
    }
    req = Request(ENDPOINT + "?" + urlencode(params), headers={
        "User-Agent": "LivingEditor/0.4.4 (Russian-language editorial quality; Wikimedia Action API)",
        "Accept": "application/json",
    })
    with urlopen(req, timeout=timeout) as response:
        raw = json.load(response)
    return extract_current_source(raw, now=now)

if __name__ == "__main__":
    # Deliberately one data request in the normal workflow. Metadata-only
    # requests and Wikipedia's cached HTML never imply article-text matching.
    try:
        print(json.dumps({"status": "SOURCE_REVISION_VERIFIED", **fetch_current_source()}, ensure_ascii=False))
    except Exception as exc:
        print(json.dumps({"status": "FRESHNESS_UNVERIFIED", "error": str(exc), "source_read": False}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
