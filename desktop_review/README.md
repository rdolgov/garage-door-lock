# Desktop data and training review

This separate application runs on the Windows desktop at
**http://127.0.0.1:8766/**. With home-network access enabled, your phone can use
**http://192.168.1.54:8766/** on the same home Wi-Fi. It reads the desktop capture archive and training
reports. Its Training page queues requests for Codex; the web server itself does
not run training or deployment commands and does not control the garage door.

Use the global **Images / Spot checks / Models / Training** menu. In Images, choose **Open ·
clear**, **Open · blocked**, **Closed**, **Unsure** or **Needs review** to browse
that pile. The four **Move to** buttons under each thumbnail save with one click.
The image leaves its old pile immediately after server confirmation, and counts
update automatically. **Undo last label** restores the previous labels. Needs
review is an overlapping workflow pile; Unsure includes unknown/transition views.

In Training, **Queue training** requests a verified run with the latest saved
labels at pickup. The daily time and enable switch queue schedule changes; the
applied schedule stays visible separately until Codex applies them. Requests can
be cancelled while queued. Ask Codex to process a queued request. Automatic
nightly training and the periodic queue worker are disabled. Completed results
state whether a model qualified for deployment. The page refreshes job
status automatically. See [worker and queue details](../ops/TRAINING_QUEUE.md).

## Spot checks

Open **Spot checks** to compare a recorded Pi decision with two independent
visual opinions. The desktop groups recent Open captures by recorded event
and state. You can also choose a photo directly from Images. Older manual
photos may lack a recorded Pi decision. The page marks that comparison as
unavailable and shows the reviewers’ opinions separately.

Choose a photo and send it for review. Each reviewer sees the photo and the
criteria for a clear doorway. Neither sees the Pi prediction, saved labels or
the other reviewer's answer. Check the original when a reviewer disagrees,
cannot tell whether something crosses the threshold, or you dispute the result.
Correcting a label and queuing retraining are separate choices you make.

The optional sampler runs when the desktop reindexes imported captures. It
starts with subsequent imports, takes at most one photo per import and two
per Pacific calendar day, and is off by default. Disagreements appear in the
desktop review inbox, which you can also open on a phone on home Wi-Fi.

The two reviewers use the OpenAI Responses API and require a desktop
`OPENAI_API_KEY` with access to the models shown on the page. Set it in the
desktop user environment and start the review server from a process that has
inherited it. Sending a photo uses the API account's quota. If you use this
chat instead, open a photo, copy its review request, and paste it into the
garage project chat. All spot-check records are stored in the local data
directory. Labels and training requests remain under the existing review controls.

Start it from the project directory:

```powershell
.\ops\start_desktop_review.ps1 -Open
```

The launcher reuses this project's running server. After source updates, use
`-Restart -Open` to close it normally and load the new version. It runs in the
background; closing the browser does not stop it. This desktop app is not
registered to start at Windows boot. The existing project Python environment
is used. On Windows, install `Pillow` and `tzdata` in a fresh environment
with `python -m pip install Pillow tzdata`. The sampler uses Pacific calendar days.

## Review from your phone

```powershell
.\ops\start_desktop_review.ps1 -Lan -Open
```

The launcher prints the LAN URL and remembers this mode in
`data/desktop-review/network.json`, so the existing shortcut and ordinary
restarts keep LAN access enabled. It selects the current IPv4 address on the
saved Private home-network adapter. The desktop must stay awake with the server
running; the phone must use the same home network. Cellular and isolated guest
Wi-Fi cannot reach this private service.

Windows may require an administrator-approved firewall exception. After the
LAN server is running, an administrator can apply the prepared exception with:

```powershell
.\ops\enable_desktop_review_firewall.ps1
```

If launching that script from a non-administrator session, use a visible
elevation request and approve **Yes** in Windows:

```powershell
$firewallScript = (Resolve-Path .\ops\enable_desktop_review_firewall.ps1).Path
Start-Process powershell.exe -Verb RunAs -WindowStyle Normal -ArgumentList @('-NoProfile','-File',('"'+$firewallScript+'"'))
```

The visible launch completed successfully on this installation; earlier hidden
launches timed out without displaying an actionable prompt. The resulting
exception was verified from the Pi at `192.168.1.47`: it fetched the review
health endpoint, the 349-image catalog and a JPEG thumbnail from the desktop
LAN address. The local report is `review/lan-review/pi-network-probe.json`.

The exception is limited to TCP 8766, the running Python executable, the
desktop's LAN IP, its exact home subnet and the Private profile. If Windows has
a broad Private-profile Python TCP block, the script keeps that block on every
other port. It preserves a local backup and rolls back partial changes on error.
Repeated runs verify matching rules rather than broadening them. If the desktop
IP or Python installation changes, inspect/update the named rules against the
new launcher URL. No router forwarding is needed.

Phones use the same quick labels, autosave, revision-conflict protection and
training reports as the desktop. Touch label buttons are at least 44 px tall;
mobile form fields use 16 px text. There is no separate phone dataset or sync
step. The server has no login: devices on the configured trusted home subnet
can view images and change labels.

To return to desktop-only access:

```powershell
.\ops\start_desktop_review.ps1 -LoopbackOnly
```

## Reviewing labels

The **Audit flags** pile shows photos singled out for a second look. Open a
photo to see the reason alongside its saved labels. The flag places the photo
in Needs review and excludes it from the Reviewed-only export until resolved.
A flag preserves the original door position, clearance, reviewer and notes.
Choose a quick label or save the reviewed decision in the photo editor.

Use `/?category=audit_flags` to open the pile or append
`&image=<photo SHA-256>` to open an individual photo in the editor.

### Live model trial

When a local trial worker is running, `/model-trial` compares an experimental
reading on the Pi camera with the current Pi reading. It uses the existing
desktop review address, including its home Wi-Fi access and subnet settings.
The experimental reading is display-only. The page identifies the two frame
times so that adjacent samples are easy to distinguish.

The desktop serves only the fixed trial paths from the loopback worker on
port 8782. The worker reads the Pi's preview and status. Its identity header
is `X-Garage-Trial: originals-only-v1`. The November 29 trial uses the local
checkpoint and service under `data/nightly-learning/20261129-real-only/`.

The image library deduplicates full JPEGs by their SHA-256 content. Source
aliases remain visible. Images appear newest first. Filter by door position,
clearance, review status, recording event, or filename/notes.

Use the buttons under each image to label it in one click. **Open · clear**,
**Open · blocked**, and **Closed** save immediately and mark it Reviewed.
**Unsure** records unknown door position and uncertain clearance, keeping it
marked Needs review. **Undo last label** restores the previous labels through
a new saved revision. Saving and failure messages show whether the local server
confirmed the change; other tabs cannot silently overwrite a newer review.

Open a frame for the original image, larger quick-label buttons, annotation
sources, confidence, notes, and edit history. Keys **1**, **2**, **3**, and **4**
apply the same four quick labels when you are not typing in an editor. The
default **Next image after quick label** moves to the next frame after a
successful save; switch it off to stay on the image.

Door position and clearance are separate: a closed door has
clearance **Not applicable**, while an open doorway can be **Clear**, **Blocked**,
or **Uncertain**. Transition/unknown position cannot establish clearance.

Imported visual annotations are identified as assistant annotations. The
Reviewed count includes assistant reviews; it does not imply human approval.
Choose **Needs review** to inspect ambiguous cases first. Detailed label
changes save automatically; notes save after a short pause. **Save now / retry**
or Ctrl+S retries immediately. Closing the popup or moving to another image
finishes a pending save first; a failed save keeps the draft visible. Discard
changes restores the last saved revision. Alt+Left/Right navigates the current
results. Conflicting edits in another tab are reported without silently
replacing either revision.

**Scan local files** imports new files already on this desktop and new seed
annotations. It does not download new Pi captures. User corrections survive
rescans and restarts. **Export labels** downloads JSONL for records currently
marked Reviewed, including assistant-reviewed records and their provenance.
The API also supports CSV and all-record exports.

## Training evidence

Models & training lists the selected two-stage pipeline, its door-position
and clearance components, historical models, and rejected experiments. Details
include recorded parameters, training/split metadata, limitations, checksums,
metrics and case images where available. Learned weights and reference arrays
are not sent to the browser.

The selected artifact reflects the last verified local deployment report;
the desktop app does not poll live Pi status. Recorded replays that include
training frames are labeled as reused data. Previously inspected simulations
are development/regression evidence, including the consumed 100-obstacle
bank. These results are not independent new-event validation.

## Local data

Private files remain ignored by Git:

- `data/recordings/`: copied Pi archives and full images.
- `data/desktop-review/catalog.sqlite3`: image index, saved user overlays and
  append-only review history; SQLite WAL mode with full synchronous writes.
- `data/desktop-review/images/` and `thumbs/`: content-addressed local copies.
- `data/desktop-review/assistant-annotations.json`: supplemental visual labels.
- `data/models/`, `data/audit/`, `review/reported-failure/`: training reports,
  frozen original labels, and case evidence, read without modification.
- `data/desktop-review/server.*.log`: server diagnostics.

By default the server binds only to `127.0.0.1`. Explicit LAN mode accepts only
loopback or clients from its configured private subnet, with an exact Host
allowlist. Both modes validate Origin and CSRF tokens for changes and serve
only indexed image IDs and allowlisted report cases. Remote clients cannot
shut down the server; the desktop launcher retains that control.
Back up the complete `data/desktop-review/` folder while the app is stopped;
keep the original archives and model/audit folders too. A source checkout alone
does not contain private captures, labels, or trained models.

## Verification

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s desktop_review -t . -p 'test_*.py' -v
node --test desktop_review/test_frontend.js
```

Tests use temporary datasets rather than changing the user's reviews. They
cover import deduplication, annotation provenance, restart/reindex persistence,
edit conflicts, label rules, HTTP security, report isolation and frontend
review/filter/error handling.
