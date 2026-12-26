# KirraNAS in Docker — Way E

Run the KirraNAS portal in a Docker container on any machine that
already has Docker (Linux, Windows or macOS). This is the quickest way
to **try KirraNAS** — no ISO, no installer, nothing changed on the
host OS. For a real NAS (disks, ZFS/btrfs pools, Samba/NFS shares,
App Store installs) install KirraNAS on the host itself instead:
[INSTALL.md](INSTALL.md) Ways A–D (ISO, existing Debian/Ubuntu/Mint,
or Proxmox LXC).

## Quick start

You need [Docker](https://docs.docker.com/get-docker/) with the
Compose plugin (`docker compose version` should print a version).

```bash
git clone https://github.com/KirraSyncAU/KirraNAS.git
cd KirraNAS
cp config.example.json config.json
docker compose up -d --build
```

Then open **`https://<host>:8768`** in your browser:

1. Accept the self-signed certificate warning once (the portal
   generates its own certificate on first start; HTTPS is what
   enables single sign-on).
2. Create your admin account on the first-run setup page — there is
   **no default password**.
3. You are in the KirraNAS web desktop.

Check it is running:

```bash
docker compose ps
docker compose logs -f kirranas   # Ctrl+C stops following, not the container
```

## What the compose file does

[`docker-compose.yml`](../docker-compose.yml) builds the image from
the repo [`Dockerfile`](../Dockerfile) (Python 3.12 Alpine + OpenSSL;
KirraNAS itself is Python standard library only) and:

- publishes the portal on port **8768** (`8768:8768`) — change the
  left-hand number if that port is taken, e.g. `"9000:8768"`, then
  browse to `https://<host>:9000`;
- mounts **`./config.json`** into the container — edit it before the
  first start to set your volumes/shares/users (see
  `config.example.json`);
- mounts **`./srv`** on the host as `/srv` in the container — this is
  where NAS data and installed-app folders (`/srv/kirra-apps`) live,
  so they survive container rebuilds and are easy to back up;
- restarts the container automatically (`restart: unless-stopped`).

Plain `docker run` works too, if you prefer no Compose:

```bash
docker build -t kirranas .
docker run -d --name kirranas --restart unless-stopped \
  -p 8768:8768 \
  -v "$PWD/config.json:/app/config.json" \
  -v "$PWD/srv:/srv" \
  kirranas
```

## Updating

```bash
cd KirraNAS
git pull
docker compose up -d --build
```

Your `config.json` and `./srv` data are on the host and are kept.
The portal's self-signed certificate and session state live inside
the container, so after a rebuild you may need to accept the
certificate warning and sign in again.

## Stopping / removing

```bash
docker compose down        # stop and remove the container
```

Your `config.json` and `./srv` folder stay on the host. Delete those
yourself only if you want the data gone too.

## All apps: Docker, and Docker inside LXC

Every App Store app has a Docker install route — all Kirra bundles
(KirraCloud, KirraOffice, KirraPhotos, KirraPlay/Media/Cast + Suite,
KirraNVR, KirraEncode, KirraBackup, KirraWatch, KirraTeam Vault and
the alternative bundles) and every Other/catalog app (MeTube, Immich,
Jellyfin, …). The one exception is PikiStudio, which is built into
KirraNAS itself and needs no container. A regression test keeps it
that way: a new app without a Docker route fails the test suite.

That means the full App Store also works **inside a Proxmox LXC**
(Way D): the LXC creator enables `nesting=1,keyctl=1` so Docker runs
inside the container, and KirraNAS installs Docker there by default.
Unprivileged LXC is enough for Docker apps; choose privileged only
if KirraNAS must manage host disks/pools directly. See
[LXC.md](LXC.md).

## Honest limits of Docker mode

A container cannot manage the host's disks or services, so in Docker
mode expect the **portal, dashboard and File Manager over mounted
folders** — not the full NAS:

- **No disk/pool management** (ZFS/btrfs/RAID), partitioning or SMART
  on host drives.
- **No Samba/NFS share serving** and no host user accounts — portal
  login is the admin you create at setup.
- **No App Store installs** — KirraNAS installs apps with Docker
  Compose on the host OS; inside a container there is no Docker to
  install into (mounting the host Docker socket is not supported —
  it would give the container root-equivalent control of the host).
- Speaker/TV discovery (KirraCast) and other LAN broadcast features
  do not cross the container network.

When you are ready for the real thing, install with
[INSTALL.md](INSTALL.md) Way A (ISO graphical installer), Way C
(existing Debian/Ubuntu/Mint, one curl command) or Way D
(Proxmox LXC) — then KirraCloud, KirraOffice and KirraPhotos install
by default and every Kirra app is one click in the App Store.

## Troubleshooting

- **Port already in use:** change `"8768:8768"` in
  `docker-compose.yml` to a free host port, e.g. `"9000:8768"`.
- **Certificate warning:** expected — self-signed on your LAN. Never
  port-forward 8768 to the internet; use Tailscale or a tunnel for
  remote access (Settings → Remote Access in a full install).
- **Container exits immediately:** `docker compose logs kirranas` —
  usually a missing or invalid `config.json` (re-copy
  `config.example.json`).
- **Forgot the admin password:** stop the container, remove the
  `admin` entry from `config.json`, start again and redo the
  first-run setup.

---

KirraNAS OS is led by founder Rasel Mahmud — concept, product vision
and project management — with development by Ashi and Arizrah as part
of the KirraSyncAU team. Contact: KirraSyncAU@gmail.com
