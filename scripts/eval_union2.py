#!/usr/bin/env python3
"""Evaluate a scene classifier on one fold of data/processed/union2."""
from __future__ import annotations
import argparse, json, pathlib
from collections import Counter
from ultralytics import YOLO
ROOT = pathlib.Path(__file__).resolve().parents[1]
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--weights', required=True)
    ap.add_argument('--split', default='data/processed/union2/splits_group_5fold.json')
    ap.add_argument('--fold', type=int, default=0)
    ap.add_argument('--imgsz', type=int, default=512)
    ap.add_argument('--device', default='mps')
    ap.add_argument('--out', required=True)
    ap.add_argument('--raw', action='store_true', help='加回被清洗排除的样本（评估产品原始标签口径）')
    ap.add_argument('--cleaning', default='var/audit_20261130/cleaning.json')
    ap.add_argument('--source-filter', default='', help='只评估某个数据来源，如 1124')
    ap.add_argument('--clean-domain', action='store_true',
                    help='只评估“旧数据里没有的工单”（排除 incumbent 见过同工单其它照片的样本）')
    args = ap.parse_args()
    splits = json.loads((ROOT / args.split).read_text(encoding='utf-8'))['splits']
    items = list(splits[args.fold]['val'])
    if args.raw:
        cleaning = json.loads((ROOT / args.cleaning).read_text(encoding='utf-8'))
        audit = json.loads((ROOT / 'var/audit_20261130/audit.json').read_text(encoding='utf-8'))
        cfg = json.loads((ROOT / 'app/scenes.json').read_text(encoding='utf-8'))['class_map']
        label2slug = {k: v['slug'] for k, v in cfg.items()}
        val_orders = set(splits[args.fold]['val_orders'])
        by_sha = {it['sha']: it for it in audit['new_items']}
        for sha in cleaning['exclude']:
            it = by_sha.get(sha)
            if not it or it['order'] not in val_orders:
                continue
            items.append(dict(src=it['path'], label=it['label'], slug=label2slug[it['label']],
                              order=it['order'], source='1124', sha=sha))
    if args.source_filter:
        items = [it for it in items if it['source'] == args.source_filter]
    if args.clean_domain:
        import csv, re
        old_orders = set()
        for r in csv.DictReader((ROOT / 'data/processed/v5/manifest.csv').open(encoding='utf-8-sig')):
            r = {k.lstrip('\ufeff'): v for k, v in r.items()}
            if r.get('order'):
                old_orders.add(r['order'])
        for p in (ROOT / 'data/SPM系统AI识别训练照片_新增_20261111-20261113').rglob('*'):
            m = re.search(r'IKD\d+', p.name)
            if m and p.is_file():
                old_orders.add(m.group(0))
        items = [it for it in items if it['order'] not in old_orders]
    print('eval items: %d' % len(items))
    model = YOLO(str(args.weights))
    names = model.names if isinstance(model.names, dict) else dict(enumerate(model.names))
    preds = []
    CH = 100
    for s in range(0, len(items), CH):
        chunk = items[s:s+CH]
        rs = model.predict(source=[it['src'] for it in chunk], imgsz=args.imgsz,
                            device=args.device, batch=16, verbose=False, stream=True)
        for it, r in zip(chunk, rs):
            if r.probs is None:
                preds.append(dict(**it, pred=None, conf=0.0)); continue
            preds.append(dict(**it, pred=names[int(r.probs.top1)], conf=float(r.probs.top1conf)))
    n = len(preds); correct = sum(1 for p in preds if p['pred'] == p['slug'])
    per_class = {}
    for slug in sorted({p['slug'] for p in preds}):
        xs = [p for p in preds if p['slug'] == slug]
        ok = sum(1 for p in xs if p['pred'] == slug)
        c = Counter(p['pred'] for p in xs if p['pred'] != slug)
        per_class[slug] = dict(n=len(xs), correct=ok, recall=round(ok/len(xs), 4) if xs else None,
                               confusions=dict(c.most_common(5)))
    per_source = {}
    for src in sorted({p['source'] for p in preds}):
        xs = [p for p in preds if p['source'] == src]
        ok = sum(1 for p in xs if p['pred'] == p['slug'])
        per_source[src] = dict(n=len(xs), correct=ok, top1=round(ok/len(xs), 4))
    thr = 0.85
    cov = [p for p in preds if p['conf'] >= thr]
    cov_ok = sum(1 for p in cov if p['pred'] == p['slug'])
    report = dict(weights=str(args.weights), fold=args.fold, split=args.split, imgsz=args.imgsz,
                  device=args.device, n=n, correct=correct, top1=round(correct/n, 6),
                  per_class=per_class, per_source=per_source,
                  auto_coverage=round(len(cov)/n, 4) if n else None,
                  auto_precision=round(cov_ok/len(cov), 4) if cov else None,
                  threshold=thr, predictions=preds)
    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k not in ('predictions', 'per_class', 'per_source')}, ensure_ascii=False))
    print('per_source:', json.dumps(per_source, ensure_ascii=False))
    for k, v in per_class.items(): print('  %-14s %3d/%3d %s' % (k, v['correct'], v['n'], v['confusions']))
    print('saved', out)
    return 0
if __name__ == '__main__':
    raise SystemExit(main())