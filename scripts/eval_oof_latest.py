#!/usr/bin/env python3
"""严格 OOF 评测（v6-latest / union3）：每个图只由“没见过该工单”的折模型预测。

输出：
  - union3 全集 OOF (3176)
  - 最新批次 B3（2026-11-24，产品场景标签）raw 2400 / cleaned 2283 的 OOF
  - 与现网 v5.1.0 在同一 B3 2400 上的配对对比（McNemar）
"""
from __future__ import annotations
import argparse, csv, json, pathlib, re
from collections import Counter
from math import comb
from ultralytics import YOLO

ROOT = pathlib.Path(__file__).resolve().parents[1]

def chunk_pred(model, items, imgsz, device, chunk=100):
    out = []
    for s in range(0, len(items), chunk):
        part = items[s:s+chunk]
        rs = model.predict(source=[it['src'] for it in part], imgsz=imgsz, device=device,
                            batch=16, verbose=False, stream=True)
        names = model.names if isinstance(model.names, dict) else dict(enumerate(model.names))
        for it, r in zip(part, rs):
            if r.probs is None:
                out.append(dict(**it, pred=None, conf=0.0)); continue
            out.append(dict(**it, pred=names[int(r.probs.top1)], conf=float(r.probs.top1conf)))
    return out

def metrics(preds):
    n = len(preds); correct = sum(1 for p in preds if p['pred'] == p['slug'])
    per_class = {}
    for slug in sorted({p['slug'] for p in preds}):
        xs = [p for p in preds if p['slug'] == slug]
        ok = sum(1 for p in xs if p['pred'] == slug)
        per_class[slug] = dict(n=len(xs), correct=ok, recall=round(ok/len(xs),4) if xs else None,
                               confusions=dict(Counter(p['pred'] for p in xs if p['pred']!=slug).most_common(4)))
    per_source = {}
    for src in sorted({p['source'] for p in preds}):
        xs=[p for p in preds if p['source']==src]
        ok=sum(1 for p in xs if p['pred']==p['slug'])
        per_source[src]=dict(n=len(xs), correct=ok, top1=round(ok/len(xs),4))
    cov=[p for p in preds if p['conf']>=0.85]
    cov_ok=sum(1 for p in cov if p['pred']==p['slug'])
    return dict(n=n, correct=correct, top1=round(correct/n,6) if n else None,
                per_class=per_class, per_source=per_source,
                auto_coverage=round(len(cov)/n,4) if n else None,
                auto_precision=round(cov_ok/len(cov),4) if cov else None, threshold=0.85)

def mcnemar(pa, pb):
    # pa: new OOF preds, pb: baseline preds; both dicts keyed by src and have label slug
    b = c = 0
    for src, p in pa.items():
        q = pb.get(src) or {}
        a_ok = p['pred'] == p['slug']
        b_ok = q.get('pred') == q.get('slug')
        if a_ok and not b_ok: b += 1
        elif b_ok and not a_ok: c += 1
    n = len(pa)
    k = min(b, c); m = b + c
    p = min(1.0, (sum(comb(m, i) for i in range(0, k+1)) / 2**m * 2) if m else 1.0)
    return dict(n=n, win=b, lose=c, delta_pt=round((b-c)/n*100, 2) if n else None, mcnemar_p=round(p, 4))

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default='data/processed/20261130_v6_latest_3178')
    ap.add_argument('--weights-pattern', default='var/runs/v6latest_scene_f{fold}/weights/best.pt')
    ap.add_argument('--split', default='')
    ap.add_argument('--b3-root', default='data/raw/20261124_b3_2400')
    ap.add_argument('--b3-baseline', default='var/audit_20261130/preds_new.json')
    ap.add_argument('--imgsz', type=int, default=512)
    ap.add_argument('--device', default='mps')
    ap.add_argument('--out', default='docs/reports/oof_v6_latest_20261130.json')
    args = ap.parse_args()
    data_dir = ROOT / args.data
    split_path = ROOT / (args.split or str(pathlib.Path(args.data)/'splits_group_5fold.json'))
    splits = json.loads(split_path.read_text(encoding='utf-8'))['splits']
    cfg = json.loads((ROOT/'app/scenes.json').read_text(encoding='utf-8'))['class_map']
    label2slug = {k: v['slug'] for k, v in cfg.items()}
    slug2label = {v['slug']: k for k, v in cfg.items()}

    # 1) 折内 val 预测（strict OOF）
    all_preds = []
    per_fold = {}
    for s in splits:
        fold = s['fold']
        weights = ROOT / args.weights_pattern.format(fold=fold)
        if not weights.is_file():
            raise SystemExit(f'missing fold weights: {weights}')
        model = YOLO(str(weights))
        preds = chunk_pred(model, s['val'], args.imgsz, args.device)
        per_fold[fold] = metrics(preds)
        all_preds.extend(preds)
        print('fold%d val: %d/%d = %.2f%%' % (fold, per_fold[fold]['correct'], per_fold[fold]['n'], per_fold[fold]['top1']*100), flush=True)
    overall = metrics(all_preds)

    # 2) B3 raw 2400：把被清洗剔除的 117 张也找回（不在训练/折 list 里，但按工单分折预测）
    b3_items = []
    for r in csv.DictReader((ROOT/args.b3_root/'照片整理清单.csv').open(encoding='utf-8-sig')):
        if r['整理状态'] != '已核对场景':
            continue
        rel = r['相对位置'].replace('\\','/'); label = rel.split('/')[-1]
        p = ROOT/args.b3_root/rel/r['文件名']
        if label not in label2slug or not p.is_file():
            continue
        b3_items.append(dict(src=str(p), label=label, slug=label2slug[label], order=r['维修工单号'], source='1124'))
    b3_by_src = {it['src']: it for it in b3_items}
    # 已有 fold val 预测
    for p in all_preds:
        if p['source'] == '1124':
            b3_by_src.pop(p['src'], None)
    # 剩余（被剔除的）按工单所属折预测
    order2fold = {}
    for s in splits:
        for o in s['val_orders']:
            order2fold[o] = s['fold']
    missing = list(b3_by_src.values())
    print('B3 extras to predict:', len(missing), flush=True)
    extra_preds = []
    for fold in sorted(set(order2fold.values())):
        part = [it for it in missing if order2fold.get(it['order']) == fold]
        if not part: continue
        weights = ROOT / args.weights_pattern.format(fold=fold)
        model = YOLO(str(weights))
        extra_preds.extend(chunk_pred(model, part, args.imgsz, args.device))
    # 少数被清洗剔除后整单没有进入任何一折的图片（order 不在任何 val_orders）：
    # 这些 order 没被任何折模型训练过，用 fold0 模型预测同样安全。
    rest = [it for it in missing if it['order'] not in order2fold]
    if rest:
        model = YOLO(str(ROOT / args.weights_pattern.format(fold=0)))
        extra_preds.extend(chunk_pred(model, rest, args.imgsz, args.device))
        print('fallback fold0 for orders not in any fold:', len(rest), flush=True)
    b3_all_raw = list(all_preds) + extra_preds
    b3_raw = [p for p in b3_all_raw if p['source'] == '1124' and p['src'] in {it['src'] for it in b3_items}]
    # 去重（同一 src 可能重复出现）
    seen = {}
    for p in b3_raw: seen[p['src']] = p
    b3_raw = list(seen.values())
    b3_clean = [p for p in b3_raw if p['src'] in {it['src'] for it in all_preds}]

    # 3) 现网 v5.1.0 在 B3 2400 上的基线
    baseline = json.loads((ROOT/args.b3_baseline).read_text(encoding='utf-8'))
    base_by_src = {pathlib.Path(p['path']).resolve().as_posix(): dict(src=p['path'], label=p['label'], slug=label2slug[p['label']], pred=p['pred_slug'], conf=p['conf']) for p in baseline}
    base_for_cmp = {it['src']: base_by_src.get(pathlib.Path(it['src']).resolve().as_posix()) for it in b3_items}
    base_for_cmp = {k: v for k, v in base_for_cmp.items() if v}
    oof_for_cmp = {p['src']: p for p in b3_raw}
    common = set(oof_for_cmp) & set(base_for_cmp)
    mc = mcnemar({k: oof_for_cmp[k] for k in common}, {k: base_for_cmp[k] for k in common})

    report = dict(evaluation='strict_grouped_out_of_fold', dataset=str(data_dir), split=str(split_path),
                  imgsz=args.imgsz, device=args.device, overall=overall, per_fold=per_fold,
                  b3_latest_batch=dict(raw_2400=metrics(b3_raw), cleaned_2283=metrics(b3_clean)),
                  b3_vs_v510=dict(v510_raw_2400_top1=round(sum(1 for v in base_for_cmp.values() if v['pred']==v['slug'])/len(base_for_cmp),6),
                                   oof_on_common_top1=round(sum(1 for k in common if oof_for_cmp[k]['pred']==oof_for_cmp[k]['slug'])/len(common),6),
                                   mcnemar=mc),
                  predictions_b3_raw=b3_raw)
    out = ROOT/args.out; out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k not in ('predictions_b3_raw','per_fold')}, ensure_ascii=False, indent=1))
    print('per_fold:', {f: round(v['top1']*100,2) for f, v in per_fold.items()})
    print('saved', out)
    return 0

if __name__ == '__main__':
    raise SystemExit(main())