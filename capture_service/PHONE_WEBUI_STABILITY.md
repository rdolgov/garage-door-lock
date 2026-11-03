# Phone connection investigation, November 3, 2026

Both the numeric IP and `pi3-robot.local` work. A hostname-only explanation is
insufficient for the intermittent phone failures.

## Evidence

The phone's persisted diagnostics recorded repeated `TypeError: Load failed`
on status and independent health reads at 05:24:39–05:25:00 UTC. These attempts
failed in 0–1 ms, with no HTTP status. The displayed assessment was already
about 14 minutes old. The phone uploaded those older events at 05:41, so server
receipt times must not be mistaken for failure times. Separate page loads and
successful recovery were recorded at 05:41:47 and 05:41:50.

The capture process was running with zero automatic service restarts. The
camera and model continued operating, mDNS advertising showed no hostname
collision, and both IPv4 and IPv6 probes succeeded. Wi-Fi signal was around
−56 dBm. Association timing and the available network journal showed no Pi
reassociation corresponding to the reported failure. These observations narrow
the investigation to the browser/connection path but do not prove a particular
Safari or router defect. They do not rule out transient packet loss.

The Pi's WLAN power saving was enabled. A 20-read-per-condition comparison gave:

| Setting | Median health response | Slowest / p95 sample | Failures |
|---|---:|---:|---:|
| Power saving on | 46 ms | 359 ms | 0/20 |
| Power saving off | 62 ms | 172 ms | 0/20 |

The smaller tail is useful for this continuously powered camera, but the median
did not improve and this short comparison cannot explain or prove the cause of
minutes-long outages. `garage-wifi-latency.service` now applies power saving off
at boot and device attachment. It runs a single `iw` command without restarting
the radio, changing credentials or pinning an access point. The official Ubuntu
`iw` package was installed without upgrading other packages. See the Linux
Wireless [power-saving documentation](https://wireless.docs.kernel.org/en/latest/en/users/documentation/iw.html#power-save).

## Recovery and correlation

The earlier update added hard deadlines, an alternate JSON read transport,
native image previews and Reconnect. A browser's broken connection session can
still reject both JSON mechanisms immediately. The additional recovery uses:

1. Thirty seconds of actual JSON transport failures, excluding ordinary HTTP
   errors such as a delayed status sampler.
2. A separate, no-store, 43-byte native image at `/api/health.gif`, independent
   of camera, model and storage locks.
3. One page reload if the native probe succeeds while JSON still fails. This
   requires a visible page, no pending control/audio action, no unsaved settings,
   and no successful status response in the meantime.
4. A five-minute reload limit stored in session storage. If storage is blocked,
   automatic reload is disabled. Real network outages never trigger a reload
   solely because JSON failed. Mutating POSTs are never replayed automatically.

Each new page records a build ID, page ID, read ID and transport with its bounded
diagnostics. Tagged reads use unique query values, avoiding reuse of an identical
read URL. `/api/diagnostics` holds the last 256 tagged server-side reads in memory:
peer address, route, code, byte count, duration and completed-write flag. It does
not retain request bodies, cookies, CSRF tokens or camera content. A completed
server write is not confirmation that the phone received it. This makes future
client/server timing comparisons possible without blocking status on log I/O.

WebKit has a [reported Safari request-freeze pattern](https://bugs.webkit.org/show_bug.cgi?id=257965)
in which one request mechanism stalls while another still works. This is useful
background for the independent probe, not proof that the report describes this
phone's exact problem. New traces are necessary to distinguish browser session
failure from loss of the phone's route to the Pi.

## Validation and installation

Client tests cover instant failures, ignored abort, hanging bodies, stale replies,
native probe success/failure, reload limits, blocked storage and retained edits.
Python checks cover the native health image, trace bounds, redaction and health
access while the collector lock is held. A loopback-only browser fixture refuses
JSON reads on its first page and permits them after reload; it uses synthetic
camera data and never contacts hardware.
The real browser test rejected 17 API reads, then recovered with exactly one
automatic reload and two distinct page IDs. Native HTTP succeeded during the
simulated API outage. The 38 client and 245 Python regression cases pass.
After installation, 60 further reads across numeric IPv4, numeric IPv6 and the
hostname all succeeded: median 94 ms, p95 172 ms and maximum 375 ms. Browser
review showed live Closed status and updating previews. Tagged browser reads
appeared in the actual Pi trace with matching page IDs and successful writes.

The dashboard installer clones the current Pi release and can explicitly patch
only the static assets plus `server.py` and `web_diagnostics.py` for this update.
It verifies other source files, model hash, settings, mode, session and all saved
JPEG hashes. Existing model and inference code are retained. Local detailed
evidence is under `review/phone-instability-*/`; it remains ignored by Git.
