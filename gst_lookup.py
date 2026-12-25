#!/usr/bin/env python3
"""Look up an Indian business from a GSTIN or a GST bill (PDF / image).

No AI or LLM tools: regular expressions, the GSTIN check digit, Tesseract OCR,
and ordinary search APIs. Captchas and logins are always done by you, by hand.
See README.md.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
USAGE_FILE = HERE / "usage.json"
UA = "gst-lookup/1.0 (personal business lookup script)"
PORTAL = "https://services.gst.gov.in/services/searchtp"
MCA = "https://www.mca.gov.in/"

# Caps sit below each provider's free allowance. period: month / total / hour.
LIMITS = {
    "serpapi": {"month": 240, "hour": 45},   # free plan: 250/month, 50/hour
    "serper": {"total": 2400},               # 2,500 free queries, treated as one-time
    "brave": {"month": 900},                 # $5 monthly credit = 1,000 requests
    "searxng": {},                           # your own instance
}
KEY_VARS = {"serpapi": "SERPAPI_KEY", "serper": "SERPER_KEY",
            "brave": "BRAVE_KEY", "searxng": "SEARXNG_URL"}

STATES = dict(x.split(":") for x in (
    "01:Jammu and Kashmir|02:Himachal Pradesh|03:Punjab|04:Chandigarh|05:Uttarakhand|"
    "06:Haryana|07:Delhi|08:Rajasthan|09:Uttar Pradesh|10:Bihar|11:Sikkim|"
    "12:Arunachal Pradesh|13:Nagaland|14:Manipur|15:Mizoram|16:Tripura|17:Meghalaya|"
    "18:Assam|19:West Bengal|20:Jharkhand|21:Odisha|22:Chhattisgarh|23:Madhya Pradesh|"
    "24:Gujarat|26:Dadra and Nagar Haveli and Daman and Diu|27:Maharashtra|29:Karnataka|"
    "30:Goa|31:Lakshadweep|32:Kerala|33:Tamil Nadu|34:Puducherry|"
    "35:Andaman and Nicobar Islands|36:Telangana|37:Andhra Pradesh|38:Ladakh|"
    "97:Other Territory").split("|"))

PAN_TYPES = {"C": "Company", "P": "Individual / proprietorship", "F": "Firm or LLP",
             "H": "Hindu Undivided Family", "T": "Trust", "A": "Association of persons",
             "B": "Body of individuals", "L": "Local authority",
             "J": "Artificial juridical person", "G": "Government"}

# ---------------------------------------------------------------- GSTIN basics
CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
GSTIN_RE = re.compile(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]")


def check_digit(first14):
    total = 0
    for i, ch in enumerate(first14):
        product = CHARS.index(ch) * (1 if i % 2 == 0 else 2)
        total += product // 36 + product % 36
    return CHARS[(36 - total % 36) % 36]


def is_valid(gstin):
    return bool(GSTIN_RE.fullmatch(gstin)) and check_digit(gstin[:14]) == gstin[14]


def decode(gstin):
    pan = gstin[2:12]
    return {"gstin": gstin, "state_code": gstin[:2],
            "state": STATES.get(gstin[:2], "Unknown"), "pan": pan,
            "entity_type": PAN_TYPES.get(pan[3], "Unknown")}


def fix_ocr(token):
    """Repair usual OCR mix-ups by position; return it only if the check digit passes."""
    to_digit = {"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "B": "8"}
    to_alpha = {"0": "O", "1": "I", "2": "Z", "5": "S", "8": "B"}
    t = list(token)
    for i in (0, 1, 7, 8, 9, 10):
        t[i] = to_digit.get(t[i], t[i])
    for i in (2, 3, 4, 5, 6, 11):
        t[i] = to_alpha.get(t[i], t[i])
    if t[13] == "2":
        t[13] = "Z"
    swaps = {"0": "O", "O": "0", "1": "I", "I": "1"}
    for a in (t[12], swaps.get(t[12], t[12])):
        for b in (t[14], swaps.get(t[14], t[14])):
            candidate = "".join(t[:12]) + a + t[13] + b
            if is_valid(candidate):
                return candidate
    return None


def find_gstins(text):
    text = text.upper()
    tokens = re.findall(r"(?<![A-Z0-9])[A-Z0-9]{15}(?![A-Z0-9])", text)
    # "GSTIN No: 29 AAACI4798L 1ZU" style: close the spaces on lines that say GST
    for line in text.splitlines():
        if "GST" in line:
            squashed = re.sub(r"[^A-Z0-9]", "", line)
            tokens += re.findall(r"(?=([0-9OIL]{2}[A-Z0-9]{13}))", squashed)
    found = []
    for token in tokens:
        gstin = fix_ocr(token)
        if gstin and gstin not in found:
            found.append(gstin)
    return found


# ---------------------------------------------------------------- reading bills
def ocr_image(path):
    """Several OCR passes: one setting often misreads I, 1 or T where another does not.
    Only readings whose check digit is correct are kept later."""
    if not shutil.which("tesseract"):
        sys.exit("Install Tesseract OCR to read images or scanned PDFs (see README).")

    def run(image, psm):
        return subprocess.run(["tesseract", str(image), "stdout", "--psm", str(psm)],
                              capture_output=True, text=True, check=True).stdout

    texts = [run(path, 3), run(path, 11)]
    try:
        from PIL import Image
    except ImportError:
        return "\n".join(texts)
    with tempfile.TemporaryDirectory() as tmp, Image.open(path) as image:
        # small pictures read better enlarged, very large scans read better shrunk
        scale = 2 if image.width < 3000 else 0.5
        resized = os.path.join(tmp, "resized.png")
        image.convert("L").resize((int(image.width * scale), int(image.height * scale)),
                                  Image.LANCZOS).save(resized)
        texts.append(run(resized, 3))
    return "\n".join(texts)


def read_bill(path):
    if path.suffix.lower() != ".pdf":
        return ocr_image(path)
    try:
        from pypdf import PdfReader
    except ImportError:
        sys.exit("pip install pypdf  (needed to read PDF bills)")
    text = "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)
    if find_gstins(text):
        return text
    if not shutil.which("pdftoppm"):
        sys.exit("This looks like a scanned PDF. Install poppler and tesseract (see README).")
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["pdftoppm", "-r", "300", "-png", "-l", "5", str(path),
                        os.path.join(tmp, "page")], check=True)
        return text + "\n" + "\n".join(ocr_image(p) for p in sorted(Path(tmp).glob("*.png")))


# ---------------------------------------------------------------- GST portal
PORTAL_LABELS = {
    "legal_name": "Legal Name of Business",
    "trade_name": "Trade Name",
    "registration_date": "Effective Date of registration",
    "constitution": "Constitution of Business",
    "status": "GSTIN / UIN Status",
    "taxpayer_type": "Taxpayer Type",
    "address": "Principal Place of Business",
    "cancellation_date": "Effective date of cancellation",
}


def parse_portal(text):
    """The value of each field is the text after its label on the results page."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    labels = [v.lower() for v in PORTAL_LABELS.values()] + [
        "administrative office", "other office", "nature of", "search result", "dealing in"]
    out = {}
    for key, label in PORTAL_LABELS.items():
        for i, line in enumerate(lines):
            if not line.lower().startswith(label.lower()):
                continue
            value = line[len(label):].strip(" :\t-")
            if not value and i + 1 < len(lines):
                nxt = lines[i + 1]
                if not any(nxt.lower().startswith(l) for l in labels):
                    value = nxt
            if value:
                out[key] = value.split("\t")[0].strip()
                break
    return out


def paste_block(prompt):
    print(prompt)
    print("Paste below, then type END on its own line and press Enter (just END to skip).")
    lines = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        if line.strip() == "END":
            break
        lines.append(line)
    return "\n".join(lines)


def portal_by_browser(gstin):
    """Open a visible browser. YOU type the captcha and press Search."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("  Playwright is not installed, so use copy and paste instead.")
        return None
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False)
            page = browser.new_page()
            page.goto(PORTAL, timeout=60000)
            if "Request Rejected" in page.title():
                print("  The portal refused this automated browser, so use copy and paste instead.")
                browser.close()
                return None
            try:
                page.fill("#for_gstin", gstin, timeout=8000)
            except Exception:
                print(f"  Type the GSTIN yourself: {gstin}")
            input("  In the browser: type the captcha, press Search, and (optional) "
                  "'Show Filing Table'. Then press Enter here... ")
            text = page.inner_text("body")
            browser.close()
            return text
    except Exception as exc:
        print(f"  Browser step failed ({type(exc).__name__}); use copy and paste instead.")
        return None


def portal_step(gstin, mode):
    if mode == "skip":
        return {}, ""
    print("\n[GST portal] official legal name, trade name, address, status")
    text = portal_by_browser(gstin) if mode == "browser" else None
    if text is None:
        text = paste_block(
            f"  Open {PORTAL} in your own browser, search {gstin}, type the captcha,\n"
            "  then select all on the results page and copy it.")
    data = parse_portal(text)
    if text.strip() and gstin not in text.upper():
        print("  Warning: the text does not show this GSTIN. Check you copied the right page.")
    return data, text


# ---------------------------------------------------------------- MCA (your login)
CIN_RE = re.compile(r"\b[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}\b")
LLPIN_RE = re.compile(r"\b[A-Z]{3}-\d{4}\b")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(
    r"(?<![\w.])(?:(?:\+91|91|0)[\s\-]?)?[6-9]\d{4}[\s\-]?\d{5}(?![\w])"
    r"|(?<![\w.])(?:1800[\s\-]?\d{3}[\s\-]?\d{3,4}|0\d{2,4}[\s\-]\d{6,8})(?![\w])")


def deobfuscate(text):
    text = re.sub(r"\s*[\[\(]\s*at\s*[\]\)]\s*", "@", text, flags=re.I)
    return re.sub(r"\s*[\[\(]\s*dot\s*[\]\)]\s*", ".", text, flags=re.I)


def parse_mca(text):
    text = deobfuscate(text)
    directors = []
    for line in text.splitlines():
        din = re.search(r"(?<!\d)\d{8}(?!\d)", line)
        if not din:
            continue
        cells = [c.strip() for c in re.split(r"\t|\s{2,}|\|", line) if c.strip()]
        names = [c for c in cells if re.fullmatch(r"[A-Za-z][A-Za-z .']{3,60}", c)
                 and len(c.split()) >= 2
                 and not re.search(r"director|designat|secretary|officer|date|partner", c, re.I)]
        if names:
            directors.append({"name": names[0], "din": din.group()})
    return {"cin": sorted(set(CIN_RE.findall(text))),
            "llpin": sorted(set(LLPIN_RE.findall(text))),
            "emails": sorted(set(EMAIL_RE.findall(text))),
            "directors": directors}


def mca_step(name):
    print("\n[MCA] official registered email and directors with DIN (free MCA login, by you)")
    text = paste_block(
        f"  At {MCA} sign in, open View Company / LLP Master Data, look up "
        f"{name or 'the company'},\n  then select all on that page and copy it.")
    return parse_mca(text) if text.strip() else {}


# ---------------------------------------------------------------- data.gov.in
def data_gov(name):
    key = os.environ.get("DATA_GOV_IN_KEY")
    if not key or not name:
        return []
    url = "https://api.data.gov.in/resource/4dbe5667-7b6b-41d7-82af-211562424d9a"
    try:
        r = requests.get(url, params={"api-key": key, "format": "json", "limit": 5,
                                      "filters[CompanyName]": name.upper()},
                         timeout=30, headers={"User-Agent": UA})
        r.raise_for_status()
        return r.json().get("records", [])
    except (requests.RequestException, ValueError) as exc:
        # never print the exception text: it contains the URL with your key
        print(f"  data.gov.in lookup failed ({type(exc).__name__}).")
        return []


# ---------------------------------------------------------------- search APIs
def load_usage():
    try:
        return json.loads(USAGE_FILE.read_text())
    except (OSError, ValueError):
        return {}


def used(usage, provider, period):
    stamps = usage.get(provider, [])
    if period == "total":
        return len(stamps)
    size = {"month": 7, "hour": 13}[period]      # 2026-12 or 2026-12-25T09
    now = datetime.now().isoformat()[:size]
    return sum(1 for s in stamps if s[:size] == now)


def pick_provider():
    usage = load_usage()
    for provider, var in KEY_VARS.items():
        if not os.environ.get(var):
            continue
        if all(used(usage, provider, p) < cap for p, cap in LIMITS[provider].items()):
            return provider
        print(f"  {provider}: free allowance used up for now, not calling it.")
    return None


def record_use(provider):
    usage = load_usage()
    usage.setdefault(provider, []).append(datetime.now().isoformat(timespec="seconds"))
    USAGE_FILE.write_text(json.dumps(usage))


def search(query):
    """One search on the first provider that has a key and free allowance left."""
    provider = pick_provider()
    if not provider:
        return []
    key = os.environ[KEY_VARS[provider]]
    record_use(provider)      # counted before the call, so failures count too
    try:
        if provider == "serpapi":
            r = requests.get("https://serpapi.com/search.json", timeout=30, params={
                "engine": "google", "q": query, "gl": "in", "api_key": key})
            rows = [(x.get("title"), x.get("link"), x.get("snippet"))
                    for x in r.json().get("organic_results", [])]
        elif provider == "serper":
            r = requests.post("https://google.serper.dev/search", timeout=30,
                              headers={"X-API-KEY": key}, json={"q": query, "gl": "in"})
            rows = [(x.get("title"), x.get("link"), x.get("snippet"))
                    for x in r.json().get("organic", [])]
        elif provider == "brave":
            r = requests.get("https://api.search.brave.com/res/v1/web/search", timeout=30,
                             headers={"X-Subscription-Token": key}, params={"q": query})
            rows = [(x.get("title"), x.get("url"), x.get("description"))
                    for x in r.json().get("web", {}).get("results", [])]
        else:
            r = requests.get(key.rstrip("/") + "/search", timeout=30,
                             params={"q": query, "format": "json"})
            rows = [(x.get("title"), x.get("url"), x.get("content"))
                    for x in r.json().get("results", [])]
        if r.status_code != 200:
            print(f"  {provider} returned HTTP {r.status_code}.")
    except (requests.RequestException, ValueError) as exc:
        print(f"  {provider} search failed ({type(exc).__name__}).")
        return []
    return [{"title": t or "", "url": u, "snippet": s or ""} for t, u, s in rows[:10] if u]


def fetch_page(url):
    """Plain fetch that respects robots.txt and gives up at any block or challenge."""
    parts = urlparse(url)
    if parts.scheme not in ("http", "https"):
        return ""
    headers = {"User-Agent": UA}
    try:
        robots = requests.get(f"{parts.scheme}://{parts.netloc}/robots.txt",
                              headers=headers, timeout=8)
        if robots.status_code == 200:
            rules = RobotFileParser()
            rules.parse(robots.text.splitlines())
            if not rules.can_fetch(UA, url):
                return ""
        elif robots.status_code != 404:
            return ""
        r = requests.get(url, headers=headers, timeout=10, stream=True)
        if r.status_code != 200 or "text/html" not in r.headers.get("content-type", ""):
            return ""
        body = r.raw.read(1_000_000, decode_content=True).decode(r.encoding or "utf-8", "replace")
    except (requests.RequestException, OSError, LookupError):
        return ""
    if re.search(r"just a moment\.\.\.|verify you are (a )?human|cf-challenge", body, re.I):
        return ""
    body = re.sub(r"(?is)<(script|style).*?</\1>", " ", body)
    body = re.sub(r"(?i)<a[^>]+href=[\"'](?:mailto|tel):([^\"'?]+)[^>]*>", r" \1 ", body)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body))


GENERIC_WORDS = {"private", "limited", "pvt", "ltd", "llp", "india", "company", "the", "and",
                 "enterprises", "traders", "industries", "services", "solutions"}
DIN_WEB_RE = re.compile(
    r"([A-Z][A-Za-z.]+(?: [A-Z][A-Za-z.]*){1,3})[^0-9]{0,40}?\bDIN\b[\s:.\-#)(]{0,6}(\d{8})(?!\d)")


def extract_web(docs, gstin, name, max_pages=5):
    """Pull contacts, CIN and DIN candidates out of pages that are about this business."""
    words = [w for w in re.findall(r"[a-z0-9]+", (name or "").lower())
             if len(w) > 2 and w not in GENERIC_WORDS]
    found = {"emails": {}, "phones": {}, "directors": {}, "cin": {}, "pages_checked": []}
    fetched = 0
    # the business's own site first
    docs = sorted(docs, key=lambda d: not any(w in urlparse(d["url"]).netloc for w in words))
    seen = set()
    for doc in docs:
        url = doc["url"]
        if url in seen:
            continue
        seen.add(url)
        host = urlparse(url).netloc.lower().removeprefix("www.")
        own_site = any(w in host for w in words)
        text = f"{doc['title']} {doc['snippet']}"
        if fetched < max_pages:
            page = fetch_page(url)
            if page:
                fetched += 1
                text += " " + page
                found["pages_checked"].append(url)
        text = deobfuscate(text)
        about_them = own_site or gstin in text.upper() or (
            words and all(w in text.lower() for w in words))
        if not about_them:
            continue
        for email in EMAIL_RE.findall(text):
            email = email.strip(".").lower()
            domain = email.split("@")[1]
            if domain == host and not own_site:    # a directory site's own address
                continue
            if email.endswith((".png", ".jpg", ".webp", ".gif")):
                continue
            found["emails"].setdefault(email, url)
        # phone numbers on directory pages are usually the directory's own or unrelated
        if own_site or gstin in doc["snippet"].upper():
            for phone in PHONE_RE.findall(text):
                found["phones"].setdefault(re.sub(r"\s+", " ", phone.strip()), url)
        for person, din in DIN_WEB_RE.findall(text):
            found["directors"].setdefault(din, {"name": person, "source": url})
        for cin in CIN_RE.findall(text):
            found["cin"].setdefault(cin, url)
    for key in ("emails", "phones", "directors", "cin"):
        found[key] = dict(list(found[key].items())[:15])
    return found


def web_step(gstin, name, entity_type):
    if not pick_provider():
        print("\n[Web search] skipped: no search key set, or free allowance used up.")
        return {}
    print("\n[Web search] unverified contacts and director names")
    queries = [f'"{gstin}"']
    if name:
        queries.append(f'"{name}" contact email phone address')
        if entity_type in ("Company", "Firm or LLP"):
            queries.append(f'"{name}" directors DIN CIN')
    docs = []
    for q in queries:
        docs += search(q)
        time.sleep(1)
    return extract_web(docs, gstin, name)


# ---------------------------------------------------------------- main
def load_env():
    env = HERE / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if v.strip():
                    os.environ.setdefault(k.strip(), v.strip().strip("\"'"))


def report(rec):
    d, portal, mca, web = rec["decoded"], rec["gst_portal"], rec["mca_pasted"], rec["web_unverified"]
    print("\n" + "=" * 64)
    for label, value in [("GSTIN", d["gstin"]), ("PAN", d["pan"]), ("State", d["state"]),
                         ("Entity type (from PAN)", d["entity_type"])]:
        print(f"{label:24} {value}")
    print("\nGST portal (official)")
    for key, value in portal.items():
        print(f"  {key.replace('_', ' '):22} {value}")
    if not portal:
        print("  nothing captured")
    for row in rec["data_gov_in"]:
        print("\ndata.gov.in (official open data, may be out of date)")
        for key in ("CIN", "CompanyName", "CompanyStatus", "Registered_Office_Address"):
            print(f"  {key:22} {row.get(key, '-')}")
    if mca:
        print("\nMCA master data (pasted by you)")
        print(f"  CIN / LLPIN  {', '.join(mca['cin'] + mca['llpin']) or '-'}")
        print(f"  Email        {', '.join(mca['emails']) or '-'}")
        for x in mca["directors"]:
            print(f"  Director     {x['name']}  DIN {x['din']}")
    if web:
        print("\nFound on the web (NOT verified, open the source before relying on it)")
        for email, src in web["emails"].items():
            print(f"  email    {email}   <- {src}")
        for phone, src in web["phones"].items():
            print(f"  phone    {phone}   <- {src}")
        for cin, src in web["cin"].items():
            print(f"  CIN      {cin}   <- {src}")
        for din, x in web["directors"].items():
            print(f"  director {x['name']}  DIN {din}   <- {x['source']}")
        if not (web["emails"] or web["phones"] or web["cin"] or web["directors"]):
            print("  nothing matched")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("input", help="a GSTIN, or the path to a bill (PDF, PNG, JPG)")
    ap.add_argument("--portal", choices=["browser", "paste", "skip"], default="browser",
                    help="how to read the GST portal (default: browser, falls back to paste)")
    ap.add_argument("--name", help="business name, if you skip the portal")
    ap.add_argument("--mca", action="store_true", help="also paste an MCA master data page")
    ap.add_argument("--no-web", action="store_true", help="do not call any search API")
    ap.add_argument("--refresh", action="store_true", help="ignore the saved result")
    args = ap.parse_args()
    load_env()

    path = Path(args.input)
    if path.is_file():
        gstins = find_gstins(read_bill(path))
        if not gstins:
            sys.exit("No GSTIN with a correct check digit found. Type it in instead.")
        gstin = gstins[0]
        if len(gstins) > 1:
            print("GSTINs on this bill, in reading order (the seller's is usually first):")
            for i, g in enumerate(gstins, 1):
                print(f"  {i}. {g}  {decode(g)['state']}")
            pick = input("Which one? [1] ").strip() or "1"
            if not pick.isdigit() or not 1 <= int(pick) <= len(gstins):
                sys.exit("No such number.")
            gstin = gstins[int(pick) - 1]
    else:
        gstin = re.sub(r"[\s\-]", "", args.input).upper()
        if not is_valid(gstin):
            sys.exit(f"'{args.input}' is not a valid GSTIN (format or check digit is wrong).")

    RESULTS.mkdir(exist_ok=True)
    saved = RESULTS / f"{gstin}.json"
    if saved.exists() and not args.refresh:
        print(f"Saved result from {saved.name} (use --refresh to look again).")
        report(json.loads(saved.read_text()))
        return

    decoded = decode(gstin)
    print(f"{gstin}: {decoded['state']}, PAN {decoded['pan']}, {decoded['entity_type']}")
    portal, portal_text = portal_step(gstin, args.portal)
    name = portal.get("legal_name") or args.name
    if not name and not args.no_web:
        name = input("Business name, if you know it (Enter to skip): ").strip() or None
    records = data_gov(name)
    mca = mca_step(name) if args.mca else {}
    web = {} if args.no_web else web_step(gstin, name, decoded["entity_type"])

    rec = {"looked_up_at": datetime.now().isoformat(timespec="seconds"), "decoded": decoded,
           "gst_portal": portal, "gst_portal_page_text": portal_text,
           "data_gov_in": records, "mca_pasted": mca, "web_unverified": web}
    saved.write_text(json.dumps(rec, indent=2, ensure_ascii=False))
    report(rec)
    print(f"\nSaved to {saved}")


if __name__ == "__main__":
    main()
