#!/usr/bin/env python3
import json, pathlib, csv
ROOT=pathlib.Path('/Users/deepway/data/spmcv')
src=ROOT/'data/processed/union2/splits_group_5fold.json'
out=ROOT/'data/processed/union2_newonly'
data=json.loads(src.read_text(encoding='utf-8'))
splits=data['splits']
new_splits=[]
for s in splits:
    train=[it for it in s['train'] if it['source']=='1124']
    val=[it for it in s['val'] if it['source']=='1124']
    new_splits.append(dict(fold=s['fold'], train=train, val=val,
                           train_orders=s['train_orders'], val_orders=s['val_orders']))
    print('fold%d new-only: train %d / val %d' % (s['fold'], len(train), len(val)))
out.mkdir(parents=True, exist_ok=True)
(out/'splits_group_5fold.json').write_text(json.dumps(dict(root=str(ROOT), seed=data['seed'], splits=new_splits), ensure_ascii=False, indent=1), encoding='utf-8')
# export fold0 dirs for training
for part in ('train','val'):
    for it in new_splits[0][part]:
        d=out/'cls'/'fold0'/part/it['slug']
        d.mkdir(parents=True, exist_ok=True)
        link=d/pathlib.Path(it['src']).name
        if not link.exists() and not link.is_symlink():
            link.symlink_to(pathlib.Path(it['src']))
print('exported', out/'cls'/'fold0')
for f in range(5):
    pass