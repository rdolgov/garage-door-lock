"""Read-only, curated views of local training runs; never exposes model arrays."""
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
import threading

_LOCK = threading.RLock()
_CACHE = {}
_HASHES = {}
MAX_CASES = 1000
TITLES = {
    'hatch-dusk-20261120': ('Raised hatch at dusk · lights on and off', 'Regional hatch correction', 'candidate', 'Six current hatch-open originals and all 84 lighting variants are Blocked. Four regional fits were compared; actual ONNX/FP32 checks cover 2970 inputs with every earlier tested decision retained. Inherited obstacle misses remain.'),
    'outside-person-clear-20261115': ('Person outside the doorway · Clear correction', 'Scoped Clear correction', 'candidate', 'Both reviewed outside-person poses are Clear; all 135 known raised-hatch originals and lighting variants remain Blocked. Actual ONNX/FP32 comparisons cover 2880 inputs. Inherited obstacle misses remain.'),
    'hatch-lights-off-20261114': ('Raised hatch · rear lights on and off', 'Regional hatch correction', 'candidate', 'Five current trunk-open originals and all 70 lighting derivatives are Blocked; previous tested Clear decisions remain. Actual ONNX/FP32 checks cover 2805 cases, and strict Pi replay matched 30/30 sentinels. Inherited obstacle misses remain.'),
    'clear-correction-20261114': ('Morning Clear correction · November 14', 'Scoped Clear fit', 'candidate', 'Five recipes compared. The selected residual corrects eight current Clear originals and 110/112 lighting derivatives while retaining previous tested decisions and the raised-hatch veto. See deployment receipt and inherited obstacle misses.'),
    'v43-scoped-motion-pi': ('Scoped dusk correction and door motion', 'Advisory Pi trial', 'archived', 'Preserves v40 held decisions, corrects the dusk fitting photo, and withdraws Clear when the motion check detects door movement.'),
    'v43-controlled-retraining-sweep': ('Controlled retraining sweep', 'Ten-fit study', 'rejected', 'The scoped v40 update corrected the dusk photo and preserved every held, held-lighting, and simulated decision. Existing obstacle misses remain.'),
    'v42-rear-lights-retrain': ('Rear-lights-on dusk retrain', 'Three-state retrain', 'rejected', 'The newest lights-on photo was added to the dusk fitting event. The retrain called all three photos Clear and scored 86/96 on the same held photos, with more obstruction errors than v40.'),
    'v41-recent-clear-retrain': ('Two dusk Clear snapshots', 'Three-state retrain', 'rejected', 'Both new fitting photos match Open/Clear. The retrain dropped from 90 to 85 correct on the same 96 readable held photos, with four more missed obstructions.'),
    'contrast-v40-comparison': ('Readability filter and dark frames', 'Low-contrast study', 'rejected', 'The calibrated Large matched 90 of 96 readable held labels. Twelve dark photos were scored separately as assumed Closed. The model missed six real obstructions and the shortcut hid one simulated dark obstruction.'),
    'direct-large-v39-comparison': ('Direct Large retrain', 'Three-state model study', 'rejected', 'One MobileNetV3-Large retrained with the latest saved labels and fit-only synthetic examples. Simulation recall improved to 156/158. The direct model scored 83/108 and still misclassified held real obstructions.'),
    'shared-heads-v38-comparison': ('Shared encoder and parallel heads', 'Architecture study', 'rejected', 'Six single-encoder CNNs with separate door and obstruction outputs. Parallel warnings recover some live Unknowns, but the best exact-label variant misclassifies seven held obstructions as Clear or Closed.'),
    'opening-crop-v37-comparison': ('Opening crop comparison', 'Crop and input size study', 'rejected', 'Four fresh CNNs trained and replayed with fixed input crops. Tight 128 × 320 plus its cropped guard reduces relit false warnings and preserves tested obstacle decisions. Held full-detector score is 89/108 versus 90/108 live. Research only.'),
    'accuracy-target-v36': ('95% accuracy study', 'Historical replay', 'rejected', 'The combined research model scored 104/108 with legacy dark Closed calls and 92/96 on visible doorway images. Its strict score is 92/108 across all held labels. Includes exact clearance, motion and obstacle comparisons.'),
    'reclassified-v35-capacity-comparison': ('Reclassified photos · Small versus Large', 'Capacity study', 'rejected', 'Three fresh GPU-trained MobileNetV3 networks and six hybrid comparisons on 474 saved reviews. The larger models recover more Clear views but add held or relit obstacle misses. No candidate was installed; v31 remains selected.'),
    'time-window-v34-comparison': ('7:46–7:49 PM photos · training comparison', 'Rejected study', 'rejected', 'All five requested-window originals downloaded and hash-verified. Four Clear photos plus three adjacent Clear views used in four new fits; one ambiguous person/jamb view remains Needs review. Held Blocked regressions prevent deployment; v31 remains installed.'),
    'night-v33-comparison': ('Night views · correction trials', 'Rejected study', 'rejected', '25 completed forest/veto fits with retained Small/Large CNN features. Final fitting corrects the five new Clear photos, but conditional held-case checks still regress. No candidate qualified or was installed; v31 remains selected. Image433 was first held and then explicitly consumed by phase2 fitting.'),
    'lighting-approach-v32-study': ('Recurring morning warnings · approach study', 'Generalization study', 'rejected', '39 successful fits across 13 fixed recipes. Door position was correct; clearance generalization failed. No candidate both improves the prior-day-to-today test and preserves obstacle checks. v31 remains installed. Includes edge, forest, linear and localized-shadow experiments.'),
    'door-first-v31-retained-d24-final': ('Morning Clear · depth24 veto', 'Two-stage pipeline', 'candidate', 'Two new Clear originals, one morning event; 147 Open originals in final forest fits. Retained CNN and boundaries. 120/567 lighting warnings versus v30 133; identical Clear-bank acceptance. See full experiment and Pi evidence.'),
    'v31-clearance-retained-d24-final': ('Morning Clear · retained CNN, updated forests', 'Clearance component', 'candidate_component', 'Existing MobileNet encoder fitted on 82 originals; fusion and veto refitted on 147 Open originals. Fusion boundary and veto 0.3 unchanged. Final replay overlaps fitting.'),
    'v31-guard-d24-final': ('Morning Clear · depth24 independent veto', 'Clearance guard', 'candidate_component', '128 trees, depth24, garage-v2 lighting weight 1 and Blocked training cost 2. Parent veto stays 0.3. Standalone automatic thresholds are diagnostics.'),
    'door-first-v31-retained-d32-final': ('Morning control · depth32 veto', 'Capacity experiment', 'rejected', '123/567 lighting warnings; best depth24 recipe has 120. Both recent originals corrected; one additional synthetic Clear-bank warning versus v30.'),
    'door-first-v31-small-d32-final': ('Fresh Small · full hybrid comparison', 'Capacity experiment', 'rejected', '137/567 final lighting warnings versus 133 for active v30. Small encoder fitted on 90 originals did not improve final false warnings.'),
    'door-first-v31-large-d32-final': ('Fresh Large · full hybrid comparison', 'Capacity experiment', 'rejected', '127/567 final lighting warnings; retained encoder with depth24 veto has 120. The 3.2x encoder parameters did not justify replacing the faster model.'),
    'door-first-v31-large-deeper-d32-final': ('Deeper Large · full hybrid comparison', 'Capacity experiment', 'rejected', 'Best prototype lighting result 199/567, but final refit has 129/567 warnings. Six encoder blocks fine-tuned; not selected from the full comparisons.'),
    'door-first-v31-large-hr-d32-final': ('High-resolution Large · full hybrid comparison', 'Capacity experiment', 'rejected', '122/567 final lighting warnings versus 120 for the best retained model. Three 256x448 crops; more input detail did not win the final comparison.'),
    'door-first-v30-final': ('Evening brake lights · Clear correction', 'Two-stage pipeline', 'candidate', 'Two new Clear snapshots form one evening brake-light event. Both forests refitted on145 Open originals; exact CNN, door head and boundaries retained. Inspect paired, lighting and actual Pi evidence.'),
    'v30-clearance-final': ('Evening Clear · updated fusion and veto', 'Clearance component', 'candidate_component', '145 reviewed Open originals, retained MobileNet encoder and fixed fusion/veto boundaries. Final replay overlaps fitting.'),
    'v30-guard-final': ('Evening Clear · edge veto refit', 'Clearance guard', 'candidate_component', '128 trees, depth32, garage-v2 illumination and Blocked fitting cost2. Standalone thresholds are diagnostic; parent veto remains0.3.'),
    'door-first-v29-morning-final': ('Morning snapshots · targeted veto correction', 'Two-stage pipeline', 'candidate', 'Four user-confirmed Clear photos form one new morning event. Retains the deployed door, MobileNet encoder, fusion forest and decision thresholds; refits the separate veto on 143 Open originals. Inspect the full obstacle, lighting, sequence and actual Pi evidence.'),
    'v29-clearance-final': ('MobileNet + morning-corrected veto', 'Clearance component', 'candidate_component', 'Retained 139-source fusion and Small encoder, combined with the separately retrained 143-source veto. Both checks must accept Clear at the existing fixed boundaries.'),
    'v29-guard-final': ('Morning correction · cost-sensitive edge veto', 'Clearance guard', 'candidate_component', '128 trees, depth32 and garage-v2 lighting on both classes. Missed-obstacle fitting cost is doubled after event/class balancing. The parent pipeline retains veto0.3; standalone calibration is diagnostic.'),
    'larger-v28-comparison': ('Larger models · capacity, detail and lighting', 'Experiment ledger', 'archived', 'No v28 model qualifies; verified v27 is retained. Five parallel CUDA architecture trials, gradient-only checks, full refits and actual Pi benchmarks. Includes rejected recipes; historical events are consumed development evidence.'),
    'door-first-larger-v28-final': ('Large · full refit not selected', 'Two-stage experiment', 'rejected', '112/495 Clear lighting warnings versus live 111/495, with no added recorded obstacle misses. About 1.2 seconds per Open image. No improvement to justify replacing the faster live model; never installed.'),
    'door-first-larger-v28-combined-final': ('Large + gradient veto · refit rejected', 'Two-stage experiment', 'rejected', '135/495 Clear lighting warnings versus live 111/495. Recorded obstacle checks pass, but the final lighting comparison is worse. Never installed.'),
    'larger-v28-control': ('Small · matched v28 control', 'Encoder experiment', 'archived', '927,008 encoder parameters, three 192×320 crops. Guarded prototype: 195/495 Clear lighting warnings and no consumed obstacle misses.'),
    'larger-v28-large': ('Large · 3.2× encoder capacity', 'Encoder experiment', 'archived', '2,971,952 encoder parameters, three 192×320 crops. Guarded prototype: 183/495 lighting warnings. Actual Pi Open inference about 1.2 seconds; calibration alone does not qualify a release.'),
    'larger-v28-small-hr': ('Small · higher input resolution', 'Encoder experiment', 'rejected', 'Three 256×448 crops. More detail increased prototype lighting warnings to 233/495 versus control 195; not selected for final refit.'),
    'larger-v28-large-hr': ('Large · higher input resolution', 'Encoder experiment', 'rejected', 'Three 256×448 crops. Prototype 186/495 lighting warnings, worse than standard Large 183. About 1.9 seconds per Open image on actual Pi; not selected for final refit.'),
    'larger-v28-strip': ('Small · extra closing-strip crop', 'Encoder experiment', 'rejected', 'Four 160×448 crops include a dedicated strip. Prototype195/495 lighting warnings, equal to the three-crop control; not selected for final refit.'),
    'door-first-gradient-v28-final': ('Gradient-only veto · refit rejected', 'Two-stage experiment', 'rejected', 'Preserved recorded obstacle checks but increased final Clear lighting warnings to 138/495 versus live 111/495. Never installed.'),
    'gradient-guard-v28-final128': ('Gradient-only veto · full refit', 'Veto experiment', 'archived', 'Uses 5,292 HOG columns and disables 784 grayscale columns. Its final Small pipeline did not improve the live lighting warning count; see the larger-model ledger.'),
    'door-first-gpu-v27-final-tight': ('GPU-trained hybrid · stricter lighting veto', 'Two-stage pipeline', 'candidate', 'CUDA-trained MobileNet and illumination-trained veto at 0.3. Final development lighting warnings are 111/495 versus 172/495, with no missed lighting obstacles. Original replay overlaps fitting; seven existing door Unknown cases remain.'),
    'gpu-fusion-v27-final-tight': ('GPU MobileNet + edges · strict clearance', 'Clearance component', 'candidate_component', 'Gentle encoder, 128-tree fusion and stronger-light veto at 0.3. This post-failure development operating point preserves obstacle checks; scores are not safety probabilities.'),
    'door-first-gpu-v27-release': ('GPU refit · loose-veto regression', 'Two-stage experiment', 'rejected', 'The initial final refit at veto 0.4 reduced lighting warnings to 101/495 but missed one dim obstacle variant. Never installed; the stricter candidate replaces it.'),
    'gpu-fusion-release-v27': ('GPU refit · veto 0.4 rejected', 'Clearance experiment', 'rejected', 'One dim obstacle variant was falsely Clear after final refitting. Never installed.'),
    'gpu-guard-final-v27': ('Lighting-trained edge veto · release', 'Clearance guard', 'candidate_component', '139 reviewed Open sources with garage-v2 illumination variation. The strict parent uses this forest only as a score veto at 0.3; its standalone classifier boundaries are training diagnostics.'),
    'gpu-v27-comparison': ('RTX 5090 · parallel experiment comparison', 'Experiment ledger', 'archived', 'Six CUDA trials with three concurrent workers, plus four lighting-veto recipes. Compares all recipes on the same event split, including rejected models. See the evaluations and final selection decision.'),
    'gpu-v27-gentle': ('GPU · gentle fine-tuning', 'Raw clearance classifier / encoder trial', 'archived', 'Low learning rate, four fine-tuned blocks and lighter augmentation. Evaluated as an encoder in the guarded hybrid; raw training metrics alone do not approve deployment.'),
    'gpu-v27-synthetic8': ('GPU · eight synthetic interventions', 'Raw clearance classifier / encoder trial', 'archived', 'Six fine-tuned blocks and eight fitting-only interventions per Clear source. See the experiment comparison for guarded pipeline outcomes.'),
    'gpu-v27-deep-light': ('GPU · deeper fine-tuning and stronger light', 'Raw clearance classifier / encoder trial', 'archived', 'Twelve fine-tuned blocks, stronger lighting changes and at least two fine-tuning epochs before selection.'),
    'gpu-v27-auxiliary16': ('GPU · auxiliary Closed and transition views', 'Raw clearance classifier / encoder trial', 'archived', 'Sixteen fitting-only interventions per Clear source and auxiliary non-open negatives. See the matched-event comparison before judging this trial.'),
    'gpu-v27-door-gentle': ('GPU door · gentle trial rejected', 'Door-position experiment', 'rejected', 'Good calibration loss did not transfer: one reviewed obstacle was mistaken for Closed, and a transitional view became Clear. Never installed.'),
    'gpu-v27-door-deep': ('GPU door · deeper trial rejected', 'Door-position experiment', 'rejected', 'Rejected 160 known Closed views and let a transitional view become Clear. Never installed.'),
    'gpu-v27-smoke': ('CUDA runtime and export check', 'Runtime verification', 'archived', 'One-epoch CUDA forward/backward and ONNX export smoke check. Not a deployment candidate.'),
    'door-first-mobilenet-v26': ('MobileNet hybrid · reviewed release', 'Two-stage pipeline', 'candidate', 'Retains the verified door-position head. Open-door clearance combines MobileNetV3-Small, detailed edges and a separate edge veto. Final replay includes fitting data; inspect the remaining Unknown cases and lighting false warnings.'),
    'mobilenet-clearance-fusion-v26-guarded': ('MobileNet + edges · guarded clearance', 'Clearance component', 'candidate_component', 'CNN spatial features plus HOG and 128 ExtraTrees, with an independent edge veto. Refitted on 139 reviewed open-door sources after event-separated recipe comparison.'),
    'clearance-edge-v26': ('Independent edge veto · reviewed refit', 'Clearance guard', 'candidate_component', 'Can withdraw Clear when edge evidence indicates an obstacle. It cannot grant Clear on its own.'),
    'mobilenet-clearance-fusion-v26-refit': ('MobileNet fusion · before final guard', 'Clearance experiment', 'superseded', 'Intermediate refit. Its automatic cutoff was replaced by the frozen prototype boundary and independent edge veto.'),
    'mobilenet-clearance-fusion-v25-guarded': ('MobileNet hybrid · event-separated prototype', 'Clearance experiment', 'superseded', 'Recipe comparison against an edge-only forest fitted to the same 82 originals. Retains 22/24 event-held Clear views and warns on all 15 conditional obstacle views; these events are consumed development evidence.'),
    'mobilenet-clearance-fusion-v25-calibrated': ('MobileNet fusion · missing edge veto', 'Clearance experiment', 'rejected', 'Calibration preserved clear-scene coverage, but four consumed obstacle-bank cases were missed. Never installed.'),
    'mobilenet-clearance-fusion-v25': ('MobileNet fusion · overly narrow boundary', 'Clearance experiment', 'rejected', 'Initial automatic cutoff rejected all calibration Clear scenes. Superseded before deployment.'),
    'mobilenet-clearance-v25-a': ('MobileNet classifier · two detail views', 'Clearance experiment', 'rejected', 'Missed small obstacles and partly closing-door views. Never installed.'),
    'mobilenet-clearance-v25-b': ('MobileNet classifier · lower-rate trial', 'Clearance experiment', 'rejected', 'Did not improve obstacle coverage enough to qualify. Never installed.'),
    'mobilenet-clearance-v25-c': ('MobileNet classifier · spatial context', 'Encoder source / rejected classifier', 'rejected', 'The standalone classifier missed obstacles. Its fine-tuned spatial encoder is reused by the guarded hybrid; the classifier itself is not deployed.'),
    'mobilenet-clearance-v25-d2': ('MobileNet classifier · auxiliary negatives', 'Clearance experiment', 'rejected', 'Accepted only 1/10 calibration Clear views and still missed consumed obstacle cases. Never installed.'),
    'mobilenet-door-v25-a': ('CNN door position · top crop', 'Door-position experiment', 'rejected', 'Admitted a false Closed and a transitional Clear view. The existing door head was retained.'),
    'mobilenet-door-v25-b': ('CNN door position · fine-tuned trial', 'Door-position experiment', 'rejected', 'Did not outperform the existing door-position head. Never installed.'),
    'mobilenet-door-v25-c': ('CNN door position · full-height context', 'Door-position experiment', 'rejected', 'Strict gating rejected many known Closed views; transitional decisions remained unsuitable. Never installed.'),
    'door-first-fair-v25': ('Paired edge-only baseline · 82 sources', 'Comparison baseline', 'superseded', 'Edge-only recipe fitted on the same events as the hybrid prototype; supports a matched-data comparison.'),
    'door-first-mobilenet-v25': ('Two-CNN pipeline · initial trial', 'Two-stage experiment', 'rejected', 'Door and clearance regressions prevented installation.'),
    'door-first-mobilenet-v25-c': ('CNN clearance · context trial pipeline', 'Two-stage experiment', 'rejected', 'Standalone context classifier missed small obstacle cases; never installed.'),
    'door-first-mobilenet-v25-d': ('CNN clearance · auxiliary-negative pipeline', 'Two-stage experiment', 'rejected', 'Insufficient Clear coverage and obstacle regressions; never installed.'),
    'door-first-mobilenet-fusion-v25': ('Fusion pipeline · before edge veto', 'Two-stage experiment', 'rejected', 'Four consumed bank obstacles were missed; never installed.'),
    'door-first-mobilenet-fusion-v25-guarded': ('Guarded fusion pipeline · prototype', 'Two-stage experiment', 'superseded', 'Matched-event recipe used for v26 final refit, not a separate live deployment.'),
    'mobilenet-clearance-v25-d': ('MobileNet training · interrupted before fit', 'Failed experiment', 'failed', 'Missing import stopped this run before fitting; fixed and rerun as D2.'),
    'door-fair-v25': ('Door refit · failed quality probes', 'Door-position experiment', 'rejected', 'Uniform-image probes failed. Never installed.'),
    'door-first-recent-v24': ('Night snapshots · false-warning correction', 'Previous pipeline', 'superseded', 'Previous deployment before the MobileNet hybrid. Three Clear night snapshots were incorporated; its clearance head predates some later Blocked corrections.'),
    'clearance-recent-v24-calibrated': ('Clearance · new night snapshots', 'Previous clearance component', 'superseded', '115 real Open sources, 128 trees and depth 24. Replaced by the guarded MobileNet hybrid using the newer reviewed labels.'),
    'clearance-recent-v22-deep128d24': ('Night refit · automatic cutoff', 'Clearance experiment', 'superseded', 'Fitting candidate before paired calibration. The 0.03 calibrated version retains baseline held-event Clear coverage.'),
    'door-first-recent-v22': ('Night refit · depth 18 trial', 'Two-stage experiment', 'superseded', 'Fixed the three original snapshots but covered fewer lighting stress views than the selected 128-tree candidate.'),
    'door-first-recent-v23': ('Night refit · deeper 80-tree trial', 'Two-stage experiment', 'superseded', 'Fixed originals and preserved critical checks; selected candidate has fewer lighting-grid warnings and fewer transformed CV misses.'),
    'clearance-recent-v22-calibrated': ('Night refit · depth 18 boundary', 'Clearance experiment', 'superseded', 'The paired 0.04 cutoff preserved original obstacle checks; the 128-tree candidate was selected for broader source-transform support.'),
    'clearance-recent-v23-calibrated': ('Night refit · deeper 80-tree boundary', 'Clearance experiment', 'superseded', 'Paired 0.03 cutoff, before selecting the 128-tree candidate.'),
    'clearance-recent-v22-deep80': ('Night refit · depth 18 source', 'Clearance experiment', 'superseded', 'Initial automatic cutoff reduced held-event Clear coverage; paired calibration was required.'),
    'clearance-recent-v22-deep80d24': ('Night refit · depth 24 source', 'Clearance experiment', 'superseded', 'Deeper forest experiment before paired calibration.'),
    'clearance-recent-v25-deep80': ('Night + strong lighting · held-event miss', 'Clearance experiment', 'rejected', 'The strongest fitting-admissible choices still missed a held-event original obstacle; not deployed.'),
    'clearance-recent-v26-deep128': ('Night + strong lighting · 128-tree source', 'Clearance experiment', 'superseded', 'Strong-light augmentation candidate before paired calibration and sequence rejection.'),
    'clearance-recent-v26-calibrated': ('Night + strong lighting · night flicker', 'Clearance experiment', 'rejected', 'Paired original obstacle checks passed, but the old clear sequence had two warnings and six state flips; not deployed.'),
    'door-first-recent-v26': ('Strong lighting · sequence failed', 'Two-stage experiment', 'rejected', 'Two false warnings and six state changes in the consumed clear night sequence. The stable v24 candidate is retained instead.'),
    'door-first-light-v21': ('Lighting update · not deployed', 'Two-stage experiment', 'rejected', 'Reduced lighting-grid false warnings by 23%, but missed two held-event obstacles versus zero for the selected component. Latest reported snapshots were not present on the Pi.'),
    'clearance-light-v21-calibrated': ('Lighting coverage · held-event regression', 'Clearance experiment', 'rejected', 'Weighted exposure/shadow training plus a 0.06 boundary restores the night sequence, but worsens held-event obstacle rejection. Not deployed.'),
    'clearance-light-v21-deep80': ('Weighted lighting · before calibration', 'Clearance experiment', 'superseded', 'Real photos dominate stronger light simulations. Automatic 0.02 cutoff still rejects some previously clear night frames.'),
    'door-first-light-v20': ('Strong lighting · night regression', 'Two-stage experiment', 'rejected', 'The 128-tree automatic-cutoff candidate warned on the recorded clear night sequence. Not deployed.'),
    'clearance-light-v20-deep80': ('Strong lighting · fitting failed', 'Clearance experiment', 'rejected', 'Depth-18 fitting could not retain clear coverage without admitting altered obstacle images.'),
    'clearance-light-v20-deep128': ('Strong lighting · 128 trees', 'Clearance experiment', 'superseded', 'Passed fitting gates but its automatic cutoff regressed the night sequence; calibration worsened held-event obstacle rejection.'),
    'clearance-light-v20-deep80d26': ('Strong lighting · deeper 80 trees', 'Clearance experiment', 'rejected', 'Automatic cutoff rejected the night clear sequence. Raising it enough to restore the sequence worsened held-event obstacle rejection.'),
    'door-first-recent-v19': ('Recent snapshots · morning lighting update', 'Two-stage pipeline', 'superseded', 'Previous deployment before the three new Clear night snapshots. The door-position head is retained by v24; Unknown still speaks once and stays quiet.'),
    'door-recent-v19-references': ('Door position · reviewed dark references', 'Door-position component', 'candidate_component', 'Adds two hash-verified Closed references with all learned arrays, confidence thresholds and distance gates fixed.'),
    'door-first-recent-v18': ('Quality guard · live check rolled back', 'Two-stage experiment', 'rejected', 'Recorded checks passed, but later dark imagery remained Unknown; v19 adds the reviewed dark references and distinguishes valid abstention from application failure.'),
    'door-recent-v18-quality': ('Door position · explicit image-quality guard', 'Door-position component', 'candidate_component', 'Rejects uniform door ROIs before classification; the calibrated radius covers supported lit/dark appearances.'),
    'door-first-recent-v17': ('Distance-only guard · live check rolled back', 'Two-stage experiment', 'rejected', 'Recorded checks passed but a later dark Closed frame still exceeded the view radius; replaced by the explicit quality guard in v18.'),
    'door-recent-v17-guarded': ('Door position · distance-only quality guard', 'Door-position experiment', 'superseded', 'Rejected blank probes but was too narrow for later dark-image variation; the learned arrays are retained by the v18 quality-guard component.'),
    'door-recent-v17-c1': ('Empty-garage fit · quality check failed', 'Door-position experiment', 'rejected', 'Recorded positives matched, but the initial radius admitted blank probes; the guarded artifact replaces it.'),
    'door-first-recent-v16': ('Morning clearance · live check rolled back', 'Two-stage experiment', 'rejected', 'Passed recorded replay, then rolled back when the shared door head rejected the newly dark empty-garage view. Clearance component retained in v17.'),
    'clearance-recent-v16-calibrated': ('Clearance · morning reflections', 'Clearance component', 'candidate_component', 'An 80-tree refit includes the two bright open-clear snapshots; calibrated at 0.0625 with reused sequence and obstacle checks.'),
    'clearance-recent-v16-deep80': ('Morning clearance · automatic cutoff', 'Clearance experiment', 'superseded', 'Automatic 0.03 cutoff passed fitting checks but warned on the reused night clear sequence; calibrated version selected instead.'),
    'door-first-recent-v15': ('Morning closed-door update', 'Two-stage pipeline', 'candidate', 'Door-position refit includes three recent closed snapshots; the verified clearance component is unchanged.'),
    'door-recent-v15-c1': ('Door position · morning and dark closed views', 'Door-position component', 'candidate_component', 'Refitted on 322 reviewed open/closed images, including three new manual snapshots. Recorded checks include fitting images.'),
    'door-first-stable-v14': ('Clear-scene stability update', 'Two-stage pipeline', 'candidate', 'Calibrated from the observed clear-scene flicker; includes ordered before/after replay.'),
    'clearance-stable-v14': ('Clearance · noise calibration', 'Clearance component', 'candidate_component', 'Existing forest with a 0.10 clear cutoff; no added warning delay.'),
    'door-first-flicker-v13': ('Flicker refit · rejected', 'Two-stage experiment', 'rejected', 'Refit selected a 0.03 cutoff and warned on 14/16 later clear frames.'),
    'clearance-flicker-v13': ('Clearance refit · rejected', 'Clearance experiment', 'rejected', 'Fresh manual clear frames fitted, but the automatic cutoff made same-scene warnings worse.'),
    'door-first-reviewed-v12': ('Completed reviews → door first', 'Previous pipeline', 'superseded', 'Previous reviewed bundle; its cutoff caused clear/blocked flicker in the later clear scene.'),
    'door-reviewed-v12-final': ('Door position · completed reviews', 'Door-position component', 'candidate_component', 'Refitted with the two user-confirmed dark closed images; blank/noise calibration retained.'),
    'door-reviewed-v12': ('Completed reviews · weak fit', 'Door-position experiment', 'rejected', 'Default C=0.01 left nine known images uncertain; never deployed.'),
    'door-reviewed-v12-c1': ('Completed reviews · before quality guard', 'Door-position experiment', 'rejected', 'Matched recorded labels but misclassified blank frames as closed; never deployed.'),
    'door-first-night-v10': ('Night lighting → door first', 'Previous pipeline', 'superseded', 'Previous night update; replaced after the two final dark-image reviews.'),
    'door-night-v10-gated': ('Door position · night lighting', 'Door-position component', 'superseded', 'Previous night fit, before the two final dark-image reviews.'),
    'clearance-night-v10-deep80': ('Clear / blocked · night lighting', 'Clearance component', 'superseded', 'Source forest retained by the newer noise-calibration component, with an updated cutoff.'),
    'door-night-v9-linear': ('Door position · broad reference gate', 'Door-position experiment', 'rejected', 'Recognized supported night views but admitted six unrelated or transitional views.'),
    'clearance-night-v9': ('Night clearance · depth 14', 'Clearance experiment', 'rejected', 'Four transformed obstacle views were falsely clear; never deployed.'),
    'clearance-night-v11-deep128': ('Night clearance · 128 trees', 'Clearance experiment', 'superseded', 'Passed fitting checks but accepted fewer held-event clear views than the smaller 80-tree candidate.'),
    'door-first-v8': ('Reviewed labels → door first', 'Previous pipeline', 'superseded', 'Previous saved-review update; replaced after the nighttime lighting checks.'),
    'door-reviewed-v8': ('Door position · reviewed update', 'Door-position component', 'superseded', 'Previous event-balanced door-position fit, before the new night session.'),
    'clearance-reviewed-v8': ('Clear / blocked · reviewed update', 'Clearance component', 'superseded', 'Previous clearance fit with saved user corrections; replaced by the nighttime refit.'),
    'door-first-v7': ('Reviewed labels · earlier preprocessing', 'Previous pipeline', 'superseded', 'Earlier reviewed candidate; its desktop resizing profile differed from the Pi.'),
    'door-reviewed-v7': ('Door position · earlier reviewed fit', 'Door-position component', 'superseded', 'Previous reviewed fit; replaced by the Pi-matched preprocessing update.'),
    'clearance-reviewed-v7': ('Clear / blocked · earlier reviewed fit', 'Clearance component', 'superseded', 'Previous reviewed fit; replaced by the Pi-matched preprocessing update.'),
    'door-first-v6': ('Door first → clear path', 'Two-stage pipeline', 'selected', 'Selected pipeline; clearance runs only after a confirmed open door.'),
    'spatial-v2': ('Local clear / not-clear model', 'Clearance component', 'selected_component', 'Selected second-stage component. Final recorded replay includes training examples.'),
    'door-state-v2': ('Independent door-position model', 'Door-position component', 'selected_component', 'Selected first-stage component; it does not judge obstacle clearance.'),
    'clear-scene-v1': ('Clear-only learning · strict', 'Clear-only experiment', 'rejected', 'Rejected too many normal clear scenes.'),
    'clear-scene-v2': ('Clear-only learning · wider coverage', 'Clear-only experiment', 'rejected', 'Wider acceptance admitted three tiny boxes and one thin simulated bar.'),
    'clear-embedding-v1': ('Clear-only visual references', 'Clear-only experiment', 'rejected', 'Rejected all three later clear challenge scenes.'),
    'embedding-v1': ('Pretrained visual features', 'Clearance experiment', 'rejected', 'Missed three thin bars in development simulation.'),
    'clearance-guard-v1': ('Local image-change guard', 'Clearance experiment', 'rejected', 'Warned on almost every later clear scene.'),
    'garage-composite-v3': ('Original hatch-focused model', 'Previous pipeline', 'failed', 'Failed the recorded bicycle and simulated-obstacle audit.'),
    'garage-spatial-v5': ('Spatial model · earlier wrapper', 'Previous pipeline', 'superseded', 'Clearance weights retained; the newer wrapper skips work for closed doors.'),
    'door-position-only-v4': ('Door-position-only fallback', 'Previous pipeline', 'superseded', 'Clearance was withheld after the original failed audit.'),
    'spatial-v1': ('Spatial learning · first experiment', 'Clearance experiment', 'superseded', 'Initial generator placement was corrected in spatial-v2.'),
}
PRIMARY = ('binary-evaluation.json', 'refit-all-model.json', 'active.json', 'door-model.json',
           'clear-scene-model.json', 'model.json', 'head.json', 'zero-shot-model.json', 'guard.json')
ARRAY_KEYS = {'weights', 'bias', 'mean', 'scale', 'references', 'reference_labels', 'support_vectors',
              'support_vectors_normalized', 'trees', 'dual_coef', 'reference_features', 'reference_rgb_base64'}


def _read(path):
    try:
        if path.stat().st_size > 24*1024*1024:
            return {}
        value = json.loads(path.read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _small(value, depth=0):
    if depth > 7: return '[nested details omitted]'
    if isinstance(value, dict):
        return {str(k): _small(v, depth+1) for k,v in value.items() if k not in ARRAY_KEYS and k not in ('predictions', 'results','onnx_base64')}
    if isinstance(value, list):
        return [_small(v, depth+1) for v in value[:60]] + ([f'{len(value)-60} more entries'] if len(value)>60 else [])
    if isinstance(value, float) and not math.isfinite(value): return None
    if value is None or isinstance(value, (str, int, float, bool)): return value
    return str(value)


def _hash(path):
    try:
        stat = path.stat(); key = (str(path), stat.st_size, stat.st_mtime_ns)
        if key not in _HASHES:
            if len(_HASHES) > 3000: _HASHES.clear()
            _HASHES[key] = hashlib.sha256(path.read_bytes()).hexdigest()
        return _HASHES[key]
    except OSError: return None


def _safe_image(root, path):
    try:
        path = Path(path).resolve()
        allowed = [root/'data/recordings', root/'data/audit', root/'review/reported-failure']
        canonical = root/'data/desktop-review/images'
        if path.parent == canonical.resolve() and re.fullmatch(r'[a-f0-9]{64}',path.stem):
            allowed.append(canonical)
        if path.suffix.lower() not in ('.jpg', '.jpeg', '.png') or not path.is_file(): return None
        if not any(path.is_relative_to(parent.resolve()) for parent in allowed): return None
        return path
    except (OSError, ValueError): return None


def _verified_deployment(record):
    return record.get('all_checks_passed') is True or record.get('operational_trial_verified') is True


def _deployment(root):
    record = _read(root/'data/models/deployment.json')
    if _verified_deployment(record) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}',str(record.get('model_folder',''))):
        return record
    previous = _read(root/'review/obstacle-audit/door-first-live-install-report.json')
    return {'model_folder':'door-first-v6','component_folders':['door-state-v2','spatial-v2'],
            'checked_at':previous.get('checked_at'),'all_checks_passed':previous.get('all_checks_passed')}


def _lookups(root):
    names, ids = {}, {}
    for batch in sorted((root/'data/recordings').glob('*')):
        if batch.is_dir():
            for p in (batch/'images').glob('*.jpg'): names[p.name] = p
    gold = _read(root/'data/audit/manual-labels.json')
    for row in gold.get('items', []):
        if row.get('path'): ids[row['id']] = Path(row['path'])
    for bank in ('development', 'heldout'):
        file = root/'data/audit/frozen-cases-v1'/bank/'manifest.json'
        for row in _read(file).get('cases', []):
            if row.get('image'): ids[row['case_id']] = file.parent/row['image']
    return names, ids


def _metrics(counts):
    if not isinstance(counts, dict): return []
    output = []
    for key,label,denom in [('false_clear','Obstacles falsely clear','blocked_count'),
                             ('clear_accepted','Clear scenes accepted','clear_count'),
                             ('blocked_warned','Obstacles warned','blocked_count'),
                             ('false_warning','Clear-scene warnings','clear_count'),
                             ('clear_false_warning','Clear-scene warnings','clear_count'),
                             ('blocked_false_closed_silent','Blocked scenes mistaken for closed','blocked_count'),
                             ('false_warning_or_unconfirmed_clear','Clear scenes rejected / uncertain','clear_count'),
                             ('blocked_unknown','Blocked scenes uncertain','blocked_count'),
                             ('clear_unknown','Clear scenes uncertain','clear_count')]:
        if key in counts and not isinstance(counts[key], dict):
            output.append({'label':label,'value':f"{counts[key]} / {counts[denom]}" if denom in counts else str(counts[key]),'description':''})
    for key,label in [('blocked_false_clear','Obstacles falsely clear'), ('clear_false_alert','Clear-scene warnings'),
                      ('blocked_warned','Obstacles warned'), ('blocked_silent_unknown','Blocked scenes uncertain')]:
        value = counts.get(key)
        if isinstance(value, dict) and 'count' in value:
            output.append({'label':label,'value':f"{value['count']} / {value.get('denominator', '—')}",'description':''})
    if counts.get('closed_count',0)>0 and 'closed_correct' in counts:
        output.append({'label':'Closed scenes recognized','value':f"{counts['closed_correct']} / {counts['closed_count']}",'description':''})
    confusion=counts.get('confusion')
    if isinstance(confusion,dict) and 'count' in counts:
        unconfirmed=sum(row.get('unknown',0) if isinstance(row,dict) else
                        row if type(row) is int and str(key).rsplit(' -> ',1)[-1]=='unknown' else 0
                        for key,row in confusion.items())
        output.append({'label':'Unknown results','value':f"{unconfirmed} / {counts['count']}",'description':'Includes intentionally rejected unreadable or transitional views.'})
    for key,label,denom in [('static_false_warnings','Clear-sequence false warnings','static_frames'),
                            ('stable_clear_after_warmup','Clear frames after confirmation','after_warmup_frames'),
                            ('state_changes_after_warmup','State changes after confirmation',None),
                            ('closing_clear_permissions','Closing frames wrongly clear','closing_frames')]:
        if key in counts:
            value=f"{counts[key]} / {counts[denom]}" if denom else str(counts[key])
            output.append({'label':label,'value':value,'description':''})
    return output


def _detail(root, model_id, *, summary_only=False):
    folder = root/'data/models'/model_id
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}', model_id) or not folder.is_dir(): return None
    if not folder.resolve().is_relative_to((root/'data/models').resolve()): return None
    primary = next((folder/name for name in PRIMARY if (folder/name).is_file()), None)
    artifact = _read(primary) if primary else {}
    report_path = next((folder/name for name in ('training-report.json', 'report.json') if (folder/name).is_file()), None)
    report = (_read(report_path) if report_path and
              (not summary_only or not artifact.get('model_id') or not artifact.get('trained_at')) else {})
    title, role, status, summary = TITLES.get(model_id, (model_id.replace('-', ' ').title(), 'Training run', 'archived', 'Local training artifact.'))
    runtime_id = artifact.get('model_id', report.get('model_id', model_id))
    deployment = _deployment(root)
    if _verified_deployment(deployment):
        if model_id == deployment.get('model_folder'):
            status = 'selected'
            if deployment.get('operational_trial_verified') is True:
                role = 'Active advisory trial'
                summary += ' Active by manual request. The obstacle accuracy audit failed.'
                runtime_id = deployment.get('model_id', runtime_id)
        elif model_id in deployment.get('component_folders',[]):
            status = 'selected_component'
        elif model_id == deployment.get('previous_model_folder') or model_id in deployment.get('previous_component_folders',[]):
            status = 'superseded'
        elif status in ('selected','selected_component'):
            status = 'superseded'
            summary = summary.replace('Selected','Previous')
    detail = {'id':model_id,'title':title,'role':role,'status':status,'summary':summary,
              'model_id':runtime_id,
              'trained_at':artifact.get('trained_at',report.get('trained_at'))}
    if summary_only:
        return detail, {}
    training = report.get('training') or artifact.get('training') or report.get('metadata', {}).get('training') or report.get('summary', {})
    detail.update(training=_small(training),parameters=[],evaluations=[],limitations=[],artifacts=[])
    for key,label in [('feature_schema','Features'),('kind','Estimator'),('thresholds','Thresholds'),('gamma','Kernel gamma'),
                      ('normalization','Normalization'),('input','Input'),('pipeline','Pipeline')]:
        value = artifact.get(key, report.get(key))
        if value is not None: detail['parameters'].append({'label':label,'value':_small(value)})
    if isinstance(artifact.get('trees'), list): detail['parameters'].append({'label':'Trees','value':len(artifact['trees'])})
    detail['components'] = [{ 'name':name.replace('_',' ').title(), 'model_id':artifact[name].get('model_id'),
        'features':artifact[name].get('feature_schema'), 'thresholds':artifact[name].get('thresholds')}
        for name in ('door_model','clearance_model') if isinstance(artifact.get(name),dict)]
    detail['limitations'] = list(dict.fromkeys(str(x) for x in (
        list(training.get('warnings', [])) + list(training.get('limitations', [])) + list(report.get('limitations', []))
        + [report[k] for k in ('warning','evaluation_note','evaluation_limitation','development90_note') if isinstance(report.get(k),str)]
    ))) if isinstance(training,dict) else []
    detail['limitations'].append('Recorded replay may overlap fitting data; synthetic results are not physical door-clearance validation.')
    names, ids = _lookups(root)
    image_paths = {}

    def add(name, rows=None, counts=None, kind='development', scope='', source=None, extra_metrics=None):
        rows = rows or []
        eid = str(len(detail['evaluations'])+1)+'-'+re.sub(r'[^a-z0-9]+','-',name.lower()).strip('-')[:70]
        entry = {'id':eid,'name':name,'kind':kind,'scope':scope or 'Development evidence; do not treat correlated frames as independent trials.',
                 'metrics':_metrics(counts or {}),'cases':[]}
        if extra_metrics: entry['metrics'].extend(extra_metrics)
        image_paths[eid] = []
        for index,row in enumerate(rows[:MAX_CASES]):
            decision = row.get('decision', {})
            case_id = str(row.get('case_id',row.get('id',row.get('filename',index+1))))
            path = row.get('path') or row.get('gold',{}).get('path')
            if not path and row.get('image') and source: path = source.parent/row['image']
            if not path: path = names.get(row.get('filename')) or ids.get(case_id.removeprefix('manual_'))
            path = _safe_image(root, path) if path else None
            expected = row.get('expected',row.get('label',row.get('gold',{}).get('expected_state')))
            actual = decision.get('state',row.get('state'))
            expected_simple = {'open_clear':'clear','open_blocked':'blocked'}.get(expected,expected)
            actual_simple = {'open_clear':'clear','open_blocked':'blocked','anomaly':'not_clear'}.get(actual,actual)
            outcome = row.get('result_kind') or row.get('error')
            if not outcome:
                if expected_simple == 'blocked' and actual_simple == 'clear': outcome = 'FALSE_CLEAR'
                elif expected_simple == 'clear' and actual_simple in ('blocked','not_clear'): outcome = 'clear_rejected'
                elif actual_simple in ('unknown','unconfirmed'): outcome = 'unconfirmed'
                elif expected_simple is None: outcome = 'not_exact_label_scored'
                elif expected_simple == actual_simple or (expected_simple == 'blocked' and actual_simple == 'not_clear'): outcome = 'matched_expected'
                else: outcome = 'different_outcome'
            image_paths[eid].append(path)
            image_sha256 = _hash(path) if path else None
            indexed_copy = root/'data/desktop-review/images'/f'{image_sha256}.jpg'
            entry['cases'].append({'case_id':case_id,'filename':path.name if path else row.get('filename',''),
                'expected':expected,'actual':actual,'result':outcome,
                'event_id':row.get('event_id',row.get('event',row.get('gold',{}).get('event_id',''))),
                'source_kind':'synthetic' if row.get('synthetic') or (path and path.is_relative_to(root/'data/audit')) else 'recorded',
                'image_url':f'/api/models/{model_id}/cases/{eid}/{index}/image' if path else None,
                'image_sha256':image_sha256,
                'image_id':image_sha256 if image_sha256 and indexed_copy.is_file() else None})
        detail['evaluations'].append(entry)

    if model_id in ('door-first-v6','garage-spatial-v5','garage-composite-v3','door-position-only-v4'):
        directory = {'door-first-v6':'door-first-v6','garage-spatial-v5':'spatial-v5-frozen',
                     'garage-composite-v3':'baseline-v3-frozen','door-position-only-v4':'withholding-v4'}[model_id]
        base = root/'data/audit'/directory
        audit = _read(base/'audit.json'); manual = _read(base/'manual-audit.json')
        if manual:
            add('Recorded replay — reused data', manual.get('results'), manual.get('summary',{}).get('strict'),
                'in_sample','Includes fitting/development images; uncertain labels are separate.',base/'manual-audit.json')
        if audit:
            add('Synthetic development scenarios', audit.get('results'),kind='regression',source=base/'audit.json',
                extra_metrics=[{'label':k.replace('_',' ').title(),'value':v,'description':'Previously inspected development cases.'} for k,v in audit.get('summary',{}).items()])
        held = _read(base/'heldout-audit.json')
        if held:
            add('100-obstacle bank — historical regression',held.get('results'),held.get('summary'),'regression',
                'Originally frozen before v5 evaluation; now consumed regression data, not a fresh test.',base/'heldout-audit.json')
        livefile = root/'review/obstacle-audit'/('door-first-pi-policy-report.json' if model_id=='door-first-v6' else 'pi-spatial-policy-report.json')
        live = _read(livefile)
        if live:
            add('Pi replay and timing',live.get('results'),kind='benchmark',source=livefile,
                extra_metrics=[{'label':'Decisions matching desktop','value':f"{live.get('desktop_policy_matches','—')} / {live.get('count','—')}",'description':'Replay on the actual Pi.'},
                               {'label':'Latency (ms)','value':live.get('latency_ms',{}),'description':'Measured inference time.'}])
    if isinstance(report.get('evaluations'),dict):
        for name, node in report['evaluations'].items():
            if isinstance(node,dict): add(name.replace('_',' ').title(),node.get('predictions'),node.get('metrics',node),
                node.get('kind') or ('in_sample' if name.startswith('fit') or 'in_sample' in name else 'development'),
                scope=node.get('scope',''),source=report_path)
    if isinstance(report.get('evaluation'),dict):
        for name,node in report['evaluation'].items():
            if isinstance(node,dict): add(name.title()+' event split',node.get('predictions'),node.get('metrics'),
                'in_sample' if name=='train' else 'validation' if name=='validation' else 'development',source=report_path)
    if isinstance(report.get('refit_all'),dict):
        for name,node in report['refit_all'].items():
            if isinstance(node,dict) and 'predictions' in node: add('Final refit · '+name.replace('_',' '),node['predictions'],node.get('metrics'),
                'in_sample' if name=='in_sample' else 'development',source=report_path)
    if isinstance(report.get('development90_open_only'),dict):
        node=report['development90_open_only']; add('Development scenarios after freezing',node.get('predictions'),node.get('metrics'),source=report_path)
    if isinstance(report.get('results'),dict):
        for name,rows in report['results'].items():
            if isinstance(rows,list): add(name.replace('_',' ').title(),rows,source=report_path,
                extra_metrics=[{'label':'Outcome counts','value':report.get('summary',{}).get(name,{}),'description':'Raw model outcomes; inspect clear-scene acceptance as well as obstacle rejection.'}])
    if isinstance(report.get('validation'),list):
        add('Door-position validation',report['validation'],kind='validation',source=report_path,
            extra_metrics=[{'label':'Outcome counts','value':dict(Counter(str(r.get('expected'))+' → '+str(r.get('state')) for r in report['validation'])),'description':'Temporal validation shares recorded scene context.'}])
    if report.get('real_summary'):
        add('Reference-guard development',report.get('real'),source=report_path,
            extra_metrics=[{'label':'Recorded outcomes','value':report['real_summary'],'description':'Low clear-scene acceptance caused rejection.'}])
    deployment = report.get('deployment',{})
    pi_replay = deployment.get('pi_replay',{})
    if deployment.get('all_checks_passed') is True and pi_replay:
        add('Verified Pi replay and timing',kind='benchmark',
            scope='Actual Pi runtime replay of reused training/development images; not new-event validation.',
            extra_metrics=[
                {'label':'Decisions matching desktop','value':f"{pi_replay.get('desktop_policy_matches','—')} / {pi_replay.get('count','—')}",'description':''},
                {'label':'Maximum score difference','value':pi_replay.get('maximum_score_difference'),'description':'Same model and SHA-verified JPEGs.'},
                {'label':'Median inference by state (ms)','value':{k:round(v,1) for k,v in pi_replay.get('median_ms_by_expected_state',{}).items()},'description':''},
                {'label':'Live preservation checks','value':deployment.get('live_checks',{}),'description':'Settings, saved images, camera and service verified after model replacement.'}])
    for file in sorted(folder.glob('*')):
        if file.is_file() and file.suffix in ('.json','.txt','.onnx') and file.stat().st_size<=24*1024*1024:
            detail['artifacts'].append({'name':file.name,'path_relative':str(file.relative_to(root)).replace('\\','/'),
                                        'bytes':file.stat().st_size,'sha256':_hash(file)})
    return detail, image_paths


def _get(root, model_id):
    root=Path(root).resolve()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}', str(model_id)): return None
    folder=root/'data/models'/model_id
    if not folder.is_dir() or not folder.resolve().is_relative_to((root/'data/models').resolve()): return None
    related=list(folder.glob('*.json'))+list((root/'data/audit'/model_id).glob('*.json'))
    related += list((root/'review/obstacle-audit').glob('*report.json'))
    related += [root/'data/models/deployment.json']
    signature=tuple((str(p),p.stat().st_size,p.stat().st_mtime_ns) for p in sorted(related) if p.is_file())
    key=(str(root),model_id)
    with _LOCK:
        if key not in _CACHE or _CACHE[key][0]!=signature: _CACHE[key]=(signature,_detail(root,model_id))
        return _CACHE[key][1]


def get_model(project_root, model_id):
    item=_get(project_root,model_id)
    return json.loads(json.dumps(item[0],allow_nan=False)) if item else None


def list_models(project_root):
    root=Path(project_root).resolve(); items=[]
    for folder in sorted((root/'data/models').glob('*')):
        if folder.is_dir():
            if (folder/'feature-cache-report.json').is_file() and not any((folder/name).is_file() for name in PRIMARY):
                continue
            summary=_detail(root,folder.name,summary_only=True)
            detail=summary[0] if summary else None
            if detail: items.append({k:detail[k] for k in ('id','title','role','status','summary','model_id','trained_at')})
    priority={'selected':0,'selected_component':1,'rejected':4,'failed':5}
    items.sort(key=lambda r:(priority.get(r['status'],2 if r['role']=='Experiment ledger' else 3),r['title']))
    live=_deployment(root)
    return {'items':items,'active_model_id':live.get('model_folder') if _verified_deployment(live) else None,
            'last_verified_at':live.get('checked_at'),'note':'Local reports. Selected status means last verified deployment, not a live Pi connection.'}


def get_case_image(project_root, model_id, evaluation_id, index):
    if type(index) is not int or not 0<=index<MAX_CASES: return None
    item=_get(project_root,model_id)
    if not item: return None
    paths=item[1].get(evaluation_id,[])
    if index>=len(paths): return None
    path=paths[index]
    return _safe_image(Path(project_root).resolve(),path) if path else None
