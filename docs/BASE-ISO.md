# One base KirraNAS ISO, app overlays

Rasel, 30 Dec 2026: *"Probably keep one base kirranas iso to be used
for other app iso when you create."*

There is **one** ISO builder — `build-iso.sh` in this repo — and one
base image. An app ISO (KirraWatch, KirraNVR, KirraBackup & Sync, …)
is the same base with overlay parameters, never a forked builder or a
copied script.

## Base ISO (default, unchanged)

```bash
sudo bash ./build-iso.sh --arch=i386  --version=0.3.5.7   # 32-bit NAS
sudo bash ./build-iso.sh --arch=amd64 --version=0.3.5.7   # 64-bit, BIOS+UEFI
# -> kirranas-0.3.5.7-i386.iso / kirranas-0.3.5.7-amd64.iso
```

32-bit uses Debian bookworm (trixie dropped i386), no Docker; 64-bit
uses trixie with Docker. Both bake in DHCP
(`20-kirranas-dhcp.network` + `10-kirranas.preset` enabling
networkd/resolved/wait-online), the graphical installer, Gatekeeper
SSO and the first-boot wizard. No default credentials.

## App overlay parameters (implemented)

```bash
sudo bash ./build-iso.sh --arch=amd64 --version=0.5.3 \
  --app-name=KirraWatch --app-slug=kirrawatch \
  --app-icon=assets/kirrawatch-icon.png \
  --default-app=kirrawatch --app-port=9443
# -> kirrawatch-0.5.3-amd64.iso
```

| Parameter | Default | Effect |
|---|---|---|
| `--app-name` | `KirraNAS` | Boot-menu title/entries (isolinux + GRUB) |
| `--app-slug` | `kirranas` | ISO filename + volume label (`KIRRAWATCH`) |
| `--app-icon` | none | Copied to `/opt/kirranas/assets/app-icon.<ext>` in the image; build fails if the file is missing |
| `--default-app` | none | Recorded in the overlay manifest (app to open/install first) |
| `--app-port` | `8768` | Recorded in the overlay manifest |

Every ISO carries the overlay manifest at
`/etc/kirranas/iso-overlay.json` (mirrored to
`/opt/kirranas/iso-overlay.json`):

```json
{"app_name": "KirraWatch", "app_slug": "kirrawatch",
 "default_app": "kirrawatch", "app_port": 9443,
 "base": "kirranas", "version": "0.5.3", "arch": "amd64"}
```

Environment equivalents: `KIRRA_APP_NAME`, `KIRRA_APP_SLUG`,
`KIRRA_APP_ICON`, `KIRRA_DEFAULT_APP`, `KIRRA_APP_PORT`.
`--dry-run` prints the resolved overlay without building.

## Implemented (portal consumes the manifest)

- **Implemented in `build-iso.sh`:** parameters + validation, ISO
  filename, volume label, boot-menu naming, icon copy, overlay
  manifest in the image (now including `default_app_version` from
  `apps/<default-app>/VERSION`), dry-run output.
- **Implemented in the portal (`app.py`, 31 Dec 2026):** first boot /
  portal startup reads `/etc/kirranas/iso-overlay.json`
  (`iso_overlay()` / `overlay_default_app_id()`). When `default_app`
  names a bundle, that app is **default-installed once** in the
  background with task-bar progress (native systemd where it has a
  native install, e.g. KirraNVR; Docker otherwise), is **visible in
  the left menu and on the dashboard**, opens through the Gatekeeper
  (Continue with KirraNAS SSO, or the app's own login/setup), and
  brands the login page, web-app manifest and `/app-icon` with
  `--app-name` / `--app-icon`. Uninstalling it is respected (it never
  reinstalls itself), as is opting out with config
  `default_apps_install=false` or `overlay_default_app_install=false`.
- **Plain KirraNAS ISO unchanged:** `default_app` is empty, so nothing
  above fires — KirraNVR in particular stays App Store chosen-only
  with no left-menu entry on plain KirraNAS (Rasel, 30 Dec 2026).
  Covered by `tests/test_iso_overlay_kirranvr.py` and
  `tests/test_default_apps.py`.

## KirraNVR ISO (amd64)

KirraNVR's own brand/logo, base KirraNAS + KirraNVR default-installed:

```bash
sudo bash ./build-iso.sh --arch=amd64 --version=0.3.15 \
  --app-name=KirraNVR --app-slug=kirranvr \
  --app-icon=assets/kirranvr-icon.svg \
  --default-app=kirranvr --app-port=8770
# -> kirranvr-0.3.15-amd64.iso   (volume label KIRRANVR)
```

- The KirraNVR **server 0.3.15 is embedded** in the image
  (`apps/kirranvr/app.py`, version-stamped `apps/kirranvr/VERSION`,
  camera icon asset) and baked to
  `/opt/kirranas/apps/kirranvr`, so the native install works
  **offline** — no GitHub download. `ffmpeg` (+ `avahi-utils`,
  `libpam0g`) is in the app-ISO package list.
- `--app-icon` defaults to `assets/kirranvr-icon.svg` (the KirraNVR
  camera icon) for `--default-app=kirranvr` if not given.
- **Windows Desktop Agent: Setup EXE + MSI only** (agent 0.3.7:
  `KirraNVRAgent-Setup-0.3.7.exe` 144,779,265 B, SHA256
  `8d240454…d323b9`; `KirraNVRAgent-0.3.7.msi` 155,279,360 B, SHA256
  `98fecf4d…a1aef`). The installers are not in git and are never
  faked. If the real files are present at build time
  (`KIRRA_AGENT_DOWNLOADS_DIR`, or `apps/kirranvr/downloads/`), the
  builder size+SHA256-verifies them (build fails on mismatch) and
  bakes them to `/opt/kirranvr/downloads/` in the image. If absent,
  the ISO still builds and KirraNVR's Sources → Desktop Agents card
  says plainly the agent is **not hosted on this KirraNVR yet** and
  to place the files in `/opt/kirranvr/downloads/` (the native unit
  sets `KIRRANVR_DOWNLOADS_DIR` there; `<KirraNVR home>/downloads`
  and `/srv/kirranvr/downloads` are also searched). No build kit is
  served or baked. See `apps/kirranvr/downloads/README.md`.
- Dry-run first on any host:
  `bash ./build-iso.sh --dry-run --arch=amd64 --version=0.3.15 --app-name=KirraNVR --app-slug=kirranvr --app-icon=assets/kirranvr-icon.svg --default-app=kirranvr --app-port=8770`
  prints the overlay, embedded version, ffmpeg and whether each
  agent installer is present-verified / present-BAD / absent.

## Rules

- Fix boot/DHCP/installer bugs **once in the base**; every app ISO
  inherits them. Never patch an app ISO separately.
- App ISOs keep KirraNAS credit: founder/concept/project management
  Rasel Mahmud; developers Ashi + Arizrah; KirraSyncAU@gmail.com.
- Release hold applies to every ISO until the 32-bit hardware test
  passes (DHCP IP, login, portal, static IP, btrfs import).
