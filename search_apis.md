# Free search APIs (checked 25 December 2026)

**Use SerpApi.** Its free allowance renews every month, it returns Google results, and 250 searches is
about 80 lookups. Serper is the backup.

| API | Free allowance | Card | Notes | Used by the script |
|---|---|---|---|---|
| [SerpApi](https://serpapi.com/pricing) | 250 searches a month, 50 an hour | not stated | Google results | yes |
| [Serper](https://serper.dev/) | 2,500 queries | no | Google results. The page does not say it renews, so treat it as one-time | yes |
| [Brave Search API](https://api-dashboard.search.brave.com/documentation/pricing) | $5 credit a month (1,000 requests) | not stated | $5 per 1,000 after that. Own index | yes |
| [SearXNG](https://docs.searxng.org/dev/search_api.html) | unlimited on your own server | no | Open source. You host it and switch JSON output on. Its upstream engines can block it | yes |
| [SearchApi](https://www.searchapi.io/pricing) | 100 searches, trial | page contradicts itself | Too small to rely on | no |
| [Tavily](https://docs.tavily.com/documentation/api-credits) | 1,000 credits a month | no | Built for AI apps | no |
| [Exa](https://exa.ai/pricing?tab=api) | $10 credit a month (up to 2,500 lite searches) | may ask to verify | Built for AI apps | no |

## Not options

| API | Why |
|---|---|
| [Google Custom Search JSON API](https://developers.google.com/custom-search/v1/overview) | Closed to new customers; ends 1 January 2027 |
| [Bing Search APIs](https://learn.microsoft.com/da-dk/lifecycle/announcements/bing-search-api-retirement) | Retired August 2025 |
| DuckDuckGo | I found no official web search API. Libraries that scrape it get blocked and were left out |
| [Mojeek](https://www.mojeek.com/services/search/web-search-api/) | No lasting free tier; £2 per 1,000, card required |

## GST lookup APIs (not searches)

Third-party services give legal name, trade name and address without a captcha, but their free amounts are
one-off: [gstinapi.in](https://www.gstinapi.in/free-gst-api) up to 75 lookups,
[gstincheck.co.in](https://gstincheck.co.in/pricing.html) 20. The script does not use them.
