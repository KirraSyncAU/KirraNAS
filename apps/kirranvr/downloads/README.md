# KirraNVR Windows Desktop Agent downloads (EXE / MSI only)

KirraNVR server 0.3.15 is embedded in KirraNAS (`apps/kirranvr/`) so the
native install works offline. The Windows Desktop Agent is offered as the
ready **Setup EXE and MSI only** — no build kit is served by the app.

The installers are large (~145–155 MB each) and are **not in git** and not
faked. Until an admin places the real files, KirraNVR's
Sources → Desktop Agents card says plainly that they are not hosted on
this KirraNVR yet and where to place them.

Place the real files in **`/opt/kirranvr/downloads/`** on the server
(the native systemd unit sets `KIRRANVR_DOWNLOADS_DIR` to that folder;
`<KirraNVR home>/downloads` and `/srv/kirranvr/downloads` are also
searched), with exactly these names, sizes and SHA256:

| File | Bytes | SHA256 |
|---|---|---|
| `KirraNVRAgent-Setup-0.3.7.exe` | 144,779,265 | `8d24045473342fcdc6ebcdc8dd368ff7a347c2ed9a558c15652105ea27d323b9` |
| `KirraNVRAgent-0.3.7.msi` | 155,279,360 | `98fecf4d28fde3ab30ffe49617472aed33f436ce345e8166aac697c4d3ba1aef` |

KirraNVR verifies size + SHA256 before serving (admin-only download,
Range/resume). A file that does not match is not served as the agent.

To bake the installers into a KirraNVR ISO instead, put the verified
files in this folder (or point `KIRRA_AGENT_DOWNLOADS_DIR` at the folder
holding them) before running `build-iso.sh --default-app=kirranvr`;
the builder hash-verifies them and copies them to
`/opt/kirranvr/downloads/` in the image, and fails the build on a
mismatch. See `docs/BASE-ISO.md`.

Concept, idea and project management — Rasel Mahmud (founder);
developers Ashi + Arizrah. KirraSyncAU@gmail.com
