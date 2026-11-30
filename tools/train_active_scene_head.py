"""Warm-start the installed joint-scene classifier without changing its encoder or guards."""

import argparse
import base64
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
import math
from pathlib import Path
import sys
import threading
from time import perf_counter

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper, shape_inference
from onnx.utils import Extractor
import onnxruntime as ort
from PIL import Image, __version__ as pillow_version
import torch
from torch.nn import functional as F

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "capture_service")]
from joint_scene import (
    CLASSES, MEAN, STD, ROIS, SIZE, JointSceneClassifier, frame_reason,
    letterboxed_regions, scene_probabilities,
)
from tools.train_scene_obstacle_veto import DIMENSIONS, FEATURES

WEIGHT = "model.head.1.weight"
BIAS = "model.head.1.bias"
HEAD_OUTPUT = "/head/head.1/Gemm_output_0"
GUARDED = ("logits", "baseline_logits")
PROFILES = (
    (.78, 1.10, .16, (1.,1.,1.)),
    (1.22, .91, -.16, (1.,1.,1.)),
    (.96, 1., .34, (1.08, .94, .82)),
    (.92, 1.04, -.31, (.95, 1., 1.09)),
)
SEED = 20261129
RECIPES = {
    "anchored": {"epochs":360, "lr":.0007, "anchor":.025, "lights":"mean", "case_weight":1., "margin":.08},
    "relaxed": {"epochs":480, "lr":.0018, "anchor":.004, "lights":"mean", "case_weight":1., "margin":.06},
    "hard-light": {"epochs":480, "lr":.0011, "anchor":.010, "lights":"worst", "case_weight":1., "margin":.09},
    "new-obstacle": {"epochs":520, "lr":.0012, "anchor":.012, "lights":"mean", "case_weight":3., "margin":.12},
    "clearance-only": {"epochs":600, "lr":.0010, "anchor":.017, "lights":"mean", "case_weight":2., "margin":.10},
    "long": {"epochs":640, "lr":.0010, "anchor":.002, "lights":"mixed", "case_weight":1.6, "margin":.02},
}


def digest(raw):
    return sha256(raw).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def write(path, value):
    with path.open("x", encoding="utf-8") as output:
        json.dump(value, output, indent=2, allow_nan=False)


def reference(bundle_path):
    bundle = read(bundle_path)
    raw = base64.b64decode(bundle["onnx_base64"], validate=True)
    if digest(raw) != bundle["onnx_sha256"]:
        raise ValueError("The reference does not match its checksum.")
    graph = onnx.load_from_string(raw)
    head, = (n for n in graph.graph.node if list(n.output) == [HEAD_OUTPUT])
    if head.op_type != "Gemm" or list(head.input) != [FEATURES,WEIGHT,BIAS]:
        raise ValueError("The graph does not contain the expected active affine head.")
    values = {i.name:numpy_helper.to_array(i).copy() for i in graph.graph.initializer if i.name in (WEIGHT,BIAS)}
    if values[WEIGHT].shape != (len(CLASSES),DIMENSIONS) or values[BIAS].shape != (len(CLASSES),):
        raise ValueError("Unexpected active parameter shapes.")
    if tuple(x.name for x in graph.graph.output) != GUARDED:
        raise ValueError("Expected both installed guard outputs.")
    return bundle, graph, values[WEIGHT], values[BIAS]


def frozen_rows(path):
    rows = read(path)["rows"]
    groups, sources = {}, {}
    for row in rows:
        key, split = row["sha256"],row["split"]
        if key in sources:
            raise ValueError("Duplicate canonical source.")
        if split not in ("fit","calibration","test","morning","challenge","quality"):
            raise ValueError("Unexpected partition name.")
        sources[key] = split
        if split in ("fit","calibration","test","morning") and groups.setdefault(row["event"],split) != split:
            raise ValueError("One real capture event crosses partitions.")
    for row in rows:
        if row.get("source_sha256") and sources.get(row["source_sha256"]) != "morning":
            raise ValueError("A paired challenge source is visible to fitting.")
    return rows


def session(graph, threads=2):
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning","0")
    return ort.InferenceSession(graph.SerializeToString(), options, providers=["CPUExecutionProvider"])


def split_graph(graph):
    declared = {v.name for v in graph.graph.value_info}
    if FEATURES not in declared:
        graph.graph.value_info.append(helper.make_tensor_value_info(FEATURES, TensorProto.FLOAT, [1,DIMENSIONS]))
    return Extractor(shape_inference.infer_shapes(graph))


def source_tensor(image):
    pixels = letterboxed_regions(image, ROIS, SIZE).astype(np.float32) / 255
    return np.ascontiguousarray(((pixels - MEAN) / STD).transpose(0,3,1,2))


def fitting_variations(image):
    yield image
    rgb = np.asarray(image,dtype=np.float32) / 255
    ramp = np.linspace(-1,1,image.width,dtype=np.float32)[None,:,None]
    for gain,gamma,direction,tint in PROFILES:
        altered = gain * rgb**gamma * (1 + direction*ramp) * np.asarray(tint,dtype=np.float32)
        yield Image.fromarray(np.uint8(np.clip(altered * 255,0,255)))


def prepare_features(manifest, bundle_path, output, workers):
    if pillow_version != "10.2.0":
        raise RuntimeError("Use the Pi-matched Pillow profile.")
    rows = frozen_rows(manifest)
    bundle, graph, weights, bias = reference(bundle_path)
    encoder = split_graph(graph).extract_model(["images"],[FEATURES])
    local = threading.local()
    output.mkdir(parents=True,exist_ok=False)

    def embed(row):
        raw = Path(row["path"]).read_bytes()
        if digest(raw) != row["sha256"]:
            raise ValueError("Frozen original checksum mismatch.")
        with Image.open(BytesIO(raw)) as source:
            reason = frame_reason(source)
            image = source.convert("RGB") if reason == "readable" else None
        if image is None:
            return reason, None
        if not hasattr(local,"encoder"):
            local.encoder = session(encoder,2)
        views = fitting_variations(image) if row["split"] == "fit" else (image,)
        features = [local.encoder.run([FEATURES],{"images":source_tensor(view)})[0][0] for view in views]
        return reason,np.stack(features)

    fitting, originals, identities = [], [], []
    counts = Counter()
    started = perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for index,(row,result) in enumerate(zip(rows,pool.map(embed,rows),strict=True),1):
            reason, vector = result
            counts[row["split"],reason] += 1
            record = {"sha256":row["sha256"],"reason":reason,"original_index":None,"fit_index":None}
            if vector is not None:
                record["original_index"] = len(originals)
                originals.append(vector[0])
                if row["split"] == "fit":
                    record["fit_index"] = len(fitting)
                    fitting.append(vector)
            identities.append(record)
            if index % 200 == 0:
                print("Extracted",index,"/",len(rows),"originals in",round(perf_counter()-started,1),"seconds.",flush=True)
    np.savez(output / "features.npz", fitting=np.stack(fitting), originals=np.stack(originals),
             weights=weights,bias=bias)
    write(output / "features.json",{"manifest_sha256":digest(manifest.read_bytes()),
             "graph_sha256":bundle["onnx_sha256"],"cache_sha256":digest((output / "features.npz").read_bytes()),
             "sources":identities,"counts":{"/".join(k):v for k,v in counts.items()},
             "lighting_profiles":PROFILES,"workers":workers,"elapsed_seconds":perf_counter()-started})
    print("Feature extraction completed.",{"/".join(k):v for k,v in counts.items()},flush=True)


def weighted_examples(rows):
    group_size = Counter((r["expected"],r["event"]) for r in rows)
    event_count = Counter(label for label,_ in group_size)
    raw = [1 / (event_count[r["expected"]] * group_size[r["expected"],r["event"]]) for r in rows]
    values = torch.tensor(raw, device="cuda")
    return values / values.sum()


def read_cache(manifest, bundle, folder):
    receipt = read(folder / "features.json")
    cache = folder / "features.npz"
    if (receipt["manifest_sha256"] != digest(manifest.read_bytes())
            or receipt["graph_sha256"] != bundle["onnx_sha256"]
            or receipt["cache_sha256"] != digest(cache.read_bytes())):
        raise ValueError("The frozen feature cache does not match this run.")
    return np.load(cache), {r["sha256"]:r for r in receipt["sources"]}


def loss_parts(logits, expected, gates):
    log_p = logits.log_softmax(-1)
    ce = -log_p.gather(-1,expected[:,None,None].expand(*logits.shape[:-1],1)).squeeze(-1)
    closed, clear, blocked = logits.unbind(-1)
    odds_clear = clear - torch.logaddexp(closed,blocked)
    odds_open = torch.logaddexp(clear,blocked) - closed
    threshold_clear = math.log(gates["clear"] / (1 - gates["clear"]))
    threshold_open = math.log(gates["open"] / (1 - gates["open"]))
    threshold_closed = math.log(gates["closed"] / (1 - gates["closed"]))
    penalty = torch.where(
        expected[:,None] == 1, F.softplus(threshold_clear + .3 - odds_clear),
        torch.where(expected[:,None] == 0, F.softplus(threshold_closed + odds_open),
                    F.softplus(threshold_open - odds_open) +
                    F.softplus(odds_clear - threshold_clear + 1.)),
    )
    return ce, penalty


def fit_one(manifest, bundle_path, cache_folder, name, output):
    if not torch.cuda.is_available():
        raise RuntimeError("This run requires CUDA.")
    bundle, _, installed_w, installed_b = reference(bundle_path)
    recipe = RECIPES[name]
    torch.manual_seed(SEED)
    rows = frozen_rows(manifest)
    sources_doc = read(manifest)
    cache, identities = read_cache(manifest,bundle,cache_folder)
    if not np.array_equal(cache["weights"],installed_w) or not np.array_equal(cache["bias"],installed_b):
        raise ValueError("Cached start weights are not the exact deployed reference.")
    fitting = [r for r in rows if identities[r["sha256"]]["fit_index"] is not None]
    calibration = [r for r in rows if r["split"]=="calibration" and identities[r["sha256"]]["original_index"] is not None]
    expected = torch.tensor([CLASSES.index(r["expected"]) for r in fitting],device="cuda")
    expected_val = torch.tensor([CLASSES.index(r["expected"]) for r in calibration],device="cuda")
    fit_weights = weighted_examples(fitting)
    recent_blocked = torch.tensor([r["event"]==sources_doc["incident_event"] and r["expected"]=="open_blocked"
                                   for r in fitting],device="cuda")
    fit_weights[recent_blocked] *= recipe["case_weight"]
    fit_weights /= fit_weights.sum()
    val_weights = weighted_examples(calibration)
    x = torch.from_numpy(cache["fitting"]).cuda()
    val_ids = [identities[r["sha256"]]["original_index"] for r in calibration]
    xv = torch.from_numpy(cache["originals"][val_ids]).cuda()
    center = x[:,0].mean(0)
    scale = x[:,0].std(0).clamp_min(.025)
    base_w = torch.from_numpy(installed_w).cuda()
    base_b = torch.from_numpy(installed_b).cuda()
    with torch.no_grad():
        base_fit = F.linear(x,base_w,base_b)
        base_val = F.linear(xv,base_w,base_b)
        zx,zv = (x-center)/scale, (xv-center)/scale
    del x,xv
    channels = 1 if name == "clearance-only" else len(CLASSES)
    delta_w = torch.nn.Parameter(torch.zeros((channels,DIMENSIONS),device="cuda"))
    delta_b = torch.nn.Parameter(torch.zeros(channels,device="cuda"))
    optimizer = torch.optim.AdamW((delta_w,delta_b),lr=recipe["lr"],weight_decay=.012)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer,recipe["epochs"],eta_min=recipe["lr"] / 18)
    direction = torch.tensor([[0.],[1.],[-1.]],device="cuda")
    history, best = [], {}
    output.mkdir(parents=True,exist_ok=False)

    def deployed_parameters():
        weights = delta_w / scale
        bias = delta_b - weights @ center
        return ((base_w + (direction @ weights if channels == 1 else weights)).detach().cpu().numpy(),
                (base_b + (direction @ bias if channels == 1 else bias)).detach().cpu().numpy())

    started = perf_counter()
    for epoch in range(recipe["epochs"]+1):
        if epoch:
            shifted = F.linear(zx,delta_w,delta_b)
            if channels == 1:
                shifted = shifted * direction.T
            ce, margin = loss_parts(base_fit+shifted,expected,bundle["thresholds"])
            by_view = ce + recipe["margin"]*margin
            event_loss = (by_view.mean(-1) if recipe["lights"]=="mean" else
                          .5 * (by_view[:,0] + by_view[:,1:].max(-1).values)
                          if recipe["lights"]=="worst" else
                          .6 * by_view[:,0] + .4 * by_view[:,1:].mean(-1))
            anchored = (shifted.square().mean(dim=(-2,-1))*fit_weights).sum()
            loss = (event_loss * fit_weights).sum() + recipe["anchor"]*anchored
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_((delta_w,delta_b),5.)
            optimizer.step()
            schedule.step()
        with torch.no_grad():
            delta_val = F.linear(zv,delta_w,delta_b)
            delta_fit = F.linear(zx[:,0],delta_w,delta_b)
            if channels == 1:
                delta_val,delta_fit = delta_val*direction.T,delta_fit*direction.T
            val_logits = base_val + delta_val
            ce, margin = loss_parts(val_logits[:,None,:],expected_val,bundle["thresholds"])
            fit_logits = base_fit[:,0]+delta_fit
            fit_loss = (F.cross_entropy(fit_logits,expected,reduction="none") * fit_weights).sum()
            row = {"epoch":epoch,"validation_cross_entropy":float((ce[:,0]*val_weights).sum()),
                   "validation_decision_margin_loss":float((margin[:,0]*val_weights).sum()),
                   "fit_cross_entropy":float(fit_loss),
                   "validation_argmax_correct":int((val_logits.argmax(-1)==expected_val).sum()),
                   "fitting_recent_obstacles_correct":int((fit_logits[recent_blocked].argmax(-1)==2).sum())}
        history.append(row)
        if epoch:
            for title,value in (("loss",row["validation_cross_entropy"]),
                                ("margin",row["validation_cross_entropy"]+.22*row["validation_decision_margin_loss"])):
                if title not in best or value < best[title]["criterion"]:
                    best[title] = {**row,"criterion":value,"parameters":deployed_parameters()}
        if epoch in (0,recipe["epochs"]) or epoch % 100 == 0:
            print(name,row,flush=True)
    best["last"] = {**history[-1],"parameters":deployed_parameters()}
    for title,pick in best.items():
        weights,bias = pick.pop("parameters")
        file = output / (title+".npz")
        np.savez(file,weights=weights,bias=bias)
        pick["sha256"] = digest(file.read_bytes())
    write(output / "fit.json",{"recipe":recipe,"candidates":best,"history":history,
            "elapsed_seconds":perf_counter()-started,"feature_cache_sha256":digest((cache_folder / "features.json").read_bytes()),
            "readable_fit":len(fitting),"readable_calibration":len(calibration),"device":torch.cuda.get_device_name()})


def updated_graph(graph, weights, bias):
    graph = onnx.load_from_string(graph.SerializeToString())
    replacements = {WEIGHT:weights,BIAS:bias}
    for initializer in graph.graph.initializer:
        name = initializer.name
        if name in replacements:
            initializer.CopyFrom(numpy_helper.from_array(np.asarray(replacements[name],dtype=np.float32),name))
    onnx.checker.check_model(graph)
    return graph


def guarded_state(bundle, base, amended):
    closed, clear, blocked = scene_probabilities(base)
    gates = bundle["thresholds"]
    changed = False
    if closed >= gates["closed"]:
        state = "closed"
    elif 1 - closed < gates["open"]:
        state = "unknown"
    elif clear >= gates["clear"]:
        state = "open_clear"
    else:
        state = "open_blocked"
        new_closed,new_clear,new_blocked = scene_probabilities(amended)
        old_odds = math.log(max(clear,1e-300))-math.log(max(blocked,1e-300))
        new_odds = math.log(max(new_clear,1e-300))-math.log(max(new_blocked,1e-300))
        if (new_closed < gates["closed"] and 1-new_closed >= gates["open"] and new_clear >= gates["clear"]
                and new_odds-old_odds >= bundle["clearance_minimum_log_odds_shift"]):
            closed,clear,blocked = new_closed,new_clear,new_blocked
            state,changed = "open_clear",True
    return state,(float(closed),float(clear),float(blocked)),changed


def replay_rows(bundle, head, rows, identities, original_features):
    scores = {}
    for row in rows:
        key = row["sha256"]
        a = identities[key]
        if a["original_index"] is not None:
            feature = original_features[a["original_index"]:a["original_index"]+1]
            amended,base = head.run(list(GUARDED),{FEATURES:feature})
            state,probabilities,changed = guarded_state(bundle,base,amended)
        elif a["reason"] == "low_contrast":
            state,probabilities,changed = "closed",(1.,0.,0.),False
        else:
            state,probabilities,changed = "unknown",(1/3,)*3,False
        scores[key] = {"state":state,"probabilities":probabilities,"guarded_clear":changed}
    return scores


def summary(rows, scores, baseline=None):
    counts = Counter((r["expected"],r["event"]) for r in rows if r["expected"] in CLASSES)
    per_class = Counter(label for label,_ in counts)
    balanced = 0.
    correct, clears, obstacles, score_count = 0,0,0,0
    danger, new_danger, new_warnings = [],[],[]
    confusion = Counter()
    for row in rows:
        expected,key = row["expected"],row["sha256"]
        if expected not in CLASSES:
            continue
        found = scores[key]
        state, p = found["state"],found["probabilities"]
        correct += state == expected
        score_count += 1
        clears += expected == "open_clear" and state == "open_clear"
        obstacles += expected == "open_blocked" and state == "open_blocked"
        confusion[expected,state] += 1
        balanced -= math.log(max(p[CLASSES.index(expected)],1e-15)) / (
            len(per_class)*per_class[expected]*counts[expected,row["event"]])
        if expected=="open_blocked" and state in ("open_clear","closed"):
            danger.append(key)
            if baseline is not None and baseline[key]["state"]=="open_blocked":
                new_danger.append(key)
        if (expected=="open_clear" and state!="open_clear" and baseline is not None
                and baseline[key]["state"]=="open_clear"):
            new_warnings.append(key)
    return {"photos":score_count,"correct":correct,"correct_clear":clears,"obstacle_warnings":obstacles,
            "balanced_cross_entropy":balanced,"obstacle_misses":danger,"new_obstacle_misses":new_danger,
            "lost_clear_decisions":new_warnings,"confusion":{"/".join(k):v for k,v in confusion.items()}}


def verify_replay(bundle, graph, rows, scores):
    full_bundle = {**bundle,"onnx_base64":base64.b64encode(graph.SerializeToString()).decode("ascii"),
                   "onnx_sha256":digest(graph.SerializeToString())}
    model = JointSceneClassifier.from_dict(full_bundle)
    for row in rows:
        result = model.predict(Path(row["path"]).read_bytes(),rotation_degrees=90)
        found = scores[row["sha256"]]
        if found["state"] != result["state"]:
            raise ValueError("Cached head replay diverged from the full runtime.")
        if result["probabilities"]:
            np.testing.assert_allclose(found["probabilities"],
                [result["probabilities"][name] for name in CLASSES],rtol=2e-5,atol=3e-6)


def audit(manifest, bundle_path, cache_folder, sweep, output):
    bundle,graph,_,_ = reference(bundle_path)
    data = read(manifest)
    rows = frozen_rows(manifest)
    cache,identities = read_cache(manifest,bundle,cache_folder)
    original_features = cache["originals"]
    cal = [r for r in rows if r["split"]=="calibration"]
    groups = {name:[r for r in rows if r["split"]==name] for name in ("test","morning","challenge","quality")}
    groups["incident_fitting_replay"] = [r for r in rows if r["event"]==data["incident_event"]]
    locked_fits = [r for r in sorted(sweep.iterdir()) if (r/"fit.json").is_file()]
    if set(r.name for r in locked_fits) != set(RECIPES):
        raise ValueError("Wait for all planned fits before auditing.")
    output.mkdir(parents=True,exist_ok=False)
    baseline_head = session(split_graph(graph).extract_model([FEATURES],list(GUARDED)))
    baseline_cal = replay_rows(bundle,baseline_head,cal,identities,original_features)
    selected = {}
    for item in locked_fits:
        receipt = read(item/"fit.json")
        fits = []
        for variant in ("loss","margin","last"):
            weights_file = item / (variant+".npz")
            if digest(weights_file.read_bytes()) != receipt["candidates"][variant]["sha256"]:
                raise ValueError("Saved fit checksum changed.")
            fit = np.load(weights_file)
            candidate_graph = updated_graph(graph,fit["weights"],fit["bias"])
            head = session(split_graph(candidate_graph).extract_model([FEATURES],list(GUARDED)))
            scores = replay_rows(bundle,head,cal,identities,original_features)
            metric = summary(cal,scores,baseline_cal)
            fits.append((metric["balanced_cross_entropy"],variant,metric,candidate_graph))
        _,variant,metric,candidate_graph = min(fits,key=lambda t:t[0])
        selected[item.name] = (variant,metric,candidate_graph)
    locked = {name:{"checkpoint":variant,"calibration":metric}
              for name,(variant,metric,_) in selected.items()}
    leader = min(locked,key=lambda n:locked[n]["calibration"]["balanced_cross_entropy"])
    write(output/"calibration-selection.json",{"calibration_winner":leader,"candidates":locked,
              "reference":summary(cal,baseline_cal),
              "selection":"Lowest full production-policy cross-entropy on calibration."})
    for_calibration = [*cal,*(row for items in groups.values() for row in items)]
    baseline = replay_rows(bundle,baseline_head,for_calibration,identities,original_features)
    probes = [next(r for r in cal if r["expected"]==label) for label in CLASSES]
    probes.extend(groups["incident_fitting_replay"][:3])
    probes.extend(groups["quality"])
    verify_replay(bundle,graph,probes,baseline)
    results = {"baseline":{name:summary(members,baseline) for name,members in groups.items()}}
    predictions = {"baseline":baseline}
    for name,(variant,metric,candidate_graph) in selected.items():
        head = session(split_graph(candidate_graph).extract_model([FEATURES],list(GUARDED)))
        scores = replay_rows(bundle,head,for_calibration,identities,original_features)
        verify_replay(bundle,candidate_graph,probes,scores)
        predictions[name] = scores
        results[name] = {group:summary(members,scores,baseline) for group,members in groups.items()}
        print(name,variant,"calibration",round(metric["balanced_cross_entropy"],5),
              {tag:(m["correct"],m["photos"],len(m["new_obstacle_misses"])) for tag,m in results[name].items()},flush=True)
    candidate = selected[leader][2]
    raw = candidate.SerializeToString()
    now = datetime.now(timezone.utc)
    output_bundle = {**bundle,"trained_at":now.isoformat(),
                     "model_id":f"garage-active-head-{now:%Y%m%dT%H%M%SZ}-{digest(raw)[:12]}",
                     "onnx_sha256":digest(raw),"onnx_base64":base64.b64encode(raw).decode("ascii")}
    write(output/"desktop-candidate.json",output_bundle)
    write(output/"comparison.json",{"selected":leader,"metrics":results,"model_id":output_bundle["model_id"],
              "same_input_and_guard_graph":True,"replay_parity_examples_per_model":len(probes)})
    write(output/"predictions.json",predictions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("features","fit","audit"))
    parser.add_argument("--manifest",type=Path,required=True)
    parser.add_argument("--reference",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--workers",type=int,default=4)
    parser.add_argument("--cache",type=Path)
    parser.add_argument("--recipe",choices=tuple(RECIPES))
    parser.add_argument("--sweep",type=Path)
    args = parser.parse_args()
    if args.action=="features":
        prepare_features(args.manifest,args.reference,args.output,args.workers)
    elif args.action=="fit" and args.cache and args.recipe:
        fit_one(args.manifest,args.reference,args.cache,args.recipe,args.output)
    elif args.action=="audit" and args.cache and args.sweep:
        audit(args.manifest,args.reference,args.cache,args.sweep,args.output)
    else:
        parser.error("Fitting requires --cache and --recipe. Auditing requires --cache and --sweep.")


if __name__ == "__main__":
    main()
