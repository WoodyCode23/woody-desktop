# mc.solusosrs.com — Minecraft server build

Vanilla Minecraft `26.2` on the Proxmox homelab, fronted by a Hetzner VPS so
the home IP is never published and the home router keeps zero inbound port
forwards.

```
Players → mc.solusosrs.com:25565 → Hetzner VPS (nginx stream)
            → WireGuard 10.10.0.0/24 → LXC on Proxmox → :25565
```

Players use the stock client. No mods, no VPN, no launcher changes.

## Layout

```
lxc/    docker-compose.yml, .env.example, wg0.conf.example, nftables.conf
vps/    wg0.conf.example, mc-stream.conf
dns/    records.md
```

---

## Corrections to the plan doc

Three things in the original write-up will stop the build from working. They
are fixed in the files here, but they are worth knowing about.

**1. The Hetzner firewall list is missing the WireGuard port.** Part 5 allows
only `25565/tcp` and SSH inbound. The LXC dials *out* to the VPS on
`51820/udp`, so the VPS has to accept that inbound or the tunnel never comes
up — and every symptom looks like an nginx problem instead. Rule list below is
corrected.

**2. 5GB for the LXC is not enough for a 4G heap.** `MEMORY: "4G"` sets the JVM
heap only. Metaspace, thread stacks, GC structures, direct buffers and the
container's own userland land on top of that — budget ~1.5GB. At 5GB total the
container OOM-kills the JVM under load, which reads as a random crash. Give the
LXC **6GB**, or drop the heap to `3G` if you want to stay at 5GB.

**3. The image tag is real, but `latest` is a trap.** `itzg/minecraft-server:java25`
exists and is correct. Do not use `latest` or `stable` — both shift to whatever
Java version Mojang requires next, and a silent runtime bump on restart is
exactly the kind of thing that takes a server down at 2am. The pinned
`VERSION: "26.2"` plus the pinned `java25` tag is the point.

---

## Part 1 — LXC on Proxmox

Unprivileged LXC, Debian 13 template:

- **4 cores** — the tick loop is single-threaded so clock speed is what
  matters, but GC and chunk I/O use the rest
- **6GB RAM** — see correction 2
- **20GB disk**
- Static LAN IP, ideally on an isolated VLAN
- `features: nesting=1` so Docker works

Install Docker from the official repo (Debian's `docker.io` package lags):

```bash
curl -fsSL https://get.docker.com | sh
```

### Check WireGuard works in the container before going further

This is the step most likely to surprise you. Kernel WireGuard usually works
fine in an unprivileged LXC on current Proxmox — the module is in-tree on the
host and the container has `CAP_NET_ADMIN` inside its own network namespace.
But it is not guaranteed, and finding out late is painful.

Verify on the **Proxmox host** first:

```bash
modprobe wireguard && lsmod | grep wireguard
```

Then inside the LXC:

```bash
apt install -y wireguard-tools
ip link add wg-test type wireguard && ip link del wg-test && echo OK
```

If that fails, you have two fallbacks, in order of preference:

1. **Run WireGuard on the Proxmox host** and route `10.10.0.0/24` to the LXC.
   Cleanest, and keeps tunnel state out of the container you are assuming will
   get compromised.
2. **Userspace WireGuard** (`wireguard-go` / `boringtun`) inside the LXC. Needs
   `/dev/net/tun` passed through — add to `/etc/pve/lxc/<vmid>.conf`:
   ```
   lxc.cgroup2.devices.allow: c 10:200 rwm
   lxc.mount.entry: /dev/net/tun dev/net/tun none bind,create=file
   ```
   Costs some throughput. Irrelevant at Minecraft's bandwidth.

## Part 2 — WireGuard tunnel

Generate a keypair on each end:

```bash
wg genkey | tee privatekey | wg pubkey > publickey
chmod 600 privatekey
```

Copy `vps/wg0.conf.example` and `lxc/wg0.conf.example` to `/etc/wireguard/wg0.conf`
on their respective hosts, fill in the keys and the Hetzner IP, `chmod 600`, then:

```bash
systemctl enable --now wg-quick@wg0
```

**Verify both directions before continuing.** From the VPS: `ping 10.10.0.2`.
From the LXC: `ping 10.10.0.1`. Also `wg show` — a real handshake means a
`latest handshake` timestamp and non-zero transfer in both columns. An
interface that exists with no handshake is the normal failure and almost
always means the Hetzner firewall is dropping `51820/udp` (correction 1).

The VPS does **not** need `net.ipv4.ip_forward`. nginx terminates each TCP
connection and opens a fresh one to the backend, so nothing is routed through
the box. Leave forwarding off.

## Part 3 — Minecraft container

```bash
cd /opt/minecraft
cp .env.example .env      # fill in whitelist + ops
docker compose up -d
docker compose logs -f mc
```

First boot downloads the server jar and generates the world — a few minutes.
Watch for `Done (x.xxxs)! For help, type "help"`.

Whitelist names are resolved to UUIDs against Mojang on first start, so they
must be spelled exactly. After that, manage the list in-game with
`/whitelist add <name>` — the env var only seeds the file.

Console access, since RCON is off:

```bash
docker attach minecraft     # detach with Ctrl-P Ctrl-Q, NOT Ctrl-C
```

## Part 4 — nginx stream proxy on the VPS

```bash
apt install -y nginx-full libnginx-mod-stream
mkdir -p /etc/nginx/streams-enabled
cp mc-stream.conf /etc/nginx/streams-enabled/mc.conf
```

The `stream` block is a **top-level** context. Debian's `nginx.conf` includes
`conf.d/*.conf` from inside `http { }`, so dropping the config there fails with
a confusing directive error. Append to the bottom of `/etc/nginx/nginx.conf`,
outside every other block:

```nginx
stream {
    include /etc/nginx/streams-enabled/*.conf;
}
```

Then:

```bash
nginx -t && systemctl reload nginx
```

## Part 5 — Firewalls

**Hetzner cloud firewall**, inbound allow:

| Port | Proto | Source | Why |
|------|-------|--------|-----|
| 25565 | TCP | anywhere | players |
| 51820 | UDP | anywhere | WireGuard — **the doc omits this** |
| 22 | TCP | your IP | SSH |

`51820/udp` has to be open to anywhere unless your home IP is static, since
that is where the handshake originates.

**LXC** — apply `lxc/nftables.conf`:

```bash
cp nftables.conf /etc/nftables.conf
systemctl enable --now nftables
```

Adjust the `192.168.1.0/24` SSH source to your LAN first, or you will lock
yourself out of a container you now have to fix from the Proxmox console.

⚠️ **Docker bypasses these rules.** Docker publishes ports by inserting DNAT
rules that are evaluated before the filter input hook, so packets to a
published port are *forwarded*, not *input* — your nftables `input` chain never
sees them. This surprises people who assume ufw/nftables is protecting the
container.

What actually keeps Minecraft off the LAN here is the `10.10.0.2:25565:25565`
bind in the compose file: the listener only ever exists on the tunnel address.
The nftables ruleset protects the container's own services. If you want belt
and braces, filter in the `DOCKER-USER` chain, which *is* evaluated for
container ingress:

```bash
iptables -I DOCKER-USER ! -s 10.10.0.1 -d 10.10.0.2 -p tcp --dport 25565 -j DROP
```

**Home router** — no inbound rules. UPnP off. Confirm it is off; consumer
routers re-enable it across firmware updates.

## Part 6 — DNS

See [`dns/records.md`](dns/records.md). Short version: `A` record `mc` →
Hetzner public IP, **grey cloud / DNS-only** if the zone is on Cloudflare —
the orange-cloud proxy only handles HTTP and will break Minecraft outright.

## Part 7 — Backups

- Proxmox `vzdump` on a schedule for the whole LXC
- `itzg/mc-backup` in the compose file for world-only snapshots every 2h,
  pruned at 7 days, written to `./backups`

**Do one real restore before inviting anyone.** Untested backups are not
backups. Restore into a throwaway LXC, boot it, confirm the world loads and
player data is intact.

Note the backup container runs without RCON, so it cannot issue `save-off` /
`save-on` around the tar. For vanilla at clan scale a live-copy world is
consistent in practice, but the `vzdump` snapshot is the authoritative restore
path — that one is atomic.

---

## Verifying the whole path

Work outward. Each step isolates one hop.

```bash
# 1. On the LXC — server is listening on the tunnel IP and nowhere else
ss -tlnp | grep 25565          # expect 10.10.0.2:25565, NOT 0.0.0.0:25565

# 2. On the VPS — backend reachable across the tunnel
nc -vz 10.10.0.2 25565

# 3. On the VPS — nginx is listening
ss -tlnp | grep 25565

# 4. From anywhere else — full public path
nc -vz mc.solusosrs.com 25565
```

If 1–3 pass and 4 fails, it is the Hetzner firewall or DNS. If 2 fails, it is
the tunnel. Then add the server in the client and watch the MOTD appear in the
server list — that round-trips the full protocol, not just the TCP handshake.

## Gotchas

**Source IPs are lost.** Every connection arrives at the server as
`10.10.0.1`. IP bans and connection logs are useless as written. The whitelist
is the real access control, so this is acceptable here — but know that it is
true before you try to ban someone. Fixing it properly means switching the
backend to Paper, replacing nginx with HAProxy using `send-proxy`, and setting
`proxy-protocol: true` in `paper-global.yml`.

**If you switch to Paper, raise the connection throttle.** Paper's
`bukkit.yml` has `settings.connection-throttle: 4000` — a per-IP limit. Behind
this proxy every player shares one source address, so the second person to
join inside 4 seconds gets "Connection throttled". Set it to `-1` when you
switch. This does not affect the vanilla jar, which has no such limit.

**Whitelist plus online-mode is what makes an open port safe.** Scanners will
find `25565` within hours of it opening — that is normal and fine. With
`ONLINE_MODE=TRUE` they cannot get past Mojang auth, and with
`ENFORCE_WHITELIST=TRUE` an authenticated stranger still cannot get in.

**VLAN isolation is worth the hour.** Put the LXC where it cannot route to the
Proxmox management interface, Home Assistant, or the NAS. Assume the container
gets compromised and make sure that is where it stops.

**Version pinning.** `26.2` is current as of this build; Mojang moved to
`year.drop.hotfix` in 2026 and `26.1`+ requires Java 25 — Java 21 will not
start the jar. When `26.3` lands, bump `VERSION`, check whether the Java
requirement moved, and back up before restarting. The container re-downloads
the jar on the next start.
