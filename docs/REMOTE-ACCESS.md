# KirraNAS Remote Access — user guide

Reach your KirraNAS safely from anywhere. The wizard lives in the portal at
**Settings → 🌐 Remote Access wizard**. Every signed-in user can read the
status and this guide; **install/connect/certificate changes are admin only**
(the buttons are disabled for normal users). Once an admin sets remote access
up, all users benefit — everyone just signs in with their own KirraNAS login
(2FA/passkeys still apply).

Pick **one** method, safest first:

| Method | Best for | Open router ports? |
|---|---|---|
| **1. Tailscale (recommended)** | You and family/team devices | No |
| **2. Cloudflare Tunnel** | Your own hostname, e.g. `nas.example.com`, no app needed on each device | No |
| **3. DDNS + port forwarding** | Last resort only | Yes ⚠️ |

A **real SSL certificate** (Step 3 in the wizard) pairs with any method and
removes the browser self-signed warning.

---

## 1. Tailscale (recommended)

Tailscale puts the NAS on your private network (a "tailnet"). Nothing is
exposed to the internet and no router changes are needed.

**Admin, one time (wizard Step 1):**

1. Create a free account at [tailscale.com](https://tailscale.com) if you
   don't have one.
2. In KirraNAS: **Settings → Remote Access → Install Tailscale**, then
   **Connect / sign in**.
3. Open the **Approve sign-in** link that appears, sign in to Tailscale and
   approve this NAS.
4. Click **Refresh status** — you should see 🟢 connected with a MagicDNS
   name like `mynas.tailXXXX.ts.net` and a `100.x.x.x` address.

**Every user, on each device:**

1. Install Tailscale (phone, laptop, tablet) and sign in to the same tailnet
   (or accept the admin's invite).
2. From anywhere, open `https://<magicdns-name>:8768` — for example
   `https://mynas.tailXXXX.ts.net:8768`. The `100.x.x.x` address works too:
   `https://100.x.x.x:8768`.
3. Sign in with your normal KirraNAS username/password (+ 2FA/passkey).

Test it properly: turn phone Wi-Fi **off** and open the portal over mobile
data. Integrated apps keep working through the KirraNAS gate; app addresses
follow the same hostname.

> Tip: in the Tailscale admin console you can rename the NAS, share it with
> family members' own tailnets, and set ACLs so only the right people/devices
> can reach it.

## 2. Cloudflare Tunnel (your own hostname)

Use this when you want a normal web address like `nas.example.com` without
installing Tailscale on every device. You need a domain on Cloudflare
(free plan is fine). No port forwarding — the NAS dials out to Cloudflare.

**Admin, one time:**

1. In Cloudflare: **Zero Trust → Networks → Tunnels → Create a tunnel**
   (Cloudflared type), name it e.g. `kirranas`.
2. On the "Install connector" screen, copy the **tunnel token**.
3. In KirraNAS wizard Step 2: enter your hostname (`nas.example.com`), paste
   the token, **Save token** (stored on the NAS with owner-only permissions,
   never shown again), then **Install connector service**.
4. Back in Cloudflare, add a **Public Hostname** to the tunnel:
   - Subdomain/domain: `nas` / `example.com`
   - Service: **HTTPS** → `localhost:8768`
   - Under additional application settings → TLS: turn **No-TLS-Verify on**
     while KirraNAS uses its self-signed certificate (turn it off once a real
     certificate is installed — see below).
5. Strongly recommended: **Zero Trust → Access → Applications** → add your
   hostname with a policy (e.g. only your email addresses) so Cloudflare
   checks identity before the KirraNAS login page is even reached.
6. Test from your phone with Wi-Fi off: `https://nas.example.com:8768`
   (or without the port if you mapped it that way in Cloudflare).

## 3. Real SSL certificate

By default KirraNAS uses a self-signed certificate — encrypted, but browsers
warn once. A real certificate removes the warning and is required if you ever
port-forward.

**Option A — Let's Encrypt with DNS-01 (no open ports):**

1. On the NAS (Shell window or SSH), install certbot and the DNS plugin for
   your provider, e.g. `apt install certbot python3-certbot-dns-cloudflare`.
2. Run `certbot certonly --dns-<provider> -d nas.example.com` and complete
   the DNS challenge.
3. In wizard Step 3, paste the contents of `fullchain.pem` and `privkey.pem`,
   enter the domain, and click **Validate + install certificate**. KirraNAS
   checks the pair matches before installing, backs up the self-signed
   certificate, and restarts the portal.
4. Renewals: re-run certbot before expiry (90 days) and paste the new pair,
   or script it and restart the `kirranas` service after renewal.

**Option B — Bring your own:** paste any valid certificate + private key for
your domain (from your registrar/hosting provider) the same way.

After installing, open the portal at `https://nas.example.com:8768` — no
browser warning. If you use Cloudflare Tunnel, you can now turn
No-TLS-Verify off.

## 4. DDNS + port forwarding (last resort ⚠️)

Forwarding a port exposes the KirraNAS login page to the **whole internet**,
including scanners and password-guessing bots. Tailscale and Cloudflare
Tunnel above avoid this completely. If you truly must:

1. Set up DDNS so your home connection has a stable hostname.
2. Install a **real SSL certificate** first (above) — never port-forward the
   self-signed setup.
3. Forward **only** the portal port (default 8768) on the router. Nothing
   else — never SMB/NFS/Docker ports.
4. Every admin account: strong unique password **and** 2FA or passkey on.
   Login lockout is built in, but don't rely on it alone.
5. Keep automatic security updates on and check the **Audit Log** weekly for
   failed logins.
6. Reconsider regularly — moving to Tailscale later takes five minutes.

## Changing domain, IP or portal port — SSO issuer

Integrated apps sign in through KirraNAS (OIDC). The address apps use is the
**SSO issuer** shown in the wizard, e.g. `https://nas.example.com:8768`.
Whenever the domain, LAN IP or portal port changes:

1. Wizard Step 3: enter the new domain → **Save domain / update SSO issuer**
   (this also refreshes `/etc/hosts` on the NAS).
2. Make sure the SSL certificate covers the new name.
3. Re-run each bundle's setup, or update the OIDC issuer in each app's
   settings to the new SSO issuer shown in the wizard. Until you do, that
   app's "Continue with KirraNAS" may fail while its own login still works.
4. Test each app from the gate page: **Continue with KirraNAS**.

## Troubleshooting

- **Wizard buttons are greyed out** — you're signed in as a normal user.
  Status and this guide are readable by everyone; ask a KirraNAS admin to
  make the change.
- **Tailscale shows 🟡 installed, not connected** — click **Connect / sign
  in** and open the Approve link; approvals can also wait in the Tailscale
  admin console (Machines → this NAS). Then **Refresh status**.
- **Portal opens at home but not away** — on the phone, confirm Tailscale is
  connected (or Cloudflare hostname resolves), Wi-Fi off, and you're using
  the MagicDNS/hostname address, not the LAN `192.168.x.x` address.
- **Browser certificate warning** — expected with the self-signed
  certificate; accept it once on your own devices, or install a real
  certificate (Step 3). Never accept it on a network you don't trust if you
  port-forward — that's exactly what the real certificate prevents.
- **Cloudflare shows 502/1033** — the connector isn't running or the public
  hostname points at the wrong service. Check wizard status (🟢 running),
  hostname mapping `https://localhost:8768`, and No-TLS-Verify while
  self-signed.
- **App SSO fails after a domain/IP/port change** — update that app's OIDC
  issuer to the SSO issuer shown in the wizard (see above).
- **Forgot how users sign in remotely?** Same KirraNAS username/password,
  2FA and passkeys as at home — remote access changes the road, not the keys.

---

*KirraNAS OS is a KirraSyncAU product, conceived and led by Rasel Mahmud
(Founder — concept, vision, project direction) and developed by the
KirraSyncAU engineering team (Ashi and Arizrah, AI development assistants).*
