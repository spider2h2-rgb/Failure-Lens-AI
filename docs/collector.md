# FailureLens AI collector

The collector reads metrics on the device where it runs. Use a device you own or administer. The FailureLens AI backend must be reachable from that device.

## Windows setup

From **User Dashboard → Connect Device**, register the device, copy the enrollment credential, and download the ZIP. Open PowerShell in the extracted folder.

```powershell
python -m venv .collector-venv
.\.collector-venv\Scripts\python.exe -m pip install -r collector/requirements.txt
.\.collector-venv\Scripts\python.exe -m collector probe
.\.collector-venv\Scripts\python.exe -m collector run --url http://127.0.0.1:8000 --device <DEVICE_ID>
```

Paste the credential at the hidden prompt. Use the device page to rotate or revoke it. Use the production server's HTTPS origin for a collector on another machine. Loopback HTTP works when the collector and Django both run on the same machine.

The default cadence is five seconds and can be adjusted on the device page. A local `--interval` override accepts 2–300 seconds. Start with defaults while measuring impact. Optional flags collect top process summaries (`--processes`), an aggregate active socket count (`--connection-count`), or counts of Windows System and Application errors (`--event-counts`). The collector sends the process name, PID, CPU, RAM, creation time, status and supported GPU memory for selected processes. Network summaries omit addresses and ports. Event summaries contain aggregate counts for the previous five minutes, up to 200 results per channel. Hardware and platform APIs determine which measurements are available.

## Start, pause, resume and stop

The collector holds an exclusive lock per device. From a second terminal, use the same device ID and optional `--state` location.

```powershell
python -m collector control --device <DEVICE_ID> pause
python -m collector control --device <DEVICE_ID> resume
python -m collector control --device <DEVICE_ID> stop
```

Pause stops new sampling and keeps the backend heartbeat active. The collector can finish sending previously buffered data. Ctrl+C also requests shutdown. A local SQLite queue holds up to 720 samples per device. The collector retries transient failures with backoff and drops oldest buffered samples when the queue reaches its limit. The metrics include the cumulative number of such drops for the running collector. Secure the state folder (default `.failurelens` in your home folder) with your account's file permissions.

For optional background or startup operation, run the same command under your normal account in Windows Task Scheduler. Set the working directory to the extracted collector folder and supply `FAILURELENS_DEVICE_TOKEN` from an account-protected environment or secret store. On Linux and macOS, use the equivalent Python virtual environment and your normal account's service manager. The collector ZIP includes only the Python source and dependency list.

## Hardware coverage

Psutil provides CPU, core count, frequency, RAM and swap, root-drive capacity, aggregate disk I/O, aggregate network counters and throughput, uptime, supported battery readings, and optional process summaries. A first counter sample establishes the baseline for throughput. On Windows, NVIDIA GPU metrics are read through a functioning `nvidia-smi` installation. Supported Linux thermal and fan sensors come from Psutil. GPU metrics use the first available NVIDIA card for the summary and include per-card measurements in the hardware detail. Cached GPU readings carry an age in seconds. Other GPU vendors and Windows CPU temperature or fan sensors appear unavailable unless their adapter supplies a reading.

The collector measures its own CPU time and working set, alongside the elapsed sampling time. Optional diagnostics and network sends use separate bounded worker threads. Child-process CPU time from vendor diagnostics is outside the collector process's CPU counter.

## Local verification

The Windows 11 AMD64 smoke test used an NVIDIA GeForce RTX 3050 Laptop GPU and an isolated SQLite workspace. Seven real samples arrived over loopback HTTP and updated an authenticated WebSocket. The saved recording produced seven Parquet rows. The short two-second-cadence test measured 51.5 ms median and 1,729.9 ms maximum wall time per sampled cycle, 15.6 ms median collector CPU time and 40.4 MiB peak collector working set. CPU temperature was unavailable on the tested host. These observations describe this run and host.

## Record a safe Ollama workload

1. Enroll the device, start the collector, and open **Data Collection**.
2. Record a named idle baseline. Use **Change workload label** to start the Ollama interval.
3. Run a model already available on the device and sized for its memory. Watch real RAM, GPU, VRAM and available temperatures. Enable process summaries if you want per-process measurements.
4. Use the session note to record an observed symptom or independently measured latency. When the workload ends, mark the next interval as **Recovery**.
5. Stop the session. Give the collector time to flush any delayed samples, then save the recording as a personal dataset. Export CSV or queue preprocessing on the dataset version page.

Workload labels describe what was running. Independent outcome measurements support future prediction targets.
