# Raised hatch at dusk, November 20, 2026

**Deployed and verified November 20 at 19:07:50 PST.** The original completed
47-case Pi replay was reused through strict checkpoint validation after power
recovery. All fresh atomic-installation, preservation and live-camera gates
passed, followed by ten healthy fresh observations. Earlier failed/interrupted
attempts remain recorded separately and were not counted as successful installs.

Deployed model:
`garage-hatch-top_rows_wider-20261121T011246Z-4f5161231855-fp32`, trained
November 20 at 17:12:46 PST. Model JSON SHA-256:
`aee0d50cd04fa585d21f8708a2be9c2c9b1ebaa9f8cdfb357d1a228b6889aed9`.
The verified selected record is:
`data/models/deployment.json`.

## Failure reproduced

The two reported manual snapshots were captured at 17:03:00 and 17:03:02 PST,
Pi frame IDs 1213 and 1214. Full-resolution visual inspection confirms a raised
vehicle hatch, an open garage door, and rear lights off. Four adjacent images
were also reviewed: three more lights-off views and one lights-on view. All six
belong to one opening event, including the manually saved frames that lacked
automatic event metadata. The user's obstruction report supplies physical
context; detector predictions do not supply labels.

The active November 15 model returned Clear on all five lights-off views. Clear
scores ranged from about 0.999923 to 0.999956, above the existing 0.9999 gate.
The nearby lights-on image remained Blocked because its Clear score, 0.999796,
missed that gate. It was not a confident learned recognition of the open hatch.
The prior hatch correction did not cover these appearances: distance to its
prototypes was about 0.918–0.940 for the lights-off images, beyond radius
0.638771. The prior Clear residual did not fire on these images either; this
failure already existed in the base scene classification.

These results show why shifting a global score cutoff is not the chosen fix.
The correction learns the reported hatch appearances and can only withdraw Clear.

## Frozen data and fitted component

The archive sync copied 202 new hash-verified originals. Only the six visually
inspected images received attributed assistant Blocked annotations. Existing
human reviews were preserved. The saved export has 532 reviewed rows; 506 have
usable confirmed Open/Closed labels for this component's plan. Earlier event
partitions remain fixed, and new ambiguous/unreviewed images are not training
labels. The reserved future 120-case bank was not opened.

The existing MobileNetV3-Large encoder, three 192 × 320 RGB views, visibility
filter, global gates, Clear corrections, older hatch vetoes and motion guard
remain. This is a fitted regional prototype veto, not a fresh CNN backpropagation
run. The current weights continue executing through the validated FP32 LiteRT
adapter with two CPU threads and Pi-matched Pillow 10.2.0 preprocessing.

Two manual originals and 16 exposure/contrast derivatives fit the positive
appearance prototypes. Ninety-one Clear originals from fitting/calibration
events and 728 derivatives constrain the radius. Four adjacent current views
are same-event comparison evidence, not independent held-out events.

Each candidate selects existing spatial CNN features and normalizes that vector
to unit length. A view is nearby when its Euclidean distance to either fitted
original prototype is at most the radius. The selected top-rows region uses
7,680 of the existing 23,040 features, at indices `[0,3840)` and `[15360,19200)`.
The largest positive fitting distance is 0.6733845; the nearest Clear fitting
distance is 0.7546090.

The selected follow-up radius is:

```text
min(1.20 × largest positive fitting distance,
    0.95 × nearest Clear fitting distance) = 0.7168785
```

For a confirmed Open view inside that region, the exported veto assigns the
Open probability mass to Blocked and forces the Clear-versus-Blocked log-odds
margin to -16. It preserves Closed/Open mass and cannot grant Clear. Both
calibrated graph outputs are updated after the existing corrections, so an
earlier Clear residual cannot override this added veto. Geometry, thresholds
and Closed/Unknown handling are unchanged.

## Four recorded fits and paired verification

| Fit | Features | Radius | Six originals Blocked | Lighting variants Blocked |
| --- | ---: | ---: | ---: | ---: |
| Upper pair | 3,840 | 0.7074968 | 6/6 | 71/84 |
| Full-view top right | 1,920 | 0.7383813 | 6/6 | 69/84 |
| Top rows | 7,680 | 0.6791481 | 6/6 | 78/84 |
| Wider top rows, selected | 7,680 | 0.7168785 | 6/6 | 84/84 |

The active baseline matched only one of the six originals and 38/84 lighting
variants. The first top-rows candidate still missed six brighter transforms,
with distances 0.679455–0.711236. A documented follow-up compared the slightly
wider fitting-only radius on the same frozen sources and consumed comparison
grid. No new source or held-event fitting was introduced. Original plan,
three-arm audit, first selected export and supersession record are retained;
the first candidate's FP32 verification was stopped before completion when the
stronger fit qualified. It was never deployed.

The final common comparison contains 2,970 inputs: the previous 2,880 cases,
six current originals and 84 current derivatives. Exactly 51 decisions improve
to Blocked: five originals and 46 derivatives. Every earlier tested state stays
unchanged, including the 135 earlier hatch originals/lighting variants and the
outside-person Clear correction. No cohort loses accuracy or correct Clear
coverage, and no new false Clear/false Closed obstacle outcome is added.

The actual selected ONNX graph and the actual exported FP32 production adapter
were independently run on every comparison input. States, stages and correction
flags match; maximum cross-backend probability difference is about 0.000011367,
with no decision changes. Four desktop workers verify separate, hash-checked
input partitions using independent production interpreters, then require one
result for every input before recording success.

Both historical closing replays remain identical, with zero Clear permission
during closing. The prior outside-person/hatch sequence also remains identical.
The new Clear / current hatch lights-toggle / Clear sequence stays Blocked on
every hatch segment and reacquires Clear after confirmation.

## Device gates and local evidence

The required Pi replay contains 47 cases with three fresh policy observations
each: six current originals, six previously missed brighter transforms, and all
35 earlier runtime sentinels. The extra replay is pinned to one CPU and bounded
by the existing thermal guard. It leaves the live detector, camera and dashboard
running. This reduces validation load after the previously observed undervoltage
incident; it does not establish that the underlying power path is repaired.

Atomic model-only installation must retain the service PID/release, settings,
Detection/collection state, originals, orientation, audio and motion behavior.
The final follow-up checks ten fresh live observations, dashboard/JPEG paths,
both collection timers and seven-day snapshot retention. No opener/GPIO action,
speaker test, runtime source installation or training schedule is part of this
update.

The actual replay matched 47/47 decisions with maximum Pi/desktop score drift
4.37e-9 under the explicit 1e-8 FP32 bound. Initial replay temperature was
68.756 C, maximum 76.826 C, with no thermal pauses. Median replay observation
time was about 750 ms under one-CPU affinity; live camera failure during this
run makes that unsuitable as a normal concurrent-production benchmark.

The camera's last frame was at 01:17:55 UTC. The Pi stayed reachable and the
webcam remained enumerated, but its capture thread waited inside the kernel's
`usb_poison_urb` path. A bounded webcam-only `USBDEVFS_RESET` also blocked in the
kernel; timeout cleanup left SIGKILL pending on that one reset process. It will
exit when the kernel operation releases. No repeated reset or replay was started.
There was no new voltage journal entry in the checked validation window; the
underlying USB stall cause is not established. Do not weaken fresh-camera gates
or mark this deployment completed because the saved-photo replay passed.

At the user's 18:02 PST reconnect confirmation, the camera still had its same
01:17:55 UTC last frame and the reset process still had SIGKILL pending in kernel
D state. USB enumeration subsequently timed out too. A normal
`sudo -n systemctl reboot` was accepted; it was not a forced shutdown or sysrq
reset. Subsequent checks did not establish a new boot: SSH accepted TCP and then
closed without a protocol banner, the dashboard was unreachable, and mDNS did
not resolve. A full Pi power cycle is therefore the remaining recovery step.
All 532 reviews remain unchanged. No fitting, replay or activation was repeated
on a camera that had not recovered; the selected registry is unchanged.

### Recovery attempt and a bounded replay-resume path

After the user's full power cycle, the Pi 3 returned with boot ID
`c883dc03-cb47-45dc-b4bc-0297aca7e0c7`, fresh Closed assessments and no remaining
reset/replay processes. All 532 reviews were unchanged. A fresh attempt started
under `deployment-after-power/`, preserving the earlier failed receipt. The
camera remained fresh in the in-replay observation, but the Pi then stopped
answering SSH, HTTP, ping and local neighbor discovery. No model activation was
verified. The local controller was stopped after exact process/command checks,
preventing late automatic activation. The remote replay's last state could not
be verified while the Pi was offline; its existing thermal guard remains bounded.
The user was asked for another power cycle. The outage cause is not established.

`ops/deploy_reviewed_model.py --resume-replay-report PRIOR-REPORT` now supports
resuming from the already completed original 47-case replay. It accepts only a
confirmed rollback caused by failed fresh-assessment checks, with the identical
candidate checksum, original baseline, immutable deployed source release,
settings, mode and every image hash, label, desktop score, decision and permission.
All three observations per case, complete unique case coverage, score tolerance,
full result/summary agreement and a passing thermal receipt remain mandatory.
The reused evidence is copied with source-file hashes and its original timestamp;
its timing is not presented as a new benchmark.

New receipts bind the SSH host-key fingerprint. Older receipts are restricted to
the original Pi 3 target through its strict saved host-key connection; they cannot
be reused for the new Pi 4 or another target. An active old replay causes refusal.
This option starts no additional inference process, but always reruns atomic
installation, fresh live assessments, rollback, and every preservation check.
Eighteen focused checkpoint/deployment tests pass, including refusal for changed
devices, releases, baselines, labels, images, scores, permissions, duplicate/missing
rows and incomplete results. The actual saved 47-case checkpoint also passed
the local reuse validator. Actual resumed deployment then passed all fresh live
and preservation checks as recorded below.

### Verified installation after recovery

The final power recovery produced boot ID
`3d490048-05fe-4555-a5ca-622da1dd1530`, fresh camera frames and the exact previous
model checksum, with no stuck reset/replay process. All 532 reviews were still
unchanged. `deployment-resumed-checkpoint/report.json` records successful atomic
installation using `--resume-replay-report deployment/report.json`; no additional
inference process was launched. The checkpoint includes the original full replay,
thermal receipt, source hashes, original completion timestamp and verified SSH
host identity. Its original inference times are reused evidence, not new timings.

Fresh checks retained the camera service PID/release, full settings, Detection
mode, capture session, originals, audio and motion behavior. Three distinct ready
assessments and five installation polls passed. Ten follow-up samples were fresh,
healthy Closed assessments; dashboard/JPEG routes, both collection timers and
seven-day snapshot retention passed. Final sampled temperature was 63.914 C and
`vcgencmd get_throttled` returned `0x0`. No new live Open/hatch event was claimed:
those cases are verified by the saved-photo comparisons and actual Pi replay.

The desktop selected registry/report now identifies `hatch-dusk-20261120`, with
`outside-person-clear-20261115` preserved as the previous deployment. Successful
recovery does not establish the root cause or long-term resolution of the earlier
USB/network interruptions. No runtime source change, opener control or speaker
test occurred during this installation.

Local evidence is under
`data/nightly-learning/20261121T010417Z-hatch-false-clear/`: `plan.json`,
`followup-plan.json`, `trials/fit-report-v2.json`, `comparison-v2.json`,
`actual-graph-v2.json`, `sequences-v2.json`, `fp32-litert-wide/production-parity.json`,
`deployment-resumed-checkpoint/report.json` and `final-live-check.json`. The earlier
`deployment/report.json` contains the passing replay and camera-gated rollback;
`deployment-after-power/` preserves the interrupted attempt. The 17,516,442-byte JSON
bundle and all photos, labels and model weights remain local.

These are fitting and consumed regression results, not independent proof of
future hatch-position or lighting reliability. Six inherited real held-photo
obstruction misses and 91/190 consumed simulation errors remain. The registry
must retain the advisory-trial designation rather than mark the full accuracy
audit passed. Training remains on explicit request only.
