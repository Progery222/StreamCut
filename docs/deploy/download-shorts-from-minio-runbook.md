# Runbook: Download All Shorts from MinIO to Local Machine

**Target audience**: developer who needs to retrieve all generated shorts (`processed/`) from MinIO to a local Windows machine.
**Estimated time**: 30–90 minutes depending on network speed and volume size.
**Prerequisites**:
- LAN access to streamcut jump host `atom@10.20.87.230` (or VPN into the same `10.20.64.0/19` subnet)
- MinIO scoped credentials with read access to `atome-videos/processed/`
- Python 3.11+ available on the local machine
- ~40 GB free space on target drive (real size depends on how many batches you've run)

---

## Why this runbook exists

Direct download from MinIO with `mc mirror` / `rclone` on Windows hits two problems:

1. **Self-signed TLS certificate** — `rclone` ignores the `no_check_certificate` config option in some versions; `mc` works but
   has its own quirks.
2. **Windows-invalid filename characters** in S3 keys (`:`, `?`, `*`, etc. produced by ffmpeg timestamp suffixes) cause both
   tools to fail mid-batch with `Object name contains unsupported characters`.

The Python script in this repo bypasses both: `boto3` with `verify=False` skips TLS verification, and the script rewrites
forbidden characters to `_` on the fly. It is idempotent (re-running skips already-downloaded files by size match) and
parallel (8 concurrent downloads by default).

---

## Step 1 — Confirm network reachability of the jump host

The MinIO API endpoint (`10.25.172.208:9000`) lives in a different subnet that is not directly routable from a developer
laptop. We therefore use the streamcut server as an SSH tunnel.

From a local PowerShell window:

```powershell
Test-NetConnection 10.20.87.230 -Port 22 -InformationLevel Quiet
```

- `True` → continue.
- `False` → fix VPN / connectivity first. If `ping 10.20.87.230` returns "Destination host unreachable" from
  `10.20.64.1` (the gateway), the jump host itself is offline and a sysadmin must power-cycle it before continuing.

## Step 2 — Open an SSH tunnel to the MinIO API

In **a separate PowerShell window that you will leave open for the entire download**:

```powershell
ssh -N -L 9000:10.25.172.208:9000 atom@10.20.87.230
```

The window blocks silently after the password — that is correct. The tunnel forwards `localhost:9000` on your machine to
`10.25.172.208:9000` on the streamcut server's network.

Verify in your main window:

```powershell
Test-NetConnection localhost -Port 9000 -InformationLevel Quiet
```

## Step 3 — Install Python dependencies (one-time)

```powershell
pip install boto3 tqdm
```

(If using the project's `.venv`, activate it first.)

## Step 4 — Configure the download script via environment variables

The script lives at `download_minio.py` in the repo root and reads everything from environment variables:

| Env var | Required | Default |
|---|---|---|
| `MINIO_ACCESS_KEY` | yes | — |
| `MINIO_SECRET_KEY` | yes | — |
| `MINIO_ENDPOINT` | no | `https://localhost:9000` |
| `MINIO_BUCKET` | no | `atome-videos` |
| `MINIO_PREFIX` | no | `processed/` |
| `DOWNLOAD_DEST` | no | `E:\StreamCut-shorts` |
| `DOWNLOAD_PARALLEL` | no | `8` |

Set them in PowerShell for the current session (they vanish when you close the window — that's intentional, never commit):

```powershell
$env:MINIO_ACCESS_KEY = "<your-minio-access-key>"
$env:MINIO_SECRET_KEY = "<your-minio-secret-key>"
# Optional overrides:
# $env:DOWNLOAD_DEST = "D:\some-other-folder"
# $env:DOWNLOAD_PARALLEL = "16"
```

## Step 5 — Confirm free space on the target drive

```powershell
Get-Volume E | Format-Table DriveLetter, SizeRemaining, Size
```

Expect at least `SizeRemaining >= 40 GB` for the current dataset; recheck after every large batch.

## Step 6 — Run the download

```powershell
python c:\Projects\StreamCut\download_minio.py
```

Expected progress output:

```
Listing all objects under s3://atome-videos/processed/ ...
Found 2852 files, total 35.42 GB
Downloading: 25%|███ | 712/2852 [05:23<14:42, downloaded=702, skipped=10, errors=0]
```

What the script does:

- Lists every object under `processed/` via paginated `ListObjectsV2`
- Skips files already present locally with matching size (idempotent re-runs)
- Downloads to `<path>.partial` and atomically renames on success (no half-files left behind)
- Replaces Windows-invalid chars (`<>:"|?*`) with `_` in path segments
- Reports a final `Downloaded=N Skipped=M Errors=K` summary and first 10 errors if any

## Step 7 — Verify result

```powershell
$files   = Get-ChildItem E:\StreamCut-shorts -Recurse | Where-Object { -not $_.PSIsContainer }
$folders = Get-ChildItem E:\StreamCut-shorts -Directory
$sizeGB  = [math]::Round(($files | Measure-Object Length -Sum).Sum / 1GB, 2)
Write-Host "Folders: $($folders.Count), Files: $($files.Count), Size: $sizeGB GB"
```

Cross-check the file count with what MinIO reports:

```powershell
ssh atom@10.20.87.230 "docker exec streamcut-backend python -c ""from services.storage import storage; k=storage.list_keys('processed/'); f=set(x.split('/')[1] for x in k if '/' in x[10:]); print('Folders:', len(f)); print('Files:', len(k))"""
```

Numbers should match (or local can be slightly larger if you ran the script after new shorts were generated).

## Step 8 — Tear down

1. Close the SSH-tunnel window (Ctrl+C).
2. If you ever pasted credentials into a one-off PowerShell command (e.g. `mc alias set`), purge them:
   ```powershell
   & "$env:USERPROFILE\Downloads\mc.exe" alias remove atom-minio  # if you used mc earlier
   ```
3. The Python script keeps credentials only in the file (and in process memory while running). For shared machines, edit
   the constants back to placeholders after you're done.

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `ssh: connect to host 10.20.87.230 port 22: Connection timed out` | Jump host offline or VPN disconnected | Reconnect VPN; if `ping` from gateway says "host unreachable", ask sysadmin to power-cycle |
| `Test-NetConnection localhost -Port 9000` is `False` | SSH-tunnel window died | Re-open it (`ssh -N -L 9000:10.25.172.208:9000 atom@10.20.87.230`) |
| `tls: failed to verify certificate: x509: certificate signed by unknown authority` (if you try `rclone` instead) | rclone ignores `no_check_certificate` in some versions | Use the Python script — `boto3` honors `verify=False` reliably |
| `Object name contains unsupported characters` (if you try `mc mirror` instead) | NTFS rejects `:`, `?`, `*` etc. in filenames | Use the Python script — it rewrites forbidden chars |
| `SignatureDoesNotMatch` | Wrong access/secret key, or clock skew >15 min | Re-check credentials; sync system clock |
| `NoSuchBucket: atome-videos` | Wrong bucket name | List available buckets with `aws s3 ls --endpoint-url https://localhost:9000 --no-verify-ssl` |
| Download stalls indefinitely | Network blip; underlying socket stuck | Ctrl+C, re-run the script — it will skip everything already finished |

---

## Out of scope

- Selective downloads (single folder, date range) — add `--prefix` filtering to the script if needed; current version
  downloads everything under `processed/`.
- Two-way sync — the script is download-only. Use `mc mirror --remove` on a Linux machine if you need bidirectional sync.
- Persistent credential storage — `boto3` can read from `~/.aws/credentials` and the script could be adapted; left out for
  simplicity since this is an interactive operator tool.
