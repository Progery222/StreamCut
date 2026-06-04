# Runbook: GPU disappears from the worker container (`NVML: Unknown Error`)

**Symptom**: the `streamcut-worker` container suddenly loses the GPU mid-run, even though the host
GPU is healthy:

```bash
docker exec streamcut-worker nvidia-smi          # → "Failed to initialize NVML: Unknown Error"
docker exec streamcut-worker python -c "import torch; print(torch.cuda.is_available())"   # → False
nvidia-smi                                       # on the HOST: works fine, RTX 5080 listed
```

Downstream effects:
- `faster-whisper` can't load on CUDA → transcription falls back to the OpenAI Whisper API.
- `h264_nvenc` fails with `cuInit(0) failed -> CUDA_ERROR_NO_DEVICE` → renders fail (now mitigated,
  see below).

## Root cause

On a host running multiple stacks, any `systemctl daemon-reload` (triggered directly, or indirectly
by another stack's `docker compose up`, a package upgrade, etc.) re-applies the systemd cgroup
hierarchy and **strips the NVIDIA device nodes from already-running containers** that were started
with the NVIDIA runtime. The container keeps running but permanently loses GPU access until it is
**recreated**. This is the well-known nvidia-container-toolkit + cgroups v2 interaction
(https://github.com/NVIDIA/nvidia-container-toolkit/issues/48 and related).

Confirm by correlating the GPU-loss time with host reload events:

```bash
journalctl --since '1 hour ago' | grep -iE 'daemon-reload|Reloading'
```

## Immediate recovery (no host change)

Recreate the worker — this re-attaches the device cgroup:

```bash
cd ~/repos/streamcut
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --no-build --force-recreate worker
docker exec streamcut-worker nvidia-smi -L          # RTX 5080 listed again
```

## Application-level mitigation (already shipped)

The render path now probes NVENC at runtime and **falls back to CPU `libx264`** when the GPU is
unavailable (`ffmpeg_video_codec_args` / `_nvenc_usable` in `backend/utils/helpers.py`). So a GPU
loss degrades throughput instead of hard-failing every job. Transcription already falls back to the
API provider. This means a daemon-reload no longer poisons the queue — it just slows it down until
the worker is recreated.

## Permanent host fix (requires a maintenance window)

Align Docker's cgroup driver with systemd so daemon-reload no longer detaches devices. **Restarting
Docker affects every stack on the host**, so coordinate a window.

```bash
# /etc/docker/daemon.json — merge this key in:
{
  "exec-opts": ["native.cgroupdriver=systemd"]
}
```

```bash
sudo systemctl restart docker
# then recreate the GPU stacks so they pick up the new cgroup driver
cd ~/repos/streamcut && docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --force-recreate worker
```

Verify the fix holds: trigger a `sudo systemctl daemon-reload` and confirm the container still sees
the GPU afterwards:

```bash
sudo systemctl daemon-reload
docker exec streamcut-worker nvidia-smi -L          # must still list the GPU
```

## Out of scope

- Pinning a specific nvidia-container-toolkit version (the cgroup-driver alignment above is the
  durable fix regardless of toolkit version).
- Auto-recreating the worker on daemon-reload via a systemd path unit — possible but the cgroup
  alignment makes it unnecessary.
