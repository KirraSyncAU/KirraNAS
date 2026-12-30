# Installing KirraNAS — both ways

KirraNAS OS is a KirraSyncAU product, conceived and led by Rasel Mahmud
(Founder — concept, vision, project direction) and developed by the
KirraSyncAU engineering team (Ashi and Arizrah, AI development assistants).
Copyright contact: KirraSyncAU@gmail.com. No limitations, no subscription.

There are **two ways to install from the KirraNAS ISO**, plus a third way
if you already run Debian/Ubuntu:

| Way | Best for | What you see |
|---|---|---|
| **A. Graphical installer in the live portal** (recommended) | Most people | Boot Live, open the portal in a browser, click **Install KirraNAS to disk**, follow the 5-step wizard with visual disk/partition bars and a progress bar |
| **B. Direct install from the boot menu** | No second computer/browser handy, or you prefer the console | Choose **Install KirraNAS to disk** in the boot menu, answer the console prompts on the machine itself |
| **C. Curl installer on existing Debian/Ubuntu** | A machine/VM that already runs Debian, Ubuntu or Mint | One command, no ISO needed |
| **Windows (Hyper-V / WSL)** | Trying KirraNAS on a Windows PC | Hyper-V VM with the ISO + External switch — full guide: [WINDOWS-HYPERV-WSL.md](WINDOWS-HYPERV-WSL.md). WSL is trial-only, never for storage pools |

Both ISO ways install the same KirraNAS, ask the same safety questions
(which disk, type `ERASE <disk>`, hostname, admin account), and never
touch your other (pool/data) disks. The only disk erased is the one you
choose and confirm by model + serial.

> **Before you start — read this once**
> - **Backup first.** The disk you choose is **completely erased**.
> - Check the disk **model + serial** on the summary/prompt against the
>   physical disk you mean to erase. Same-size disks look identical.
> - Data pool disks are not touched — but if a disk holds data you need,
>   do not select it.
> - Write the ISO to USB (e.g. Rufus, balenaEtcher, or `dd`), boot the
>   NAS from USB (BIOS/UEFI boot menu key — often F12, F8, Esc or Del).
> - 64-bit (amd64) is the full-featured install. 32-bit (i386) installs
>   NAS-only mode: storage, shares, users, Directory/AD and native Kirra
>   apps work; Docker/App Store do not (Docker needs 64-bit). The
>   installer tells you which mode you are getting.
> - The live-portal, Step 1 and Step 2 pictures below are **real
>   screenshots** from a 32-bit NAS install (25 Dec 2026), with disk
>   serials blacked out for privacy. Steps 3–5 and the boot-menu/console
>   pictures are labelled illustrations with sample data until real
>   screenshots replace them; your disks, serials and IP will differ.

---

## Way A — Graphical installer from the live portal (recommended)

### A1. Boot Live and open the portal

1. Boot from the KirraNAS USB. The boot menu appears for 10 seconds —
   choose **Live KirraNAS**, or just let it auto-boot Live.

   ![Boot menu: Live KirraNAS / Install KirraNAS to disk / Live (failsafe)](install-boot-menu.svg)

   *Boot menu (illustration, sample data). Live is the default; Install
   is Way B below; failsafe is for hardware that will not boot normally.*

2. Wait for the console banner. It shows the machine's IP address and
   portal address, e.g. `https://192.168.11.139:8768/`, and the
   temporary live login. If the screen sits at boot messages, press
   **Ctrl+Alt+F2** to switch to the login console.
3. On any computer/phone on the same network, open that portal address.
   Accept the certificate warning once (self-signed on your home
   network; set up a real certificate later in Remote Access).
4. Sign in with the temporary live account from the banner. You are in
   **LIVE MODE** — nothing is installed yet and changes are lost on
   reboot. That is normal; try things out, check your disks are seen.

### A2. Start the graphical installer

The portal desktop shows a gold banner:

![Live portal on a real 32-bit NAS: LIVE MODE banner with Install KirraNAS to disk button](install-real-live.svg)

*Real screenshot: live portal on a 32-bit NAS (note the “32-bit
NAS-only” badge). The gold LIVE MODE banner is at the top; installed
systems never show it.*

Click **💾 Install KirraNAS to disk**. The step-by-step wizard opens as a
full window with 5 steps across the top. You can go Back at any point
before the final Install — nothing is erased until step 5.

### A3. Step 1 — Choose disk

![Step 1 choose disk on a real NAS: five internal disks plus the Ventoy USB, serials redacted](install-real-step1.svg)

*Step 1 — real screenshot (serials blacked out). Five internal disks
and the Ventoy USB install media at the bottom. In this screenshot the
USB still looked selectable — that bug is fixed: Ventoy/live and USB
disks are now greyed out with a “live install media — cannot erase” /
“USB disk — not selectable” badge, in the wizard and the console
installer.*

- Every disk is a card: device (`/dev/sda`), **model, serial, size**,
  and a **visual bar of its current partition layout**.
- Pick the disk KirraNAS will live on. A small SSD is ideal for the
  system; keep big disks for your data pool.
- The USB install media is listed but **cannot be chosen** — Ventoy
  media (partition label `Ventoy`), any disk backing the live system,
  and USB disks generally are greyed out in the live installer.
  Install to an internal disk.
- Disks that belong to an existing pool are labelled (e.g. “part of an
  existing btrfs pool”, as in the screenshot) — leave them unselected
  and they will not be touched. A disk with no partitions shows
  “No partitions found (blank disk)”; a partitioned disk shows its
  current layout bar (e.g. `/dev/sdb` above).
- Click **Next**.

### A4. Step 2 — Partitioning (guided)

![Step 2 guided partitioning on a real NAS: whole disk selected, swap 0, proposed layout bar](install-real-step2.svg)

*Step 2 — real screenshot: Guided whole disk selected for `/dev/sda`,
swap 0, and the proposed-layout bar (EFI System 537 MB → BIOS boot
4 MB → KirraNAS system fills the disk). The step pills at the top
show where you are: 1 Choose disk ✓ → 2 Partitioning → 3 Hostname &
admin → 4 Summary → 5 Install.*

- **Guided whole disk (recommended):** EFI boot partition + KirraNAS
  system fills the disk. One click, nothing to calculate.
- **Manual sizes:** set the system size in GB (minimum 12 GB), an
  optional data partition (rest of disk / fixed GB / none) mounted at
  `/srv/data`, and optional swap.
- The **proposed-layout bar previews the exact result** and updates as
  you change sizes. Over-size combinations are blocked with a warning.
- Click **Next**.

### A5. Step 3 — Hostname & admin

![Step 3 hostname and admin account with password eye toggles](install-step3-admin.svg)

*Step 3 (illustration, sample data).*

- **Hostname:** the NAS name on your network, e.g. `kirranas`.
- **Admin username + password** (eye 👁 toggles to check typing, repeat
  to confirm, strength hint shown). This account is your portal login,
  SMB share login and sudo account after reboot — make the password
  strong and keep it safe. There is no default password.
- Click **Next**.

### A6. Step 4 — Summary and typed ERASE

![Step 4 summary: disk model and serial, layout, type ERASE to enable Install](install-step4-summary.svg)

*Step 4 (illustration, sample data).*

- Check the summary carefully: **disk model + serial + size**, hostname,
  admin username, and the layout bar/table.
- Read the erase warning. **Everything on that disk is permanently
  erased.** Other disks are not touched.
- Type exactly `ERASE /dev/<disk>` (for example `ERASE /dev/sda`) to
  enable the **Install** button. This deliberate typing is the safety
  lock — the installer cannot erase anything without it.
- Click **Install now**.

### A7. Step 5 — Install progress, then reboot

![Step 5 install progress bar, stage and live log](install-step5-progress.svg)

*Step 5 (illustration, sample data).*

- A **progress bar, current stage and live log** show partitioning →
  formatting → copying system → bootloader → admin account. Progress
  also appears in the bottom task bar. Do not power off during install.
- If something fails, the log shows the exact error and you can go back
  to the summary and retry — a failed install before partitioning
  erases nothing.
- On the **Done** screen: remove the USB install media, then click
  **Reboot now** (or reboot later yourself).
- After reboot, open `https://<machine-ip>:8768` (the banner on the
  console shows the address) and sign in with the admin account you
  created in step 3. The LIVE MODE banner is gone — you are installed.
- First jobs in the portal: create users → create a storage pool →
  add shares → install apps → set up backup. The in-portal **❓ Help**
  walks through each one.

---

## Way B — Install directly from the boot menu (console)

Use this when you have no second device for the browser, or you simply
prefer answering prompts on the machine itself. It is the same installer
engine, whole-disk guided.

1. Boot from the KirraNAS USB and, in the boot menu, choose
   **Install KirraNAS to disk (erases chosen disk only)** with the arrow
   keys + Enter. (BIOS/legacy and UEFI menus show the same choices; the
   menu waits 10 seconds, then auto-boots Live — so choose promptly, or
   reboot and choose again.)

   ![Boot menu with Install KirraNAS to disk highlighted](install-boot-menu.svg)

   *Boot menu (illustration, sample data).*

2. The machine boots and the console installer lists every disk with
   model, serial and size, then prompts you step by step:

   ![Console installer prompts: disk, ERASE confirmation, hostname, admin](install-console.svg)

   *Console prompts (illustration, sample data).*

   ```text
   Install to disk (e.g. sda, /dev/sda, /dev/nvme0n1): /dev/sda
   The chosen disk will be COMPLETELY ERASED. Pool/data disks you do
   not choose are not touched.
   Type exactly: ERASE /dev/sda   to continue: ERASE /dev/sda
   Hostname [kirranas]: kirranas
   Admin username to create (sudo, portal + SMB login) [admin]: admin
   Admin password: ********
   ```

   - **Disk:** type `sda` or `/dev/sda` (either works). Wrong entries
     re-prompt with an explanation instead of exiting; the USB install
     media is refused.
   - **ERASE confirmation:** type exactly `ERASE /dev/<disk>` after
     checking the model/serial shown. A mismatch re-prompts (3 tries,
     then it aborts with nothing changed). Ctrl+C cancels safely before
     partitioning.
   - **Hostname / admin:** press Enter for the defaults in brackets, or
     type your own. The admin password is asked twice and not shown.
3. The installer partitions (guided whole disk: EFI boot + system),
   copies KirraNAS, installs the bootloader and creates your admin,
   printing each stage as it goes.
4. When it finishes: remove the USB media and reboot.
5. Open `https://<machine-ip>:8768` (address on the console banner) and
   sign in with your new admin account.

> **Already booted Live?** You do not need to reboot to use the console
> installer: in the live portal open **Shell**, or on the console
> (Ctrl+Alt+F2), run:
>
> ```bash
> sudo kirranas-install
> ```
>
> Same prompts as above. (The graphical Way A is still the easier path.)

---

## Way C — Existing Debian/Ubuntu/Mint (no ISO)

On a machine or VM that already runs Debian, Ubuntu or Mint:

```bash
curl -fsSL https://raw.githubusercontent.com/KirraSyncAU/KirraNAS/main/install.sh | sudo bash
```

![Way C shell output: installer progress, Portal answering, KirraNAS installed with dashboard address](install-wayc-shell.svg)

*Way C shell output (illustration, sample address). What success looks
like: each stage prints `==> …`, the installer proves the portal is
answering (`Portal answering on https://127.0.0.1:8768/`), and it ends
with `KirraNAS installed.` plus your Dashboard address, service and
log commands. Optional upstream panel addresses appear only if you
explicitly opted in with `--with-panels`. If the portal does not answer,
the installer fails loudly with status/log commands instead of
claiming success.*

Then open `https://<your-nas>:8768` and sign in with your Linux account.
Re-running the same command repairs/upgrades in place and preserves
config and data. Add `--dry-run` to preview or `--uninstall` to
remove. Optional upstream panels (CasaOS/Webmin) are not installed by
default; `--with-panels` is a legacy opt-in only and `--no-panels`
is accepted as the default.

---

## Way D — Proxmox LXC

On your Proxmox host, as root, the creator script makes a Debian LXC,
installs KirraNAS inside it and sets up your `netadmin` account
(one-time temporary password, forced reset at first login):

```bash
curl -fsSL -o /root/kirranas-lxc-create.sh \
  https://raw.githubusercontent.com/KirraSyncAU/KirraNAS/main/scripts/kirranas-lxc-create.sh
bash /root/kirranas-lxc-create.sh
```

Full guide — privileged vs unprivileged, networking/discovery, and the
optional support account — in [LXC.md](LXC.md).

---

## Way E — Docker (try the portal anywhere)

On any Linux/Windows/macOS machine with Docker installed, run the
KirraNAS portal in a container — no ISO, no changes to the host OS:

```bash
git clone https://github.com/KirraSyncAU/KirraNAS.git
cd KirraNAS
cp config.example.json config.json
docker compose up -d --build
```

Then open `https://<host>:8768`, accept the self-signed certificate
once, and create your admin account on the first-run setup page
(no default password). Stop it with `docker compose down`; update
with `git pull && docker compose up -d --build`.

**Honest limits:** Docker mode is for trying/evaluating the portal and
File Manager over the folders you mount (`./srv` on the host). Host
disks/pools, Samba/NFS shares, users and App Store installs need
KirraNAS on the host OS — use Way A, B, C or D for a real NAS.
Full guide: [DOCKER.md](DOCKER.md).

---

## After installing (all ways)

1. **Sign in** at `https://<machine-ip>:8768` with your admin account.
2. **Reserve the IP** in your router (DHCP reservation) so the NAS
   address never changes — app sign-in URLs stay stable. (If it does
   change, KirraNAS repairs app addresses itself; no reinstall.)
3. **Users** → create an account per family member.
4. **Storage** → create your pool from the data disks (typed
   confirmation; this formats those disks — backup first).
5. **Shares** → share folders to Windows/Mac/Linux.
6. **App Store** → install bundles (KirraOffice, KirraPhotos, KirraNVR,
   KirraBackup…). Nothing is installed by default; you choose. Every
   app opens behind the KirraNAS sign-in choice (gatekeeper) over
   HTTPS, with Docker-or-native install choice where supported.
7. **Backup** → set up KirraBackup & Sync before you rely on the NAS.
8. **Security** → My Profile: enable 2FA/passkey; Settings → Remote
   Access for Tailscale/Cloudflare/real SSL. Never port-forward the
   portal or app HTTP ports.

## Troubleshooting install

- **Boot menu never appears / boots straight to Live:** the menu waits
  10 seconds then auto-boots Live. Reboot and press arrow keys promptly,
  or just use Way A from the live portal — same result.
- **Machine boots its old OS, not USB:** use the BIOS/UEFI boot-menu key
  (F12/F8/Esc/Del) and pick the USB; on very old 32-bit hardware choose
  the legacy/BIOS USB entry.
- **Console stuck at boot messages, no login/banner:** press
  **Ctrl+Alt+F2**. The banner shows IP, portal address and live login.
- **Portal address does not load:** same network? Correct IP from the
  banner, port `8768`, `https://` (not http). Accept the self-signed
  certificate warning once.
- **Installer says disk is the live/install media:** you picked the USB.
  Choose an internal disk instead.
- **Typed ERASE but Install stays disabled / mismatch:** type it exactly
  as shown, e.g. `ERASE /dev/sda` — capital ERASE, one space, full disk
  name.
- **Wrong disk selected:** before typing ERASE, just go Back (Way A) or
  Ctrl+C (Way B). Nothing is erased until the confirmation + install
  actually starts.
- **32-bit machine:** expect NAS-only mode (no Docker/App Store) with a
  clear notice in the portal. Storage, shares, Directory/AD, native
  Kirra apps (KirraNVR, KirraPhotos viewer+archive, PikiStudio) work.

Full user guide: [HELP.md](HELP.md) (mirrors the in-portal ❓ Help).
ISO build details: [ISO.md](ISO.md).


### Installer failed: `u: unbound variable` (0.3.5.1 ISO, fixed in newer builds)
Live-patch without waiting for a new ISO — in the live portal Shell (or console), run:
`sudo sed -i 's/systemctl enable "$u"/systemctl enable "\$u"/' /usr/local/sbin/kirranas-install`
then re-run the graphical installer (Back to summary & retry). To skip UEFI on an old BIOS/32-bit NAS in newer builds choose **BIOS / legacy only** in Step 2 (console: answer `bios` at the Bootloader prompt); on the old ISO the UEFI step is harmless once patched (`|| true`).

### Installer failed: `grub-install: not found` / `update-grub: not found` (0.3.5.1 ISO, fixed in newer builds)
The 0.3.5.1 ISO shipped `grub-common` only, so the bootloader tools did not
exist in the live system or the copied target. **No new ISO needed** — in the
live portal Shell (or console), install them into the live system, then
Back to summary & retry (the copy carries them to the target disk):
`sudo apt-get update && sudo apt-get install -y grub-pc grub2-common`
Newer ISOs include `grub-pc`, `grub-pc-bin` and `grub2-common` on both
architectures (amd64 also `grub-efi-amd64`), and the installer now checks
for the tools *before* partitioning and tries this install automatically,
failing with the disk untouched if it cannot.

### Installer failed at 85%: `no BIOS Boot Partition` (legacy BIOS, fixed in 0.3.5.4)
`grub-install: warning: this GPT partition label contains no BIOS Boot
Partition; embedding won't be possible` — the BIOS boot (ef02) partition
was created last and the system partition, rounded up to whole MiB, took
the space reserved for it, so legacy GRUB had nowhere to embed. Fixed in
0.3.5.4: EFI System → 4 MiB BIOS boot (created second, verified before
formatting) → system/data/swap, with GPT/alignment space reserved.
**Use the 0.3.5.4 ISO and re-run the installer** on the same disk (it
will be erased again; other disks are not touched). No live patch —
the partition layout itself has to be recreated.

### Installed system boots with no IP: `waiting for network/DHCP` (fixed after 0.3.5.4)
Installs from the 0.3.5.4 ISOs (32-bit and 64-bit) could complete and
then boot with no network address, so the portal never came up. Live
mode gets DHCP from live-config at runtime, but that configuration
only existed in the live overlay — the installed system had no
network configuration at all. Fixed in the installer (systemd-networkd
DHCP written into the installed system) and in `install.sh`.

**No reinstall needed.** Log in on the console with the admin user
created during installation, then:

```bash
sudo dhcpcd        # immediate DHCP address (check with: ip -br a)
curl -fsSL https://raw.githubusercontent.com/KirraSyncAU/KirraNAS/main/install.sh | sudo bash
```

The curl update makes DHCP permanent (and brings the portal to the
latest version). Then open `https://<ip-shown>:8768`.
