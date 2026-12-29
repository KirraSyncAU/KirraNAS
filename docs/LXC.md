# KirraNAS in a Proxmox LXC

Concept, idea, product vision and project management — Rasel Mahmud
(founder, KirraSyncAU). Developers: Ashi + Arizrah. KirraSyncAU@gmail.com

Run KirraNAS inside a Debian LXC on Proxmox instead of a full VM or
bare metal. The creator script does everything in one go: creates the
container, installs KirraNAS inside it, and sets up your admin account.

## Quick start

On your **Proxmox host**, as root:

```bash
curl -fsSL -o /root/kirranas-lxc-create.sh \
  https://raw.githubusercontent.com/KirraSyncAU/KirraNAS/main/scripts/kirranas-lxc-create.sh
bash /root/kirranas-lxc-create.sh
```

Answer the prompts (Enter = default): CTID, hostname, storage, disk
size, cores, RAM, bridge, DHCP or static IP, privileged or
unprivileged. The script downloads the latest Debian template if
needed, creates and starts the LXC, installs base packages + SSH,
creates your `netadmin` account, then installs KirraNAS.

At the end it prints the LXC IP, the portal URL
(`https://<lxc-ip>:8768`) and a **one-time temporary password** for
`netadmin` — save it, it is not stored anywhere. First login forces a
password reset. Use `netadmin` as your KirraNAS portal admin too.

Safe to re-run: if the CTID already exists the script stops and tells
you; nothing is deleted.

## Privileged vs unprivileged

- **Unprivileged (default, safer):** recommended. Nesting is enabled so
  Docker apps work inside. Some low-level features (raw disk access,
  some NFS/SMB mounts) may be limited.
- **Privileged:** full access like a VM — best if KirraNAS must manage
  disks/pools or mount shares directly. Less isolation from the host.

## All apps in the LXC (Docker inside LXC)

The creator enables `nesting=1,keyctl=1`, so **Docker runs inside
the LXC** and the whole App Store works there: every Kirra bundle
and every Other/catalog app has a Docker install route (PikiStudio
is built in and needs no container). KirraNAS installs Docker inside
the LXC by default during setup — just open the App Store and
install. Apps that need LAN discovery (KirraCast speakers/TVs) use
host networking inside the LXC, so keep the LXC on the same subnet
as your speakers/TVs where possible.

## Networking / discovery

The LXC gets its own IP on your bridge (`vmbr0` by default), so it is
on your LAN like a normal machine. Speaker/TV discovery (SSDP/mDNS)
works when the LXC is on the **same subnet** as the speakers/TVs. If
they are on another subnet/VLAN, use KirraCast "Scan extra subnets".
Reserve the LXC IP in your router (DHCP reservation) so app sign-in
URLs stay stable; if it does change, KirraNAS repairs app addresses
itself.

## Optional support account

By default **no** support account is created. If you want a trusted
person to be able to SSH in and verify fixes, pass their public key
explicitly:

```bash
SUPPORT_PUBKEY="ssh-ed25519 AAAA... their-name" bash /root/kirranas-lxc-create.sh
```

That creates a `support` user (rename with `SUPPORT_USER=...`) with
that SSH key and sudo. Only do this for someone you fully trust, and
remove `/etc/sudoers.d/support` + the key when they no longer need
access.

## After installing

Same as every other way — see
[INSTALL.md](INSTALL.md#after-installing-all-ways): sign in, create
users, set up storage/shares, install apps from the App Store, set up
backup, enable 2FA. Updates are by re-running the curl installer
inside the LXC (`pct enter <CTID>` first); config and data are
preserved.

## How long it takes / why it was slow (fixed 30 Dec 2026)

Expected: template download one-off (size varies), container create
under a minute, base packages 1-3 min, KirraNAS portal **3-8 minutes**
on a fast LAN/mirror. Default apps (KirraCloud/Office/Photos) install
afterwards in the background — watch progress in the portal task bar;
the portal is usable before they finish.

It was slow because the installer used the full bare-metal package
set inside the LXC (Samba AD DC, NFS kernel server, KeePassXC, CUPS,
storage tools — hundreds of MB, much of it unusable in an unprivileged
container), ran `apt-get update` twice, installed Docker via a script
that updates apt again, and hid all of it behind quiet flags so it
looked hung. Now: container detection with a slim core package set,
fresh package lists are reused, Docker comes from Debian packages in
one transaction, every step shows elapsed time and apt progress.
Need the full set anyway? Re-run inside the LXC with
`KIRRA_FULL_PACKAGES=1`.
