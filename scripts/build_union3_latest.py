#!/usr/bin/env python3
"""最新口径数据集（v6-latest）：B1 core+hard + B2 文本类 + B3 已核对场景(剔除117可疑)。

与 build_union2 的差别：B2 的油液/滤芯标签按工单步骤、与 B3（按画面证据）口径冲突，
因此只保留 B2 文本类，使标签口径统一到最新批次（2026-11-24）。
"""
from __future__ import annotations
import argparse, csv, hashlib, json, random, re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT/'app/scenes.json').read_text(encoding='utf-8'))
SLUG = {name: meta['slug'] for name, meta in CONFIG['class_map'].items()}
IMG_EXT = {'.jpg','.jpeg','.png','.webp'}
ORDER_RE = re.compile(r'(IKD\d+)')
TRAINABLE = {'core','hard'}
TEXT_LABELS = {'01_车头及车牌号','02_行驶证VIN','03_车架贴牌VIN','04_里程表',
               '01_服务单首页VIN','02_服务单末页客户签字及服务站盖章'}

def sha_of(p: Path) -> str:
    h = hashlib.sha256()
    with p.open('rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()

def collect_v5():
    out=[]
    man=ROOT/'data/processed/20261113_v5_537/manifest.csv'
    base=ROOT/'data/raw/20261113_b1_743'
    for r in csv.DictReader(man.open(encoding='utf-8-sig')):
        r={k.lstrip('\ufeff'):v for k,v in r.items()}
        if r.get('bucket') not in TRAINABLE or r['class'] not in SLUG: continue
        p=base/r['path']
        if not p.is_file(): continue
        out.append(dict(src=str(p), label=r['class'], order=r['order'], sha=r['sha256'].lower(), source='v5'))
    return out

def collect_b2_text():
    out=[]
    root=ROOT/'data/raw/20261113_b2_771'
    for d in sorted(p for p in root.rglob('*') if p.is_dir()):
        if d.name not in TEXT_LABELS: continue
        for f in sorted(d.iterdir()):
            if f.suffix.lower() not in IMG_EXT: continue
            m=ORDER_RE.search(f.name)
            if not m: continue
            out.append(dict(src=str(f), label=d.name, order=m.group(0), sha=sha_of(f), source='1111_text'))
    return out

def collect_b3(exclude: set):
    out=[]
    root=ROOT/'data/raw/20261124_b3_2400'
    man=root/'照片整理清单.csv'
    for r in csv.DictReader(man.open(encoding='utf-8-sig')):
        if r['整理状态']!='已核对场景': continue
        rel=r['相对位置'].replace('\\','/'); label=rel.split('/')[-1]
        p=root/rel/r['文件名']
        if label not in SLUG or not p.is_file(): continue
        s=r['SHA256'].lower()
        if s in exclude: continue
        out.append(dict(src=str(p), label=label, order=r['维修工单号'], sha=s, source='1124'))
    return out

def main() -> int:
    ap=argparse.ArgumentParser()
    ap.add_argument('--out', default='data/processed/20261130_v6_latest_3178')
    ap.add_argument('--exclude-sha-file', default='var/audit_20261130/exclude_sha.json')
    ap.add_argument('--folds', type=int, default=5)
    ap.add_argument('--seed', type=int, default=42)
    ap.add_argument('--fold', type=int, default=-1)
    args=ap.parse_args()
    exclude=set(json.loads(Path(args.exclude_sha_file).read_text(encoding='utf-8')))
    items=collect_v5()+collect_b2_text()+collect_b3(exclude)
    print('raw: v5=%d b2text=%d b3=%d total=%d' % (sum(1 for i in items if i['source']=='v5'),
          sum(1 for i in items if i['source']=='1111_text'), sum(1 for i in items if i['source']=='1124'), len(items)))
    # dedupe by sha (priority b3 > b2text > v5)
    prio={'1124':0,'1111_text':1,'v5':2}
    seen={}; keep=[]; dups=0
    for it in sorted(items, key=lambda x:(prio[x['source']], x['sha'])):
        if it['sha'] in seen: dups+=1; continue
        seen[it['sha']]=it; keep.append(it)
    print('dedupe removed:', dups, 'keep:', len(keep))
    by_order=defaultdict(list)
    for it in keep: by_order[it['order']].append(it)
    orders=sorted(by_order)
    rng=random.Random(args.seed); rng.shuffle(orders)
    folds=[[] for _ in range(args.folds)]
    for i,o in enumerate(orders): folds[i%args.folds].append(o)
    out_dir=ROOT/args.out; out_dir.mkdir(parents=True, exist_ok=True)
    splits=[]
    for fi,val_orders in enumerate(folds):
        val_set=set(val_orders)
        train=[it for it in keep if it['order'] not in val_set]
        val=[it for it in keep if it['order'] in val_set]
        splits.append(dict(fold=fi,
            train=[dict(src=i['src'],label=i['label'],slug=SLUG[i['label']],order=i['order'],source=i['source'],sha=i['sha']) for i in train],
            val=[dict(src=i['src'],label=i['label'],slug=SLUG[i['label']],order=i['order'],source=i['source'],sha=i['sha']) for i in val],
            train_orders=[o for o in orders if o not in val_set], val_orders=val_orders))
        print('fold%d: train %d / val %d' % (fi, len(train), len(val)))
    (out_dir/'splits_group_5fold.json').write_text(json.dumps(dict(root=str(ROOT), seed=args.seed, splits=splits), ensure_ascii=False, indent=1), encoding='utf-8')
    stats=dict(total=len(keep), orders=len(orders), per_source=dict(Counter(i['source'] for i in keep)),
               per_class=dict(Counter(i['label'] for i in keep)), dedup_removed=dups,
               folds=[{'fold':s['fold'],'train':len(s['train']),'val':len(s['val'])} for s in splits],
               seed=args.seed, folds_n=args.folds,
               label_policy='latest batch (B3 2026-11-24) scene labels; B2 oil/filter labels excluded (step-based noise)')
    (out_dir/'stats.json').write_text(json.dumps(stats, ensure_ascii=False, indent=1), encoding='utf-8')
    with (out_dir/'manifest.csv').open('w', encoding='utf-8', newline='') as fh:
        w=csv.writer(fh); w.writerow(['src','label','slug','order','source','sha'])
        for it in keep: w.writerow([it['src'],it['label'],SLUG[it['label']],it['order'],it['source'],it['sha']])
    targets=range(args.folds) if args.fold<0 else [args.fold]
    for fi in targets:
        s=splits[fi]
        for part in ('train','val'):
            for it in s[part]:
                d=out_dir/'cls'/('fold%d'%fi)/part/it['slug']; d.mkdir(parents=True, exist_ok=True)
                link=d/Path(it['src']).name
                if not link.exists() and not link.is_symlink(): link.symlink_to(Path(it['src']))
        print('导出 fold%d 完成' % fi)
    print('输出：%s' % out_dir)
    for k,v in sorted(stats['per_class'].items(), key=lambda kv:-kv[1]): print('  %-30s %d' % (k,v))
    return 0

if __name__ == '__main__':
    raise SystemExit(main())