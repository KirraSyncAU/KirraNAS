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

## Implemented vs documented

- **Implemented in `build-iso.sh`:** parameters + validation, ISO
  filename, volume label, boot-menu naming, icon copy, overlay
  manifest in the image, dry-run output. Covered by
  `tests/test_kirranas.py` (base-ISO overlay tests).
- **Documented, not yet consumed:** the portal/first-boot reading
  `iso-overlay.json` to auto-open/auto-install `--default-app` and
  brand the landing page with `--app-icon`. Until that lands, an app
  ISO boots as KirraNAS with the app available in the App Store
  Default section (user choice), and the manifest is the contract.

## Rules

- Fix boot/DHCP/installer bugs **once in the base**; every app ISO
  inherits them. Never patch an app ISO separately.
- App ISOs keep KirraNAS credit: founder/concept/project management
  Rasel Mahmud; developers Ashi + Arizrah; KirraSyncAU@gmail.com.
- Release hold applies to every ISO until the 32-bit hardware test
  passes (DHCP IP, login, portal, static IP, btrfs import).
