#!/usr/bin/env python3
"""Checks Ethiopia's public eGP tender list for uniform and textile tenders.

Uses only the Python standard library and only public pages: no login, no bidding.
Run:  python scraper/scrape.py
"""
import html, json, os, re, sys, time
import urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "data" / "tenders.json"
ALERT = ROOT / "new_tenders.md"
CFG = json.loads((ROOT / "scraper" / "config.json").read_text(encoding="utf-8"))
BASE = os.environ.get("EGP_BASE", "https://production.egp.gov.et")
SITE = "https://production.egp.gov.et"
PAGE = 50            # the portal never returns more than 50 at a time
PAUSE = float(os.environ.get("EGP_PAUSE", "0.4"))
DETAIL_HOURS = 12    # how long fees and conditions are kept before re-reading
NOW = datetime.now(timezone.utc)


def get(path, tries=4):
    req = urllib.request.Request(BASE + path, headers={
        "Accept": "application/json", "User-Agent": "egp-textile-tender-tracker/1.0"})
    for n in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = json.load(r)
            time.sleep(PAUSE)
            return data
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404) or n == tries - 1:
                raise
        except (OSError, ValueError):
            if n == tries - 1:
                raise
        time.sleep(3 * 2 ** n)


def clean(v):
    if isinstance(v, dict):
        v = v.get("en") or v.get("am") or ""
    v = re.sub(r"<(br|/p|/li|/div)[^>]*>", "\n", str(v or ""), flags=re.I)
    v = html.unescape(re.sub(r"<[^>]+>", " ", v))
    return re.sub(r"\s*\n\s*", "\n", re.sub(r"[ \t\u00a0]+", " ", v)).strip()


def when(v):
    """Any portal date -> UTC datetime, or None."""
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def iso(v):
    d = v if isinstance(v, datetime) else when(v)
    return d.strftime("%Y-%m-%dT%H:%M:%SZ") if d else None


def number(v):
    try:
        return float(str(v).replace(",", "")) if v not in (None, "") else None
    except ValueError:
        return None


def fetch_list():
    rows, skip, total = {}, 0, None
    while True:
        q = urllib.parse.urlencode({"type": "all", "skip": skip, "top": PAGE, "locale": "en",
                                    "orderBy[0].field": "invitationDate", "orderBy[0].direction": "desc"})
        data = get("/po-gw/cms-v2/api/sourcing/get-grouped-sourcing?" + q)
        total = data.get("total") or 0
        groups = data.get("items") or []
        for g in groups:
            for r in g.get("result") or []:
                rows[r["id"]] = r
        skip += PAGE
        if len(groups) < PAGE or skip > 20000:
            break
    if not rows or len(rows) < total * 0.9:
        raise RuntimeError(f"Only read {len(rows)} of {total} tenders; keeping the old list.")
    return list(rows.values())


RX = {k: re.compile("|".join(v), re.I) for k, v in CFG["categories"].items()}


def categorise(row):
    """The portal title is often generic ("Procurement of Uniforms" for curtains),
    so the description decides first and the title is the fallback."""
    info = row.get("packageInformation") or {}
    desc = " ".join(map(clean, (row.get("lotDescription"), info.get("description"))))
    title = " ".join(map(clean, (row.get("lotName"), info.get("name"), info.get("packageName"))))
    # A description that only repeats "uniform" adds nothing, so keep the order in the config.
    for text in (desc, title):
        for cat, rx in RX.items():
            if rx.search(text):
                return cat
    codes = [str(c.get("key", "")) for c in row.get("procurementClassification") or []]
    if any(c.startswith(p) for c in codes for p in CFG["category_codes"]):
        return "other"
    return None


def norm(s):
    return re.sub(r"\s+", " ", s).strip().casefold()


def area_of(row, entity, town):
    if any(norm(entity).startswith(norm(b)) for b in CFG["south_buyers"]):
        return "south"
    text = norm(" ".join([town, clean(row.get("lotName")), clean(row.get("lotDescription"))]))
    return "near" if any(p in text for p in CFG["near_places"]) else "other"


def fetch_detail(row):
    origin = urllib.parse.quote(row.get("origin") or "federal", safe="")
    if row.get("sourceApplication") == "Purchasing":
        d = get(f"/po-gw/{origin}/purchasing/api/quotation-invitations/get-quotation-invitation/{row['sourceId']}")
        p = d.get("purchaseRequestDefinition") or {}
        e = p.get("eligibility_requirements") or {}
        terms = (p.get("terms_and_conditions") or {}).get("termsAndConditions")
        docs = [clean(x.get("documentType")) for x in e.get("eligibleDocument") or [] if isinstance(x, dict)]
        fee, sec, forms = e.get("participationFee"), e.get("bidSecurityAmount"), e.get("bidSecurityForm")
        clarify = (d.get("lotInformation") or {}).get("clarification_deadline")
    else:
        d = get(f"/po-gw/{origin}/tendering-merger/api/packages/get-public-packages-by-lot-in-package-id/{row['lotInPackageId']}")
        lots = d.get("lots") or [{}]
        lot = next((x for x in lots if x.get("lotInPackageId") == row["lotInPackageId"]), lots[0])
        e = lot.get("eligibilityRequirements") or {}
        terms = (lot.get("termsAndConditions") or {}).get("termsAndCondition")
        docs = []
        fee, sec = e.get("participationFee"), e.get("bidSecurityAmount")
        forms = (e.get("bidSecurityFormForSMEBidders") or []) + (e.get("bidSecurityFormForLocalBidders") or [])
        clarify = (lot.get("lotInformation") or {}).get("clarificationDeadline")
    if isinstance(sec, dict):
        sec = sec.get("amount")
    terms = clean(terms)
    return {
        "fee": number(fee), "security": number(sec),
        "forms": list(dict.fromkeys(str(f).replace("_", " ") for f in forms or [])),
        "docs": list(dict.fromkeys(filter(None, docs))), "terms": terms[:4000], "clarify": iso(clarify),
        "sample": bool(re.search(r"ናሙና|ሳምፕል|\bsamples?\b", terms, re.I)),
        "key": bool(re.search(r"ቁልፍ|ኪይ|\bprivate key|key share", terms, re.I)),
        "detailAt": iso(NOW),
    }


DETAIL_KEYS = ("fee", "security", "forms", "docs", "terms", "clarify", "sample", "key", "detailAt")


def build(row, cat, old):
    info = row.get("packageInformation") or {}
    addr = info.get("address") or {}
    phone = addr.get("telephone") or {}
    quote = row.get("sourceApplication") == "Purchasing"
    entity, town = clean(row.get("procuringEntity")), clean(addr.get("town"))
    link = f"purchasing/{row['sourceId']}" if quote else f"tendering/{row['lotInPackageId']}"
    num = clean(phone.get("number")).lstrip("0")
    t = {
        "id": row.get("lotInPackageId") or row["id"],
        "ref": clean(row.get("procurementReferenceNo")), "lot": clean(row.get("lotNo")),
        "title": clean(row.get("lotName")), "desc": clean(row.get("lotDescription")),
        "entity": entity, "branch": clean((info.get("branch") or {}).get("name")),
        "area": area_of(row, entity, town), "cat": cat, "kind": "quote" if quote else "tender",
        "deadline": iso(row.get("submissionDeadline")), "opening": iso(row.get("openingSchedule")),
        "invited": iso(row.get("invitationDate")), "town": town,
        "street": clean(addr.get("street")), "room": clean(addr.get("roomNumber")),
        "phone": f"{clean(phone.get('code')) or '+251'}{num}" if num else "",
        "email": clean(addr.get("email")), "url": f"{SITE}/egp/bids/all/{link}/open",
    }
    if old:
        t["firstSeen"] = old.get("firstSeen")
        t["movedFrom"] = old.get("deadline") if old.get("deadline") != t["deadline"] else old.get("movedFrom")
        t.update({k: old[k] for k in DETAIL_KEYS if k in old})
    seen = when(t.get("detailAt")) if old else None
    if not seen or NOW - seen > timedelta(hours=DETAIL_HOURS) or old.get("deadline") != t["deadline"]:
        try:
            t.update(fetch_detail(row))
        except Exception as e:      # one unreadable tender must not lose the rest
            print(f"  details unavailable for {t['ref']}: {e}", file=sys.stderr)
    return t


def telegram(text):
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (token and chat):
        return
    body = urllib.parse.urlencode({"chat_id": chat, "text": text[:4000], "disable_web_page_preview": "true"}).encode()
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", body, timeout=30).close()
    except Exception as e:
        print(f"Telegram message not sent: {type(e).__name__}", file=sys.stderr)


def main():
    prev = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    # With no earlier real check, everything would look new. Treat that run as the baseline.
    baseline = not prev or prev.get("starter")
    old = {t["id"]: t for t in prev.get("tenders", [])}
    rows = fetch_list()
    tenders = []
    for r in rows:
        cat = categorise(r)
        if cat:
            tenders.append(build(r, cat, old.get(r.get("lotInPackageId") or r["id"])))
    new = []
    for t in tenders:
        if not t.get("firstSeen"):
            t["firstSeen"] = t["invited"] if baseline else iso(NOW)
            if not baseline and (CFG["alert_on"] == "all" or t["area"] != "other"):
                new.append(t)
    tenders.sort(key=lambda t: t["deadline"] or "9999")

    live = {t["id"] for t in tenders}
    gone = [dict(t, withdrawn=bool(when(t["deadline"]) and when(t["deadline"]) > NOW)) for i, t in old.items() if i not in live]
    keep = [t for t in prev.get("closed", []) if t["id"] not in live]
    limit = NOW - timedelta(days=30)
    closed = [t for t in gone + keep if (when(t["deadline"]) or NOW) > limit]

    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps({"checkedAt": iso(NOW), "starter": False, "totalOpen": len(rows),
                               "tenders": tenders, "closed": closed}, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(OUT)

    ALERT.unlink(missing_ok=True)
    if new:
        eat = timezone(timedelta(hours=3))
        def line(t):
            due = when(t["deadline"]).astimezone(eat).strftime("%a %d %b %Y, %I:%M %p") if t["deadline"] else "not given"
            return f"{t['ref']}\n{t['desc'] or t['title']}\n{t['entity']}\nCloses {due} (Ethiopia time)\n{t['url']}"
        text = "\n\n".join(map(line, new))
        # Fenced, so text from the portal is never read as formatting or @mentions.
        ALERT.write_text("```text\n" + text.replace("```", "'''") + "\n```\n", encoding="utf-8")
        telegram(f"{len(new)} new tender(s)\n\n{text}")
    print(f"Read {len(rows)} open tenders: {len(tenders)} uniform/textile, "
          f"{sum(t['area'] != 'other' for t in tenders)} south or Hawassa, {len(new)} new.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        sys.exit(f"Check failed, the previous list is unchanged: {e}")
