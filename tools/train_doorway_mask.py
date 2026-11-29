"""Fit matched MobileNet clearance heads for the full frame and a fixed doorway polygon.

Training/selection sees only the fit and calibration events. The score command reuses
the identical source-pixel mask, letterboxing and normalization for independent replay.
Weights, capture manifests and receipts belong in the ignored local experiment folder.
"""
import argparse
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import math
from pathlib import Path
import random
import sys

import numpy as np
from PIL import Image, ImageDraw, __version__ as PILLOW_VERSION

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'capture_service')]
from mobilenet_head import CONFIG, MEAN, STD, letterboxed_regions

SIZE = (192, 320)
ROI = [(0, 0, 720, 1280)]
FILL = tuple(round(float(x) * 255) for x in MEAN)
TASK = 'clearance_doorway_experiment'
RECIPES = {
    'shallow': dict(seed=29011, warmup=3, epochs=14, blocks=3, lr=3e-5, strength=1.0),
    'deep': dict(seed=29013, warmup=3, epochs=18, blocks=6, lr=5e-5, strength=1.2),
}
MASK_FILES = {'full': None, 'mask': 'mask-polygon.json', 'jamb': 'mask-jamb-band.json'}
ARMS = [f'{view}-{recipe}' for view in MASK_FILES for recipe in RECIPES]
BATCH = 24
LIGHTS = ('original', 'dim', 'bright', 'gamma', 'side_left', 'side_right')
MIN_CLEAR_LOGIT = math.log(99)
LABELS = {'open_clear': 0, 'open_blocked': 1}
PRETRAINED = ROOT / 'data/models/embedding-v1/pretrained-cache'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def save(path, value):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write('\n')


def mask_image(polygon):
    if polygon.get('width') != 720 or polygon.get('height') != 1280:
        raise ValueError('Unexpected mask source geometry.')
    points = polygon['points']
    if len(points) < 3 or any(len(p) != 2 or not 0 <= p[0] <= 720 or not 0 <= p[1] <= 1280 for p in points):
        raise ValueError('Invalid doorway polygon.')
    image = Image.new('L', (720, 1280), 0)
    ImageDraw.Draw(image).polygon([tuple(p) for p in points], fill=255)
    return image


def prepared(raw, mask):
    with Image.open(BytesIO(raw)) as source:
        rgb = source.convert('RGB')
        if rgb.size != (720, 1280):
            raise ValueError('Camera geometry changed.')
        if mask is not None:
            rgb = Image.composite(rgb, Image.new('RGB', rgb.size, FILL), mask)
        return letterboxed_regions(rgb, ROI, SIZE)[0]


def retained_canvas(mask):
    source = Image.new('RGB', (720, 1280), 'white') if mask is None else mask.convert('RGB')
    # Padding from the production resize helper has the per-channel ImageNet mean.
    return (letterboxed_regions(source, ROI, SIZE)[0][:, :, 0] > FILL[0]).astype(np.float32)


def load_rows(path):
    document = read(path)
    return document if isinstance(document, list) else document.get('rows', document.get('items', document.get('cases')))


def raw_image(row):
    raw = Path(row['path']).read_bytes()
    sha = row.get('sha256') or row['image_sha256']
    if sha256(raw).hexdigest() != sha:
        raise ValueError(f"Source changed: {row['id']}")
    return raw


def sigmoid(x):
    return float(np.exp(-np.logaddexp(0.0, -float(x))))


def verify_plan(run):
    plan = read(run/'training-plan.json')
    for fn in ('split.json', 'mask-polygon.json', 'mask-jamb-band.json'):
        if digest(run/fn) != plan['inputs'][fn]:
            raise ValueError(f'Frozen input changed: {fn}')
    if any(digest(ROOT/p) != value for p, value in plan['sources'].items()):
        raise ValueError('A frozen training source changed.')
    return plan


def freeze(run):
    rows = load_rows(run/'split.json')
    groups = {}
    hashes = {}
    for row in rows:
        if row['split'] != groups.setdefault(row['event'], row['split']):
            raise ValueError('Event leakage across partitions.')
        pair = (row['split'], row['label'])
        if pair != hashes.setdefault(row['sha256'], pair):
            raise ValueError('Image leakage or conflicting labels across partitions.')
    for fn in MASK_FILES.values():
        if fn:
            mask_image(read(run/fn))
    saved_weights = PRETRAINED/'checkpoints/mobilenet_v3_small-047dcff4.pth'
    source = [Path(__file__), ROOT/'tools/train_mobilenet.py', ROOT/'capture_service/mobilenet_head.py']
    save(run/'training-plan.json', dict(
        arms=ARMS, recipes=RECIPES, shape=list(SIZE), batch=BATCH, lights=list(LIGHTS),
        input_description='Full and mask have exactly the same full-frame resize; mask replaces the exterior with mean RGB before resize. The full original remains available for position/motion/vetoes.',
        policy='Direct score >=0 margin is a diagnostic. Release candidate only promotes existing Open/Blocked, with all protected obstacle vetoes false and masked logit margin >= threshold. Every other state stays the same.',
        selection='For each recipe select checkpoint by minimum event/class-balanced calibration BCE after 6 fine-tuning epochs. Threshold=max(log(99), max obstacle margin across 6 fit/calibration lighting views + 1.0). Rank the two models per view by event-weighted calibration Clear recall over all six lighting views, then lower calibration BCE, then arm name. No test selection.',
        pretrained_sha256=digest(saved_weights), inputs={n:digest(run/n) for n in ('split.json','mask-polygon.json','mask-jamb-band.json')},
        sources={p.relative_to(ROOT).as_posix():digest(p) for p in source},
        group_counts=dict(Counter(groups.values())), image_counts=dict(Counter(v[0] for v in hashes.values()))))


def fixed_light(images, style):
    if style == 'original':
        return images
    if style == 'dim':
        return (images * .58).clamp(0, 1)
    if style == 'bright':
        return (images * 1.38).clamp(0, 1)
    if style == 'gamma':
        return images.pow(1.55)
    import torch
    x = torch.linspace(.46, 1.12, images.shape[-1], device=images.device)
    return (images * (x if style == 'side_left' else x.flip([0]))).clamp(0, 1)


def fit(run, arm):
    import torch
    from torch import nn
    from tools.train_mobilenet import Network, augment, normalized, sample_weights
    plan = verify_plan(run)
    torch.hub.set_dir(str(PRETRAINED))
    if not torch.cuda.is_available() or PILLOW_VERSION != '10.2.0':
        raise RuntimeError('CUDA and Pi-compatible Pillow 10.2.0 are required.')
    check = torch.ones((4, 4), device='cuda', requires_grad=True)
    (check @ check).sum().backward()
    if check.grad is None or not torch.isfinite(check.grad).all():
        raise RuntimeError('CUDA gradient smoke failed.')
    view, recipe_name = arm.split('-')
    recipe = RECIPES[recipe_name]
    seed = recipe['seed']
    random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)
    np.random.seed(seed)
    torch.set_num_threads(2)
    torch.backends.cudnn.benchmark = False
    CONFIG[TASK] = dict(backbone='mobilenet_v3_small', channels=576, rois=ROI, size=SIZE, classes=list(LABELS))
    mask_file = MASK_FILES[view]
    mask = mask_image(read(run/mask_file)) if mask_file else None
    area = torch.from_numpy(retained_canvas(mask)).cuda()[None, None, None]
    fill = torch.tensor(FILL, device='cuda').view(1, 1, 3, 1, 1)/255
    baseline_rows = load_rows(run/'split.json')

    def samples(split):
        rows = [r for r in baseline_rows if r['split'] == split and r['label'] in LABELS]
        items = np.stack([prepared(raw_image(r), mask) for r in rows])
        x = torch.from_numpy(items).permute(0, 3, 1, 2).unsqueeze(1).contiguous()
        y = torch.tensor([LABELS[r['label']] for r in rows])
        if len(set(y.tolist())) != 2:
            raise ValueError(f'Missing one class in {split} split.')
        w = sample_weights([dict(group=r['event']) for r in rows], y)
        return rows, x, y.cuda(), w.cuda()

    fit_rows, x, y, weight = samples('fit')
    cal_rows, xc, yc, wc = samples('calibration')
    path = run/'arms'/arm
    path.mkdir(parents=True, exist_ok=False)
    model = Network(TASK).cuda()
    model.features.requires_grad_(False)
    optim = torch.optim.AdamW(model.head.parameters(), lr=.001, weight_decay=.01)
    loss_fn = nn.CrossEntropyLoss(reduction='none')
    scaler = torch.amp.GradScaler('cuda')
    history = []
    best = None

    @torch.inference_mode()
    def margin(photos, style='original'):
        model.eval()
        out = []
        for cpu_batch in photos.split(BATCH):
            rgb = cpu_batch.cuda().float()/255
            rgb = fixed_light(rgb, style)
            if style != 'original':
                rgb = rgb * area + fill * (1-area)
            logits = model(normalized(rgb))
            out.append(logits[:, 0] - logits[:, 1])
        return torch.cat(out)

    for epoch in range(1, recipe['epochs']+1):
        if epoch == recipe['warmup'] + 1:
            model.features[-recipe['blocks']:].requires_grad_(True)
            optim = torch.optim.AdamW([
                dict(params=model.head.parameters(), lr=.0003),
                dict(params=[p for p in model.features.parameters() if p.requires_grad], lr=recipe['lr']),
            ], weight_decay=.01)
        model.eval()
        model.head.train()
        for idx in torch.randperm(len(x)).split(BATCH):
            rgb = augment(x[idx].cuda().float()/255, strength=recipe['strength'])
            rgb = rgb*area + fill*(1-area)
            with torch.autocast('cuda', dtype=torch.float16):
                logit = model(normalized(rgb))
                loss = (loss_fn(logit,y[idx]) * weight[idx]).mean()
            optim.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(optim)
            nn.utils.clip_grad_norm_(model.parameters(), 5.)
            scaler.step(optim)
            scaler.update()
        m = margin(xc)
        cost = float((nn.functional.softplus(m*(yc*2-1))*wc).mean().item())
        metric = dict(epoch=epoch, loss=cost, correct=int(((m>=0) == (yc==0)).sum().item()))
        history.append(metric)
        print(arm, epoch, metric, flush=True)
        if epoch >= recipe['warmup']+6 and (best is None or cost < best[0]):
            best=(cost,epoch,{k:p.detach().cpu().clone() for k,p in model.state_dict().items()})
    model.load_state_dict(best[2])
    calibration = {}
    max_obstacle = -float('inf')
    fit_blocked = x[(y==1).cpu()]
    for style in LIGHTS:
        m = margin(xc, style)
        calibration[style] = m.cpu().tolist()
        max_obstacle = max(max_obstacle, margin(fit_blocked, style).max().item(), m[yc==1].max().item())
    cutoff = float(max(MIN_CLEAR_LOGIT, max_obstacle+1))
    votes = torch.tensor(list(calibration.values())).cuda()[:, yc==0] >= cutoff
    clear_w = wc[yc==0]
    recall = float((votes.float()*clear_w).sum().item()/(len(LIGHTS)*clear_w.sum().item()))
    model = model.cpu().eval()
    import onnxruntime as ort
    input_rgb = xc[:2].float()/255
    example = normalized(input_rgb)
    torch.onnx.export(model,example,path/'model.onnx',input_names=['images'],output_names=['logits'],
                      dynamic_axes={'images':{0:'N'},'logits':{0:'N'}},opset_version=17,dynamo=False)
    opts = ort.SessionOptions()
    opts.intra_op_num_threads=2
    ort_s=ort.InferenceSession(str(path/'model.onnx'),sess_options=opts,providers=['CPUExecutionProvider'])
    got=ort_s.run(None,{'images':example.numpy()})[0]
    with torch.inference_mode():
        known=model(example).numpy()
    parity=float(np.max(np.abs(got-known)))
    if parity > .0005:
        raise ValueError(f'Export error on calibration photos: {parity}')
    receipt = dict(arm=arm, model_sha256=digest(path/'model.onnx'), plan_sha256=digest(run/'training-plan.json'),
                   calibration_balanced_loss=best[0], calibration_clear_recall=recall,
                   threshold_logit_margin=cutoff, threshold_p_clear=sigmoid(cutoff), max_fit_cal_obstacle_margin=max_obstacle,
                   seed=seed, samples={'fit':len(fit_rows),'calibration':len(cal_rows)}, epoch=best[1], history=history,
                   gpu=torch.cuda.get_device_name(),peak_allocated_bytes=torch.cuda.max_memory_allocated(),
                   calibration_margins=calibration,calibration_ids=[r['id'] for r in cal_rows],export_parity_abs=parity)
    save(path/'fit.json',receipt)


def select(run):
    verify_plan(run)
    arms=[read(run/'arms'/arm/'fit.json') for arm in ARMS]
    result={}
    for view in MASK_FILES:
        family=[r for r in arms if r['arm'].startswith(view+'-')]
        best=min(family,key=lambda r:(-r['calibration_clear_recall'],r['calibration_balanced_loss'],r['arm']))
        result[view]={k:best[k] for k in ('arm','model_sha256','threshold_logit_margin','threshold_p_clear',
                                          'calibration_clear_recall','calibration_balanced_loss')}
    result['plan_sha256']=digest(run/'training-plan.json')
    save(run/'selected-arms.json',result)


class Scorer:
    def __init__(self, run, arm):
        import onnxruntime as ort
        if PILLOW_VERSION != '10.2.0':
            raise RuntimeError('Replay requires Pillow 10.2.0.')
        self.run=Path(run)
        fit_receipt=read(self.run/'arms'/arm/'fit.json')
        source=self.run/'arms'/arm/'model.onnx'
        if digest(source) != fit_receipt['model_sha256']:
            raise ValueError('Export checksum mismatch.')
        self.cutoff=fit_receipt['threshold_logit_margin']
        mask_file = MASK_FILES[arm.split('-')[0]]
        self.mask=mask_image(read(self.run/mask_file)) if mask_file else None
        options=ort.SessionOptions()
        options.intra_op_num_threads=4
        options.inter_op_num_threads=1
        self.session=ort.InferenceSession(str(source),sess_options=options,providers=['CPUExecutionProvider'])

    def score_bytes(self, images):
        rgb = np.stack([prepared(raw, self.mask) for raw in images]).astype(np.float32)
        x=np.ascontiguousarray(((rgb/255-MEAN)/STD).transpose(0,3,1,2))
        logits=self.session.run(None,{'images':x})[0]
        return (logits[:,0]-logits[:,1]).tolist()


def score(run, arm, manifest, output):
    verify_plan(run)
    scorer=Scorer(run,arm)
    rows=load_rows(manifest)
    results=[]
    for start in range(0,len(rows),16):
        group=rows[start:start+16]
        margins=scorer.score_bytes([raw_image(r) for r in group])
        results.extend(dict(id=r['id'],logit_margin=m,p_clear=sigmoid(m)) for r,m in zip(group,margins))
    save(output,dict(arm=arm,threshold_logit_margin=scorer.cutoff,threshold_p_clear=sigmoid(scorer.cutoff),rows=results))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=['freeze','fit','select','score'])
    parser.add_argument('--run',type=Path,required=True)
    parser.add_argument('--arm',choices=ARMS)
    parser.add_argument('--manifest',type=Path)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    if args.stage=='freeze':
        freeze(args.run)
    elif args.stage=='fit' and args.arm:
        fit(args.run,args.arm)
    elif args.stage=='select':
        select(args.run)
    elif args.stage=='score' and args.arm and args.manifest and args.output:
        score(args.run,args.arm,args.manifest,args.output)
    else:
        parser.error('Missing stage options.')


if __name__=='__main__':
    main()
