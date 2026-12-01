#!/usr/bin/env python3
"""合并 旧 v5 清洗集 + 2026-11-11 批次 + 2026-11-24 批次（产品已核对 12 场景），按工单分组 5 折。

输出：
    data/processed/union2/splits_group_5fold.json
    data/processed/union2/stats.json
    data/processed/union2/manifest.csv
    data/processed/union2/cls/fold{N}/{train,val}/<slug>/ （符号链接）
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / 'app/scenes.json').read_text(encoding='utf-8'))
SLUG = {name: meta['slug'] for name, meta in CONFIG['class_map'].items()}
IMG_EXT = {'.jpg', '.jpeg', '.png', '.webp'}
ORDER_RE = re.compile(r'(IKD\d+)')
TRAINABLE = {'core', 'hard'}


def sha_of(p: Path) -> str:
    h = hashlib.sha256()
    with p.open('rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def collect_v5():
    out = []
    man = ROOT / 'data/processed/v5/manifest.csv'
    base = ROOT / 'data/raw/recut'
    for r in csv.DictReader(man.open(encoding='utf-8-sig')):
        r = {k.lstrip('\ufeff'): v for k, v in r.items()}
        if r.get('bucket') not in TRAINABLE:
            continue
        if r['class'] not in SLUG:
            continue
        p = base / r['path']
        if not p.is_file():
            continue
        out.append(dict(src=str(p), label=r['class'], order=r['order'],
                        sha=r['sha256'].lower(), source='v5'))
    return out


def collect_batch(root: Path, source: str):
    out = []
    for d in sorted(p for p in root.rglob('*') if p.is_dir()):
        if d.name not in SLUG:
            continue
        for f in sorted(d.iterdir()):
            if f.suffix.lower() not in IMG_EXT:
                continue
            m = ORDER_RE.search(f.name)
            if not m:
                continue
            out.append(dict(src=str(f), label=d.name, order=m.group(0),
                            sha=sha_of(f), source=source))
    return out


def collect_1124(root: Path):
    out = []
    man = root / '照片整理清单.csv'
    for r in csv.DictReader(man.open(encoding='utf-8-sig')):
        if r['整理状态'] != '已核对场景':
            continue
        rel = r['相对位置'].replace('\\', '/')
        p = root / rel / r['文件名']
        label = rel.split('/')[-1]
        if label not in SLUG or not p.is_file():
            continue
        out.append(dict(src=str(p), label=label, order=r['维修工单号'],
                        sha=r['SHA256'].lower(), source='1124'))
    return out


def dedupe_by_sha(items):
    prio = {'1124': 0, '1111': 1, 'v5': 2}
    seen = {}
    keep = []
    dups = []
    for it in sorted(items, key=lambda x: (prio[x['source']], x['sha'])):
        if it['sha'] in seen:
            dups.append((it, seen[it['sha']]))
            continue
        seen[it['sha']] = it
        keep.append(it)
    return keep, dups


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--new', default='data/SPM系统AI识别训练照片_新增200张_20261124')
    ap.add_argument('--out', default='data/processed/union2')
    ap.add_argument('--folds', type=int, default=5)
    ap.add_argument('--seed', type=int, default=42)
    ap.add_argument('--fold', type=int, default=-1)
    ap.add_argument('--exclude-sha-file', default='')
    args = ap.parse_args()

    old = collect_v5()
    b1 = collect_batch(ROOT / 'data/SPM系统AI识别训练照片_新增_20261111-20261113', '1111')
    b2 = collect_1124(ROOT / args.new)
    print('原始来源：v5=%d 1111=%d 1124=%d 合计=%d'
          % (len(old), len(b1), len(b2), len(old) + len(b1) + len(b2)))

    keep, dups = dedupe_by_sha(old + b1 + b2)
    print('精确重复剔除 %d 张' % len(dups))
    for it, first in dups[:5]:
        print('   dup:', Path(it['src']).name, '(', it['source'], ')  same as ', Path(first['src']).name, '(', first['source'], ')')

    if args.exclude_sha_file:
        extra = set(json.loads(Path(args.exclude_sha_file).read_text(encoding='utf-8')))
        before = len(keep)
        keep = [it for it in keep if it['sha'] not in extra]
        print('额外排除 %d 张' % (before - len(keep)))

    no_order = [it for it in keep if not it['order']]
    if no_order:
        keep = [it for it in keep if it['order']]
    print('无工单号剔除 %d 张' % len(no_order))

    by_order = defaultdict(list)
    for it in keep:
        by_order[it['order']].append(it)
    orders = sorted(by_order)
    print('工单数 %d；可用样本 %d' % (len(orders), len(keep)))

    rng = random.Random(args.seed)
    rng.shuffle(orders)
    folds = [[] for _ in range(args.folds)]
    for i, o in enumerate(orders):
        folds[i % args.folds].append(o)

    out_dir = ROOT / args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    splits = []
    for fi, val_orders in enumerate(folds):
        val_set = set(val_orders)
        train = [it for it in keep if it['order'] not in val_set]
        val = [it for it in keep if it['order'] in val_set]
        splits.append(dict(
            fold=fi,
            train=[dict(src=t['src'], label=t['label'], slug=SLUG[t['label']], order=t['order'], source=t['source'], sha=t['sha']) for t in train],
            val=[dict(src=t['src'], label=t['label'], slug=SLUG[t['label']], order=t['order'], source=t['source'], sha=t['sha']) for t in val],
            train_orders=[o for o in orders if o not in val_set],
            val_orders=val_orders,
        ))
        print('  fold%d: train %d / val %d' % (fi, len(train), len(val)))

    (out_dir / 'splits_group_5fold.json').write_text(
        json.dumps(dict(root=str(ROOT), seed=args.seed, splits=splits), ensure_ascii=False, indent=1),
        encoding='utf-8')

    stats = dict(
        total=len(keep),
        orders=len(orders),
        per_source=dict(Counter(it['source'] for it in keep)),
        per_class=dict(Counter(it['label'] for it in keep)),
        dedup_removed=len(dups),
        no_order_removed=len(no_order),
        folds=[{'fold': s['fold'], 'train': len(s['train']), 'val': len(s['val'])} for s in splits],
        seed=args.seed, folds_n=args.folds,
    )
    (out_dir / 'stats.json').write_text(json.dumps(stats, ensure_ascii=False, indent=1), encoding='utf-8')

    with (out_dir / 'manifest.csv').open('w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['src', 'label', 'slug', 'order', 'source', 'sha'])
        for it in keep:
            w.writerow([it['src'], it['label'], SLUG[it['label']], it['order'], it['source'], it['sha']])

    targets = range(args.folds) if args.fold < 0 else [args.fold]
    for fi in targets:
        s = splits[fi]
        for part in ('train', 'val'):
            for it in s[part]:
                d = out_dir / 'cls' / ('fold%d' % fi) / part / it['slug']
                d.mkdir(parents=True, exist_ok=True)
                link = d / Path(it['src']).name
                if not link.exists() and not link.is_symlink():
                    link.symlink_to(Path(it['src']))
        print('  导出 fold%d 完成' % fi)

    print('输出：%s' % out_dir)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())