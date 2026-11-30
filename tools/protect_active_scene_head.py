"""Apply a refitted obstruction score as a one-way veto in the active scene graph."""

import argparse
import base64
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
import onnx
from onnx import helper, numpy_helper

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.train_active_scene_head import BIAS, FEATURES, GUARDED, HEAD_OUTPUT, WEIGHT, reference

PREFIX = "head_refit_veto_"


def protect(active, learned, obstruction_min, scope=None):
    """Keep the existing outputs unless confident learned evidence withdraws direct Clear."""
    if not .5 < obstruction_min < 1:
        raise ValueError("Expected a calibrated obstruction threshold between 0.5 and 1.")
    baseline_bundle, graph, _, _ = reference(active)
    candidate_bundle, candidate_graph, weights, bias = reference(learned)
    if any(baseline_bundle.get(k) != candidate_bundle.get(k) for k in (
            "feature_schema", "input", "classes", "thresholds", "clearance_minimum_log_odds_shift", "motion_guard")):
        raise ValueError("The candidate changed the calibration or input geometry.")
    if [n.SerializeToString() for n in graph.graph.node] != [
            n.SerializeToString() for n in candidate_graph.graph.node]:
        raise ValueError("The candidate must refit the same scene head.")
    before = {i.name:i.SerializeToString() for i in graph.graph.initializer}
    after = {i.name:i.SerializeToString() for i in candidate_graph.graph.initializer}
    if before.keys() != after.keys() or {k for k in before if before[k] != after[k]} - {WEIGHT,BIAS}:
        raise ValueError("A learned parameter outside the existing head was changed.")
    if any(name.startswith(PREFIX) for n in graph.graph.node for name in n.output):
        raise ValueError("The correction namespace is already in use.")

    def value(name, array, dtype=np.float32):
        key = PREFIX + name
        graph.graph.initializer.append(numpy_helper.from_array(np.asarray(array,dtype=dtype),key))
        return key

    def node(operation, name, inputs, *, output=None, **kwargs):
        result = output or PREFIX + name
        graph.graph.node.append(helper.make_node(operation,inputs,[result],name=result,**kwargs))
        return result

    previous = {}
    for output in GUARDED:
        previous[output] = PREFIX + "previous_" + output
        for n in graph.graph.node:
            if n.name == output:
                n.name = previous[output]
            for names in (n.input,n.output):
                for index,name in enumerate(names):
                    if name == output:
                        names[index] = previous[output]

    ref_base = previous["baseline_logits"]
    installed_nodes = tuple(graph.graph.node)
    ref_probs = node("Softmax","installed_probs",[ref_base],axis=1)
    new_logits = node("Gemm","learned_logits",[FEATURES,value("weights",weights),value("bias",bias)],transB=1)
    # Share the complete feature encoder, weights of the unchanged corrections,
    # and any guard operations independent of the learned logits.
    rerouted = {HEAD_OUTPUT:new_logits}
    for old_node in installed_nodes:
        if not any(name in rerouted for name in old_node.input):
            continue
        clone = deepcopy(old_node)
        clone.name = PREFIX + "learned_" + old_node.name
        clone.input[:] = [rerouted.get(name,name) for name in old_node.input]
        for name in old_node.output:
            rerouted[name] = PREFIX + "learned_" + name
        clone.output[:] = [rerouted[name] for name in old_node.output]
        graph.graph.node.append(clone)
    learned_base = rerouted[ref_base]
    learned_amended = rerouted[previous["logits"]]
    new_probs = node("Softmax","learned_probs",[learned_base],axis=1)
    amended_probs = node("Softmax","learned_amended_probs",[learned_amended],axis=1)
    old_clear = node("Gather","installed_clear",[ref_probs,value("clear_index",[1],np.int64)],axis=1)
    new_block = node("Gather","learned_blocked",[new_probs,value("blocked_index",[2],np.int64)],axis=1)
    amended_clear = node("Gather","amended_clear",[amended_probs,PREFIX+"clear_index"],axis=1)
    direct_clear = node("GreaterOrEqual","direct_clear",[
        old_clear,value("existing_clear_min",baseline_bundle["thresholds"]["clear"])])
    confident = node("GreaterOrEqual","confident_block",[new_block,value("block_min",obstruction_min)])
    def margin(logits, name):
        clear = node("Gather",name+"_clear",[logits,PREFIX+"clear_index"],axis=1)
        blocked = node("Gather",name+"_blocked",[logits,PREFIX+"blocked_index"],axis=1)
        return node("Sub",name,[clear,blocked])

    clearance_gain = node("Sub","clearance_gain",[
        margin(learned_amended,"amended_margin"),margin(learned_base,"learned_margin")])
    amended_ready = node("GreaterOrEqual","amended_ready",[amended_clear,PREFIX+"existing_clear_min"])
    shift_ready = node("GreaterOrEqual","shift_ready",[clearance_gain,
        value("shift_min",baseline_bundle["clearance_minimum_log_odds_shift"])])
    amended_applies = node("And","amended_applies",[amended_ready,shift_ready])
    stays_blocked = node("Not","stays_blocked",[amended_applies])
    may_withdraw = node("And","may_withdraw",[confident,stays_blocked])
    if scope is not None:
        indices = np.asarray(scope["indices"],dtype=np.int64)
        centers = np.asarray(scope["centers"],dtype=np.float32)
        scale = np.asarray(scope["scale"],dtype=np.float32)
        radius = float(scope["radius"])
        if (indices.ndim != 1 or not len(indices) or len(np.unique(indices)) != len(indices)
                or min(indices)<0 or max(indices)>=weights.shape[1]
                or len(centers.shape)!=2 or centers.shape[1]!=len(indices)
                or scale.shape!=(len(indices),) or (scale<=0).any()
                or not np.isfinite(centers).all() or not np.isfinite(scale).all()
                or not np.isfinite(radius) or radius<=0):
            raise ValueError("Invalid held-out-validation scope parameters.")
        selected = node("Gather","scope_selected",[FEATURES,value("scope_indices",indices,np.int64)],axis=1)
        difference = node("Sub","scope_difference",[selected,value("scope_centers",centers)])
        normalized = node("Div","scope_normalized",[difference,value("scope_scale",scale)])
        squared = node("Mul","scope_squared",[normalized,normalized])
        distances = node("ReduceMean","scope_distance",[squared,value("scope_axis",[1],np.int64)],keepdims=0)
        nearest = node("ReduceMin","scope_nearest",[distances,value("scope_rows",[0],np.int64)],keepdims=1)
        close = node("LessOrEqual","in_scope",[nearest,value("scope_radius_squared",radius**2)])
        may_withdraw = node("And","scoped_withdraw",[may_withdraw,close])
    applies = node("And","applies",[direct_clear,may_withdraw])
    closed = node("Gather","closed",[ref_base,value("closed_index",[0],np.int64)],axis=1)
    open_pair = node("Gather","open_pair",[ref_base,value("open_indices",[1,2],np.int64)],axis=1)
    mass = node("ReduceLogSumExp","open_mass",[open_pair,value("axis",[1],np.int64)],keepdims=1)
    # The blocked redistribution keeps both the original Closed score and the
    # total Open mass. The amended output cannot subsequently restore Clear.
    tiny_clear = node("Sub","clear_logit",[mass,value("clear_offset",16.)])
    blocked = node("Sub","blocked_logit",[mass,value("blocked_offset",-np.log1p(-np.exp(-16.)))])
    replacement = node("Concat","changed",[closed,tiny_clear,blocked],axis=1)
    for name in GUARDED:
        node("Where",name,[applies,replacement,previous[name]],output=name)
    onnx.checker.check_model(graph,full_check=True)
    return baseline_bundle,graph


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("active","learned","output"):
        parser.add_argument("--"+field,required=True,type=Path)
    parser.add_argument("--obstruction-min",required=True,type=float)
    parser.add_argument("--scope",type=Path)
    args = parser.parse_args()
    if args.scope:
        with np.load(args.scope) as saved:
            scope = dict(saved)
    else:
        scope = None
    bundle,graph = protect(args.active,args.learned,args.obstruction_min,scope)
    raw = graph.SerializeToString()
    digest = sha256(raw).hexdigest()
    now = datetime.now(timezone.utc)
    result = {**bundle,"onnx_base64":base64.b64encode(raw).decode("ascii"),"onnx_sha256":digest,
              "trained_at":now.isoformat(),"model_id":f"garage-protected-head-{now:%Y%m%dT%H%M%SZ}-{digest[:12]}"}
    with args.output.open("x",encoding="utf-8") as output:
        json.dump(result,output,separators=(",",":"),allow_nan=False)
    print(result["model_id"])


if __name__ == "__main__":
    main()
