# KirraNAS Directory & Domain — Active Directory

KirraNAS can be your **Active Directory domain controller**, managed from the
web portal — no Windows Server, and no need to use Windows AD tools for
day-to-day users/groups (RSAT still works if you want it).

## Architecture answer: why Samba?

If "Active Directory" means Windows PCs can **domain-join, log on with domain
accounts, receive Group Policy and be managed with RSAT**, **Samba AD DC is
the only viable open-source choice**. It provides, in one daemon:

- **Kerberos** KDC (authentication, tickets — time sync matters, ≤5 min skew)
- **LDAP** directory (users, groups, OUs, computers, schema)
- **DNS** (Samba internal, or BIND9 DLZ) with AD SRV records
- **SYSVOL/NETLOGON** + Group Policy delivery (author GPOs in RSAT GPMC)
- SMB, RPC, Global Catalog, FSMO roles

Alternatives are **not** AD replacements:

| Option | Windows join | RSAT/GPO | Verdict |
|---|---|---|---|
| **Samba AD DC** | ✅ | ✅ | **KirraNAS uses this** |
| FreeIPA | ❌ (can trust an AD) | ❌ | Great Linux identity; not a DC |
| 389 Directory Server | ❌ | ❌ | LDAP backend (FreeIPA's) |
| OpenLDAP | ❌ | ❌ | LDAP store only |

**32-bit:** Directory & Domain is included in NAS-only mode — Samba AD DC
(`samba-ad-dc`, `krb5-user`, `winbind`, `ldb-tools`) is a native package,
no Docker required, so an old 32-bit PC can be the domain controller.
The curl installer and both ISOs (amd64 + i386) install these packages.

Product shape is KirraNAS's own design (friendly web admin over Samba AD
+ DNS/NTP), implemented clean-room in KirraNAS. Upstream Samba is
credited, never forked.

### Recommended layout

- **Best:** DC on its own small VM/host (own static LAN IP, bridged/macvlan —
  avoid NAT port-forwarding a DC), KirraNAS joined as **member file server**
  (Winbind) for pools/shares/Windows ACLs.
- **All-in-one (wizard default):** DC + file sharing on one box, home/small
  office convenience. Trade-offs: a Samba host has one role (DC *or* member);
  shares on a DC have ACL/id-mapping limits and the generated `smb.conf`
  should not be hand-edited.
- Linux workstations: SSSD via `realmd`. Samba file servers: **Winbind**
  (don't mix SSSD logins with Samba shares — UID/GID mismatch).
- Provisioned with `--use-rfc2307` for POSIX uid/gid attributes.
- Always keep a **local break-glass admin** independent of AD/DNS/Kerberos.

## Before you provision (hard to undo)

1. **Domain/realm is permanent** — use a subdomain you control, e.g.
   `ad.example.com` (realm `AD.EXAMPLE.COM`). Avoid `.local` (mDNS clash)
   and your public apex. NetBIOS name ≤15 chars.
2. **Hostname FQDN**, short name ≤15 chars, `/etc/hosts` → LAN IP (not 127.0.0.1).
3. **Static/reserved IP.** Clients must use the DC for DNS (DHCP option 6),
   otherwise SRV lookups fail and joins look like password faults. External
   names go via the DNS forwarder.
4. **Port 53 free** on that IP (no systemd-resolved stub/dnsmasq/Pi-hole).
5. **Time sync** (chrony/NTP) on DC and clients.
6. **Existing file server:** provisioning backs up `smb.conf`
   (`/etc/samba/smb.conf.pre-ad-<timestamp>`) and disables standalone
   `smbd/nmbd/winbind`. Existing local SMB users/shares/ACLs do **not**
   become AD objects — recreate users/groups in Directory, re-apply share
   ACLs to domain accounts, test from a fresh Windows session.

## Using the portal (Directory module, admin only)

- **Status/health:** realm, domain, service, ports 53/88/389/445/636/3268, warnings.
- **Setup wizard:** domain, NetBIOS, DNS forwarder, Administrator password
  (12+, digit + symbol), type domain to confirm → background job with
  progress (installs `samba-ad-dc` if needed, provisions with Samba internal
  DNS + RFC2307, installs Kerberos config, enables `samba-ad-dc`).
- **Users:** create (name/email/OU), enable/disable, reset password, delete
  (typed confirmation). Passwords are fed via stdin, never argv.
- **Groups/OUs:** create/delete groups, add/remove members, create OUs.
- **Computers:** list joined machines, delete stale accounts.
- **Password policy:** min length, history, max age, lockout, complexity.
- **DNS:** view zone records, add/delete A/AAAA/CNAME/PTR/MX/TXT records.
- **Join instructions** for Windows and Linux are shown in the module.

## Joining clients

- **Windows Pro/Enterprise:** DNS = DC IP → Settings → System → About →
  Domain or workgroup → Domain `ad.example.com` → Administrator credentials
  → reboot → log on as `DOMAIN\user`.
- **Linux workstation:** `sudo apt install realmd sssd && sudo realm join ad.example.com`
- **RSAT:** install on a joined Windows PC; ADUC/GPMC/DNS Manager connect to
  the Samba DC normally. GPO *editing* is Windows-only; Samba stores/delivers.

## Limits & roadmap

- Single-DC first. Samba has no DFS-R SYSVOL replication — a second DC needs
  SYSVOL rsync + idmap handling (roadmap automation).
- Functional level: Samba default (2008 R2) is fine for Win10/11 join/logon/GPO;
  higher levels are work-in-progress upstream.
- Backup: `samba-tool domain backup` + SYSVOL/config, tested restore —
  VM snapshots alone are not an AD backup strategy (roadmap: scheduled backup
  in KirraBackup).
- Roadmap: additional DC wizard, join-existing-AD mode, DHCP/NTP guidance,
  roaming profiles/home folders, GPO list/backup in portal, AD user → portal/
  app SSO mapping, migration helper from local users/shares.

Credit: KirraNAS OS is a KirraSyncAU product, conceived and led by Rasel
Mahmud (Founder — concept, vision, project direction) and developed by the
KirraSyncAU engineering team (Ashi and Arizrah, AI development assistants).
Samba is upstream open source (GPL), credited and never forked.
