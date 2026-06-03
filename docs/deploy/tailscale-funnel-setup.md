# Runbook: Permanent Public URL via Tailscale Funnel

**Goal**: expose the StreamCUT UI to the public internet under a stable HTTPS URL that survives reboots and does not require a custom domain.
**Result**: `https://streamcut.<tailnet>.ts.net` — auto-issued Let's Encrypt cert, no DNS work, no domain purchase.
**Replaces**: ephemeral `*.trycloudflare.com` Quick Tunnels whose URL changed on every restart.
**Target server**: `atom@10.20.87.230` (or whichever host runs the streamcut stack).
**Estimated time**: ~30 minutes for first-time setup; <5 minutes to redeploy if Tailscale is already installed.

---

## Why Tailscale Funnel

| Need | Cloudflare Quick Tunnel | Cloudflare Named Tunnel | Tailscale Funnel |
|---|---|---|---|
| Free | ✅ | ✅ | ✅ |
| Persistent URL | ❌ rotates on restart | ✅ | ✅ |
| Requires owning a domain | ❌ | ✅ | ❌ |
| HTTPS by default | ✅ | ✅ | ✅ |
| Setup time | 30 sec | 30 min + DNS | 15 min |

Funnel is the only free option that gives a stable URL without owning a domain.

**Caveats**: Funnel listens **only on ports 443, 8443, 10000** and has a soft rate limit on free tier (sufficient for internal/SMB usage; production-scale would need a paid plan or own domain).

---

## Step 1 — Create a Tailscale account (one-time)

1. Open https://login.tailscale.com/start in a browser (do this from a non-corporate network if your office blocks tailscale.com).
2. Sign up via Google or Microsoft (Personal plan, free for up to 100 devices).
3. After signup, the onboarding wizard asks to add a second device — **skip it** by navigating to https://login.tailscale.com/admin/machines directly, OR install Tailscale on the streamcut server in the next step (which counts as the second device and exits the wizard).

Note your **tailnet name** from the admin console (e.g. `tailef595f.ts.net`) — it forms part of the public URL.

## Step 2 — Install Tailscale on the streamcut server

From a local PowerShell window. `-t` allocates a TTY so `sudo` can prompt for a password:

```powershell
ssh -t atom@10.20.87.230 "curl -fsSL https://tailscale.com/install.sh | sudo sh"
```

The install registers the `tailscaled.service` systemd unit but does not start it yet.

## Step 3 — Authenticate the server into your tailnet

```powershell
ssh -t atom@10.20.87.230 "sudo tailscale up --hostname=streamcut --ssh"
```

- `--hostname=streamcut` controls the subdomain portion of the URL (`streamcut.<tailnet>.ts.net`). Choose a stable name now — changing it later invalidates URLs.
- `--ssh` enables Tailscale SSH so you can `ssh root@streamcut.<tailnet>.ts.net` from anywhere in the tailnet without managing keys (optional but useful).

The command prints a one-shot authentication URL. Open it in the browser where you signed in to Tailscale and approve.

Verify:
```powershell
ssh atom@10.20.87.230 "tailscale status && tailscale ip -4"
```
You should see `streamcut` listed with a `100.x.y.z` Tailscale IP.

## Step 4 — Allow Funnel in the tailnet policy

The default ACL does not grant the `funnel` node attribute. Without it, `tailscale funnel` errors out with `Funnel is not allowed on this node`.

In the admin console at https://login.tailscale.com/admin/acls **switch to "JSON editor"** and append a top-level `nodeAttrs` block. With the new `grants` syntax the full policy looks like:

```jsonc
{
  "grants": [
    {"src": ["*"], "dst": ["*"], "ip": ["*"]},
  ],
  "ssh": [
    {
      "action": "check",
      "src":    ["autogroup:member"],
      "dst":    ["autogroup:self"],
      "users":  ["autogroup:nonroot", "root"],
    },
  ],
  "nodeAttrs": [
    {
      "target": ["autogroup:member"],
      "attr":   ["funnel"]
    }
  ]
}
```

Click **Save**. Tailscale validates the JSON before saving.

(Optional shortcut: scroll to the right-side Docs panel, expand "Funnel", click **"Add Funnel to policy"** — Tailscale inserts the block automatically.)

## Step 5 — Enable HTTPS for the tailnet

1. Open https://login.tailscale.com/admin/dns
2. Scroll to **HTTPS Certificates** and click **Enable HTTPS**.
3. This provisions Let's Encrypt certs for `*.<tailnet>.ts.net`. Funnel uses these automatically — no manual cert handling.

## Step 6 — Accept the Funnel Terms of Service (one-time)

The first `tailscale funnel` command on a fresh tailnet returns a URL like:

```
Funnel is not enabled on your tailnet.
To enable, visit:
    https://login.tailscale.com/f/funnel?node=<node-id>
```

Open the URL in the browser, click **Enable Funnel** / accept the Terms. This is a per-tailnet one-time confirmation that Tailscale wants explicit user acknowledgment of exposing internal services to the public internet.

## Step 7 — Start funneling nginx (port 8092)

The streamcut nginx container listens on host port 8092. Funnel proxies that to public `443`:

```powershell
ssh -t atom@10.20.87.230 "sudo tailscale funnel --bg 8092"
```

Expected output:

```
Available on the internet:

https://streamcut.<tailnet>.ts.net/
|-- proxy http://127.0.0.1:8092

Funnel started and running in the background.
To disable the proxy, run: tailscale funnel --https=443 off
```

`--bg` keeps the proxy active across SSH-session exits. The route is persisted in `/var/lib/tailscale/tailscaled.state`; it survives reboots automatically.

Verify:
```powershell
ssh atom@10.20.87.230 "tailscale funnel status && tailscale serve status"
```

## Step 8 — Update the application config

The backend reads `APP_BASE_URL` and `CORS_ORIGINS` at startup. Update both in `~/repos/streamcut/.env` and restart the backend:

```powershell
$URL = "https://streamcut.<tailnet>.ts.net"
ssh atom@10.20.87.230 "sed -i 's|^APP_BASE_URL=.*|APP_BASE_URL=$URL|' ~/repos/streamcut/.env && sed -i 's|^CORS_ORIGINS=.*|CORS_ORIGINS=http://localhost:8092,http://10.20.87.230:8092,$URL|' ~/repos/streamcut/.env && cd ~/repos/streamcut && docker compose restart backend"
```

Verify health from the server (which always has internet access):
```powershell
ssh atom@10.20.87.230 "curl -sS -o /dev/null -w 'HTTP %{http_code} in %{time_total}s\n' $URL/health"
```

Expect `HTTP 200`. The first request can take ~15 seconds because Tailscale issues the Let's Encrypt cert on demand; subsequent requests are sub-second.

Verify externally from a phone on mobile data (most corporate networks block `*.ts.net`):
1. Disable WiFi on phone, use cellular.
2. Open `https://streamcut.<tailnet>.ts.net/` in browser.
3. Expect the StreamCUT UI to load.

## Step 9 — Remove the old Cloudflare Quick Tunnel (if it was running)

```powershell
ssh atom@10.20.87.230 "docker stop streamcut-tunnel 2>/dev/null; docker rm streamcut-tunnel 2>/dev/null"
```

Old `*.trycloudflare.com` URLs become 404 immediately. Notify any users you previously gave them.

---

## Day-to-day operations

| Task | Command |
|---|---|
| Check the funnel is up | `ssh atom@10.20.87.230 "tailscale funnel status"` |
| Disable funnel temporarily | `ssh -t atom@10.20.87.230 "sudo tailscale funnel --https=443 off"` |
| Re-enable | `ssh -t atom@10.20.87.230 "sudo tailscale funnel --bg 8092"` |
| Change the subdomain | `ssh -t atom@... "sudo tailscale up --hostname=newname --ssh"` (changes URL — update `.env` to match) |
| Tailscale daemon logs | `ssh atom@... "sudo journalctl -u tailscaled --since '1 hour ago'"` |
| Health from server | `ssh atom@... "curl -sS https://streamcut.<tailnet>.ts.net/health"` |

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Funnel is not allowed on this node` | `nodeAttrs.funnel` missing in policy | Re-read Step 4, save the JSON |
| `Funnel is not enabled on your tailnet` | ToS not accepted | Open the URL from the error message, click Enable |
| First request takes 15+ seconds | Lazy Let's Encrypt cert provisioning | Normal on first hit. Pre-warm: `tailscale cert streamcut.<tailnet>.ts.net` |
| `HTTPS is disabled for this tailnet` | Step 5 skipped | Enable HTTPS in admin DNS settings |
| Corporate network can't open URL | Corp DNS blocks `*.ts.net` | Test from mobile data or home network |
| URL stops working after server reboot | Funnel didn't auto-restart | `sudo tailscale funnel --bg 8092` re-creates and persists the route |

---

## Out of scope

- **Cloudflare Access (auth)** — Tailscale Funnel is open to the public internet. App-level auth must come from the FastAPI `/auth/*` endpoints. Funnel does not gate by user.
- **Tailscale Funnel + custom domain** — possible but requires owning the domain and configuring HTTPS-passthrough or CNAME. Not done here because the `*.ts.net` URL is sufficient.
- **High-throughput production** — free tier has rate limits. For 1000+ concurrent users move to a Cloudflare Named Tunnel with a custom domain.
