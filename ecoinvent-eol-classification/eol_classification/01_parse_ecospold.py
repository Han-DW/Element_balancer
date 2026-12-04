"""Step 1: parse ecospold2 files into a long table, one row per (activity, intermediate exchange).

Usage:
    python 01_parse_ecospold.py --sample 50 [--seed 42]   -> cache/exchanges_sample.parquet
    python 01_parse_ecospold.py                           -> cache/exchanges.parquet (all files)

Read-only on the input files. Output columns are documented in COLUMNS below.
"""
import argparse
import random
from pathlib import Path

import pandas as pd
from lxml import etree

ROOT = Path(__file__).resolve().parent.parent
DATASETS = ROOT / 'datasets'
CACHE = Path(__file__).resolve().parent / 'cache'
NS = {'e': 'http://www.EcoInvent.org/EcoSpold02'}
E = '{http://www.EcoInvent.org/EcoSpold02}'

SPECIAL_TYPES = {'0': 'ordinary transforming', '1': 'market activity', '2': 'IO activity',
                 '3': 'residual activity', '4': 'production mix', '5': 'import activity',
                 '6': 'supply mix', '7': 'export activity', '8': 're-export activity',
                 '9': 'correction activity', '10': 'market group'}
MASS_PROPS = {'dry mass': 'dry_mass', 'wet mass': 'wet_mass', 'water in wet mass': 'water_in_wet_mass'}


def _txt(el, path):
    r = el.find(path, NS)
    return r.text if r is not None else None


def _system_models():
    """System model id -> short name, read from MasterData/SystemModels.xml (no ids hard-coded)."""
    f = ROOT / 'MasterData' / 'SystemModels.xml'
    if not f.exists():
        return {}
    root = etree.parse(str(f)).getroot()
    return {m.get('id'): _txt(m, 'e:shortname') or _txt(m, 'e:name') for m in root.findall('e:systemModel', NS)}


SYSTEM_MODELS = {}


def parse_file(path):
    tree = etree.parse(str(path))
    root = tree.getroot()
    ds = root.find('e:activityDataset', NS)
    if ds is None:
        ds = root.find('e:childActivityDataset', NS)
    act = ds.find('e:activityDescription/e:activity', NS)
    isic = cpc_act = None
    for c in ds.findall('e:activityDescription/e:classification', NS):
        sysname = _txt(c, 'e:classificationSystem') or ''
        if sysname.startswith('ISIC'):
            isic = _txt(c, 'e:classificationValue')
        elif sysname.startswith('CPC'):
            cpc_act = _txt(c, 'e:classificationValue')
    rep = ds.find('e:modellingAndValidation/e:representativeness', NS)
    sm_id = rep.get('systemModelId') if rep is not None else None
    a = {
        'file': path.name,
        'activity_id': act.get('id'),
        'activity_name': _txt(act, 'e:activityName'),
        'special_type_code': act.get('specialActivityType'),
        'special_type': SPECIAL_TYPES.get(act.get('specialActivityType')),
        'dataset_type': act.get('type'),  # 1 = unit process, 2 = system terminated
        'geography': _txt(ds, 'e:activityDescription/e:geography/e:shortname'),
        'isic': isic,
        'system_model': SYSTEM_MODELS.get(sm_id, sm_id),  # e.g. 'Undefined'
    }
    rows = []
    for ex in ds.findall('e:flowData/e:intermediateExchange', NS):
        ig, og = _txt(ex, 'e:inputGroup'), _txt(ex, 'e:outputGroup')
        r = dict(a)
        r.update({
            'exchange_id': ex.get('id'),
            'product_id': ex.get('intermediateExchangeId'),
            'product_name': _txt(ex, 'e:name'),
            'unit': _txt(ex, 'e:unitName'),
            'amount': float(ex.get('amount')),
            'production_volume': float(ex.get('productionVolumeAmount')) if ex.get('productionVolumeAmount') else None,
            'direction': 'input' if ig is not None else 'output',
            'group': int(ig if ig is not None else og),
            'activity_link_id': ex.get('activityLinkId'),
            'cpc': None, 'byproduct_class': None,
        })
        for c in ex.findall('e:classification', NS):
            sysname = _txt(c, 'e:classificationSystem') or ''
            val = _txt(c, 'e:classificationValue')
            if sysname.startswith('CPC'):
                r['cpc'] = val
            elif sysname.startswith('By-product'):
                r['byproduct_class'] = val
        for p in ex.findall('e:property', NS):
            key = MASS_PROPS.get(_txt(p, 'e:name'))
            if key:
                r[key] = float(p.get('amount'))
        rows.append(r)
    return rows


def classify_outputs(df):
    """Flag reference products, by-products and waste outputs (see README for the rule)."""
    out = df['direction'] == 'output'
    df['is_reference'] = out & (df['group'] == 0)
    df['is_waste_output'] = out & (df['amount'] < 0)
    df['is_byproduct'] = out & (df['group'] == 2) & (df['amount'] > 0)
    df['is_treatment'] = df['is_reference'] & (df['amount'] < 0)
    return df


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--sample', type=int, default=0)
    ap.add_argument('--seed', type=int, default=42)
    args = ap.parse_args()
    SYSTEM_MODELS.update(_system_models())
    files = sorted(DATASETS.glob('*.spold'))
    if args.sample:
        files = random.Random(args.seed).sample(files, args.sample)
    rows = []
    for f in files:
        rows.extend(parse_file(f))
    df = classify_outputs(pd.DataFrame(rows))
    CACHE.mkdir(exist_ok=True)
    out = CACHE / ('exchanges_sample.parquet' if args.sample else 'exchanges.parquet')
    df.to_parquet(out, index=False)
    print(f'{len(files)} files -> {len(df)} exchange rows -> {out}')


if __name__ == '__main__':
    main()
