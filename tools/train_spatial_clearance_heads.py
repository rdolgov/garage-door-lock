"""Fit independent spatial clearance scores from reviewed encoder features.

Each example supplies a frozen encoder vector, an event ID, optional person
position, and an independently reviewed other-obstruction label. Unreviewed
labels contribute no loss to their head. Event and class balancing applies
before the separate logistic losses and spatial weighting.
"""
from collections import Counter

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F


TARGETS = ('exterior', 'crossing', 'obstruction')
TILE_FEATURES = 1920
TILE_WEIGHTS = (
    (1.,) * 12,
    (1., 1.3, 1., 1.22, .6, 1.08, .85, 1., .75, .86, 1.18, 1.36),
    (.72, 1.23, 1., 1.32, .42, .65, .61, .82, 1., 1.22, 1.42, 1.65),
)


def label(row, target):
    if target == 'obstruction':
        return row['obstruction']
    if row['person'] == 'unreviewed':
        return None
    return int(row['person'] == ('outside' if target == 'exterior' else 'crossing'))


def fit_head(data, target, width, region, penalty, seed, keep=None):
    observed = [(row, vector) for row, vector in data if label(row, target) is not None]
    rows, features = zip(*observed, strict=True)
    labels = [label(row, target) for row in rows]
    if set(labels) != {0, 1}:
        raise ValueError(f'{target} needs observed positives and negatives.')
    inputs = torch.as_tensor(np.stack(features), device='cuda')
    targets = torch.tensor(labels, device='cuda', dtype=torch.float32)
    events = Counter((row['event'], value) for row, value in zip(rows, labels, strict=True))
    classes = Counter(value for _, value in events)
    weights = torch.tensor([1 / (events[row['event'], value] * classes[value])
                            for row, value in zip(rows, labels, strict=True)], device='cuda', dtype=torch.float32)
    weights /= weights.sum()
    center = (inputs * weights[:, None]).sum(0)
    spread = ((inputs - center).square() * weights[:, None]).sum(0)
    tile_weights = torch.tensor(TILE_WEIGHTS[region], device='cuda').repeat_interleave(TILE_FEATURES)
    scale = (tile_weights / (spread + .24)).sqrt()
    normalized = (inputs - center) * scale

    indices = None
    if keep:
        negative, positive = normalized[targets == 0], normalized[targets == 1]
        negative_weight, positive_weight = weights[targets == 0], weights[targets == 1]
        # Equal capacity in each tile keeps a strong outside appearance cue
        # from dropping the feature tiles that cover the threshold floor.
        signal = ((positive_weight @ positive) / positive_weight.sum()
                  - (negative_weight @ negative) / negative_weight.sum()).abs()
        groups = signal.reshape(12, TILE_FEATURES)
        indices = torch.cat([tile.topk(keep // 12).indices + TILE_FEATURES * i for i, tile in enumerate(groups)])
        normalized, center, scale = normalized[:, indices], center[indices], scale[indices]

    torch.manual_seed(seed)
    if width == 1:
        head = first = nn.Linear(normalized.shape[1], 1, device='cuda')
    else:
        first = nn.Linear(normalized.shape[1], width, device='cuda')
        head = nn.Sequential(first, nn.ReLU(), nn.Linear(width, 1, device='cuda'))
    optimizer = torch.optim.AdamW(head.parameters(), lr=.0015 if width == 1 else .00055, weight_decay=.025)
    for _ in range(280):
        logits = head(normalized).flatten()
        margin_loss = F.softplus((2 * targets - 1) * (-logits) + 1.15)
        maximum_cases = min(10, len(targets))
        hardest = (margin_loss * weights / weights.max()).topk(maximum_cases).values.mean()
        loss = (margin_loss @ weights) + .11 * hardest + penalty * first.weight.square().sum() / width
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        optimizer.step()

    with torch.no_grad():
        weight = first.weight * scale
        params = {target + '_input': weight.cpu().numpy(), target + '_bias': (first.bias - weight @ center).cpu().numpy()}
        if width != 1:
            params[target + '_output'] = head[2].weight.cpu().numpy()
            params[target + '_output_bias'] = head[2].bias.cpu().numpy()
    if indices is not None:
        params[target + '_indices'] = indices.cpu().numpy()
    return params, {'negative': labels.count(0), 'positive': labels.count(1), 'loss': float(loss.detach())}


def score(parameters, features, target):
    if target + '_indices' in parameters:
        features = features[:, parameters[target + '_indices']]
    scores = features @ parameters[target + '_input'].T + parameters[target + '_bias']
    if target + '_output' in parameters:
        scores = np.maximum(scores, 0) @ parameters[target + '_output'].T + parameters[target + '_output_bias']
    return scores[:, 0]
