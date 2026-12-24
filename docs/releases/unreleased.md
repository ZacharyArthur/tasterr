# Unreleased

## Seasonal anime

Open **Anime** beside Search to browse past, current, and upcoming seasons
from MyAnimeList via Tenrai. Titles are ranked by member count and show the
member score when available. Filter by format or look for the **Continuing**
label on returning shows. Home discovery filters do not hide titles here.

Select a title to open its details and use the existing request flow. If
Tasterr cannot identify it reliably, Search opens with the title filled in.
No MyAnimeList account, API key, or new setting is required.

## Upgrade notes

- If you restrict outbound HTTPS, allow the server to reach `api.tenrai.org`
  for the catalog and `raw.githubusercontent.com` for Fribb's title mappings.
- Browsers fetch posters from `https://cdn.myanimelist.net`. The host sees the
  viewer's IP address and requested poster. Tasterr omits the referrer.
  If your reverse proxy sets a Content Security Policy, allow that origin
  only in `img-src`.

See [Seasonal anime configuration](../CONFIGURATION.md#seasonal-anime) for
cache behavior and proxy logging guidance.
