# Desktop data and training review

This separate application runs on the Windows desktop at
**http://127.0.0.1:8766/**. It reads the local capture archive and training
reports. It does not connect to the Pi, train models, deploy them, or control
the garage door.

Start it from the project directory:

```powershell
.\ops\start_desktop_review.ps1 -Open
```

The launcher reuses this project's running server. After source updates, use
`-Restart -Open` to close it normally and load the new version. It runs in the
background; closing the browser does not stop it. This desktop app is not
registered to start at Windows boot. The existing project Python environment
is used; a fresh environment needs Pillow (`python -m pip install Pillow`).

## Reviewing labels

The image library deduplicates full JPEGs by their SHA-256 content. Source
aliases remain visible. Images appear newest first. Filter by door position,
clearance, review status, recording event, or filename/notes.

Open a frame to see the original image, annotation sources, confidence, notes,
and edit history. Door position and clearance are separate: a closed door has
clearance **Not applicable**, while an open doorway can be **Clear**, **Blocked**,
or **Uncertain**. Transition/unknown position cannot establish clearance.

Imported visual annotations are identified as assistant annotations. The
Reviewed count includes assistant reviews; it does not imply human approval.
Choose **Needs review** to inspect ambiguous cases first. Save your corrections
with **Save review** or Ctrl+S; Alt+Left/Right navigates the current results.
Discard changes restores the last saved revision. Conflicting edits in another
tab are reported without silently replacing either revision.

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

The server binds only to `127.0.0.1`, validates Host/Origin and CSRF tokens for
changes, and serves only indexed image IDs and allowlisted report cases.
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
