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

## November 5 recurrence: snapshot race and a native fallback

At 03:41:55–03:41:56 UTC, numeric IP and hostname health/status reads succeeded
in 63–250 ms while the camera and model continued running. PID 61269 had zero
automatic restarts. Wi-Fi power saving remained off, signal was −55 dBm, and
the network journal had no entries around the report. These observations do
not establish what failed on the phone: no fresh phone diagnostics had reached
the Pi. The last uploaded phone events preceded this report.

One separate desktop interruption is directly correlated: tagged status read
`page_mw09zvtt_chunesu8ej_1yor` received 503 at 03:42:23 UTC after a manual
snapshot at 03:42:22. The server completed that response in 415 ms; the next
health read succeeded in 1.8 ms, and status recovered three seconds later.
Snapshot completion invalidates any status sample started before the write.
Previously that race rejected the waiting read immediately even if enough
of its one-second deadline remained to collect a fresh result.

`StatusProbe` now allows one replacement after an invalidated callback finishes,
within the original deadline. It still has only one active callback, rejects
stale and pre-control results, bounds repeated invalidations and never serves
an old completed result as a new sample. This repairs the reproduced race;
it does not prove the same race caused the phone's longer connection failure.

The header's **Simple view** opens `/simple`: server-rendered status, a native
camera image and a standard CSRF-protected snapshot form. It uses no JavaScript,
fetch or XHR, so those browser read sessions are no longer required to check
the door or save a photo. Native page loads refresh every four seconds. CSS
expires the assessment after six seconds if a page stops refreshing. A saved
snapshot returns a 303 redirect; later refreshes cannot repeat its POST. Delayed
status shows unavailable rather than reusing Clear, while the native snapshot
form remains available. Simple-page reads join the bounded server diagnostics.

Six native-page/form tests cover current and stale status, blocked samplers,
CSRF/origin/exact-body validation, escaped metadata, one-save redirect behavior
and camera failure. The expanded capture-service suite passed 257 tests; the
25 polling-client tests also pass. Browser visual review was attempted against
a synthetic local fixture, but Computer Use stopped before input because it
could not determine the Windows browser URL confidently enough to enforce its
policy. No successful visual review is claimed. Local detailed evidence is in
`review/webui-recurrence-20261105/`. The installer now permits the narrow status
module alongside the HTTP sources, preserving unrelated runtime files.

The combined runtime/UI update is installed at
`/opt/garage-capture/releases/dashboard-20261105t035223z`, PID 346649. The
installer and follow-up checks retained the v31 model hash, capture settings,
mode, all original JPEG hashes, audio files/settings, service unit and both
snapshot timers. Ten real reads across hostname and numeric-IP full/simple
pages, health, status and preview all succeeded in 31–312 ms. One authorized
native form save returned 303 in 438 ms and created frame 448; two following
GET refreshes did not save it again. This commissioning frame remains
unreviewed and outside the current frozen training set. The opt-in door-quality
runtime was staged in the same restart; v31's model configuration remains
unchanged, so that new quality option is not enabled by the runtime update.

## November 10 preview independence

The full dashboard used to suspend native JPEG requests when `/api/status`
failed or went stale, even if the JPEG endpoint still worked. The preview now
loads and retries independently of status. It still expires after six seconds
without a new image, pauses when the browser is offline or hidden, and cancels
obsolete loads on reconnect. Door assessments and controls still require fresh
status. The browser regression test covers a working preview with an unavailable
status API and expiration when image delivery subsequently stops.

The camera and both preview routes responded during the incident investigation.
No matching camera disconnect or failing-client request was captured in the
available Pi logs, so the dashboard dependency is a reproduced failure mode
whose connection to the original client outage remains unconfirmed.
