# Fetch company details by GST number

A Python script that takes a GSTIN, or a GST bill (PDF or image), and collects what is available about the business from public and official sources.

No AI or LLM tools are used. Every captcha and login is done by you.

## What you get

| Field | Source | Your part |
|---|---|---|
| State, PAN (characters 3 to 12), entity type, check digit | The GSTIN itself | none |
| Legal name, trade name, status, constitution, taxpayer type, registration date, address | GST portal, Search Taxpayer | type the captcha |
| Return filing dates | GST portal, Show Filing Table (kept in the saved page text) | click it |
| Proprietor, director or promoter names | GST portal, only when signed in with a GST login | sign in, use `--portal paste` |
| Registered email, directors with DIN, CIN / LLPIN | MCA master data (companies and LLPs) | free MCA login, `--mca` |
| CIN, registered office, company status | data.gov.in company master data | free API key (optional) |
| Other emails, phone numbers, director names | Web search results and company pages | free search key; **unverified** |

### Not available

- Other businesses' bills, invoices or the contents of their GST returns. These are private.
- Phone numbers from an official free source (none found). Web results are the only option.
- Email or directors from MCA for a proprietorship or ordinary partnership, since MCA covers only companies and LLPs.

## Set up

On macOS:

```bash
brew install tesseract poppler        # only for images and scanned PDFs
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install playwright && playwright install chromium   # optional browser mode
cp .env.example .env                  # add any keys you have
```

## Usage

```bash
python3 gst_lookup.py <GSTIN>                  # by GST number
python3 gst_lookup.py bill.pdf --mca           # from a bill, plus the MCA paste step
python3 gst_lookup.py <GSTIN> --portal paste   # paste the portal page, no Playwright needed
python3 gst_lookup.py <GSTIN> --portal skip --name "Business name"
```

| Option | What it does |
|---|---|
| `--portal browser\|paste\|skip` | How to read the GST portal (default `browser`) |
| `--name` | Business name, if you skip the portal |
| `--mca` | Also paste an MCA master data page |
| `--no-web` | Do not call any search API |
| `--refresh` | Ignore the saved result |

Results are saved in `results/`. A second lookup of the same GSTIN uses the saved file and costs no searches.

## Search keys

All keys are optional and go in `.env`, which git ignores: `SERPAPI_KEY`, `SERPER_KEY`, `BRAVE_KEY`, `SEARXNG_URL`, `DATA_GOV_IN_KEY`. See [search_apis.md](search_apis.md) for the options and their limits.

The script counts its own searches in `usage.json` and stops short of each allowance: SerpApi 240 a month and 45 an hour, Serper 2,400 in total, Brave 900 a month. A lookup uses at most 3 searches. The counter cannot see searches made with the same key elsewhere. Brave bills a card beyond its monthly credit, so set a spending limit there if you use it.

## Testing status

Tested offline: check digit, PAN and state decoding, reading a GSTIN from a generated PNG, scanned PDF and text PDF, parsing of sample portal and MCA text, contact extraction from made-up search results, the hourly search cap, and the command line.

**Not yet tested against live services:** the GST portal, MCA, data.gov.in and the search APIs. The browser mode was checked only with a stand-in. If a field comes out wrong, the full portal page text is in the saved JSON.

## Personal data

Director names, emails and phone numbers are personal data. Use them only for a fair business reason.

## License

MIT. See [LICENSE](LICENSE).
