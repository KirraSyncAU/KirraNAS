# Vendored dependencies (offline first load)

These files are vendored so PikiStudio loads with zero external requests —
no CDN is needed on first load, and the service worker precaches them for
fully offline use afterwards.

| File | Upstream | Version | Licence |
|---|---|---|---|
| `tailwind-3.4.17.js` | Tailwind CSS Play CDN build (tailwindlabs/tailwindcss) | 3.4.17 | MIT — `../LICENSES/tailwind-LICENSE.txt` |
| `lucide-0.460.0.min.js` | Lucide icons UMD build (lucide-icons/lucide) | 0.460.0 | ISC — `../LICENSES/lucide-LICENSE.txt` |
| `fonts.css` | Inter variable font, latin + latin-ext subsets, embedded as base64 woff2 | Inter v21 (Google Fonts build) | SIL OFL 1.1 — `../LICENSES/inter-OFL.txt` |

The font is embedded as base64 text inside `fonts.css` (instead of binary
`.woff2` files) so the whole app shell stays plain UTF-8 and can be pushed
and mirrored as text. Other scripts (non-latin) fall back to the device
system font, as before.
