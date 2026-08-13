# DNS — solusosrs.com

Hand these to whoever runs the zone. `<HETZNER_PUBLIC_IP>` is the VPS address,
never the home address.

## Required

| Type | Name | Value | TTL |
|------|------|-------|-----|
| `A` | `mc` | `<HETZNER_PUBLIC_IP>` | 300 |

Gives `mc.solusosrs.com`. Players connect to `mc.solusosrs.com` — the vanilla
client assumes port 25565, so no port suffix is needed.

Keep the TTL at 300 until the build is proven. Raise it to 3600 afterwards.

## Optional — connect with the bare domain

| Type | Name | Priority | Weight | Port | Target | TTL |
|------|------|----------|--------|------|--------|-----|
| `SRV` | `_minecraft._tcp` | 0 | 5 | 25565 | `mc.solusosrs.com` | 3600 |

With this record players can type `solusosrs.com` and the client resolves the
real host and port behind it. The `A` record is still required — the `SRV`
target has to resolve.

Some registrars want the name as `_minecraft._tcp.solusosrs.com` and some
want the four value fields concatenated as `0 5 25565 mc.solusosrs.com.`
Cloudflare splits them into separate inputs. Watch for the trailing dot.

## Do not

- **No `AAAA`** unless the whole path is v6. The tunnel and the nginx upstream
  in this build are v4-only, so an `AAAA` record pointing anywhere will hand
  half your clan a connection that times out.
- **No Cloudflare proxy (orange cloud).** Cloudflare's free tier proxies HTTP,
  not arbitrary TCP — an orange-clouded record breaks Minecraft entirely.
  Set the `A` record to **DNS only / grey cloud**.
- **No `CNAME` at `mc`.** It would work, but it costs an extra lookup and some
  clients handle the `SRV`→`CNAME` chain badly.
