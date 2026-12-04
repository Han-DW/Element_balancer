"""Step 4a: rule-based decision for every (transforming activity, input) pair.

Inputs : cache/pairs_base.parquet (step 2), product_roles.csv (step 3)
Output : cache/pair_decisions_rules.parquet

decision in {embedded, no_EOL, needs_EOL}
  embedded  : reason in {ingredient, component, packaging, adjoining}
  no_EOL    : reason in {destroyed, waste_flow_present, service}
  needs_EOL : reason 'needs_EOL', sub_reason in {capital_good, tool_or_wear_part, used_and_discarded, other}

Thresholds (also in README):
  MASS_TOL        1.05  input mass > output mass * MASS_TOL -> cannot be embedded
  ASSEMBLY_MIN    0.01  capital good counts as built into the output only if it is >= 1 % of the output mass
  INFRA_SHARE     0.01  input in 'unit' with amount < 0.01 per reference unit = infrastructure share
  WASTE_COVER     0.3   material-type waste match needs waste mass >= 0.3 x input mass (when both known)
"""
import re

import numpy as np
import pandas as pd

from config import CACHE, HERE

MASS_TOL, ASSEMBLY_MIN, INFRA_SHARE, WASTE_COVER = 1.05, 0.01, 0.01, 0.3  # ASSEMBLY_MIN: consumables only
DISCRETE = {'component', 'capital_good', 'tool', 'consumable', 'packaging'}
ADJOIN = re.compile(r'install|construction|laying|network|connection|mounting|assembly of|refurbish|building',
                    re.I)


def output_type(r):
    if r.is_treatment:
        return 'treatment'
    if not (r.out_mass_prod > 0):  # output mass from the pickle mu (the has_mass flag disagrees for 188 outputs)
        return 'no_mass_' + ('shell' if r.ref_role in ('capital_good', 'component') else 'service')
    return r.ref_role


def decide(r):
    """Return (decision, reason, sub_reason, confidence, evidence)."""
    role, ot, ratio = r.role, r.output_type, r.mass_ratio
    rel = bool(r.mass_reliable)
    rtxt = f'ratio {ratio:.3g}' if np.isfinite(ratio) else 'ratio n/a'
    over = bool(np.isfinite(ratio) and ratio > MASS_TOL)
    mass_ok = not (over and rel)  # non-kg masses are uncertain: never decide on them, lower confidence instead
    infra = r.unit == 'unit' and r.amount < INFRA_SHARE
    ev = [f'role {role} ({r.role_conf:.2f})', f'output {ot}', rtxt + ('' if rel else ' (non-kg, uncertain)')]
    c_mass = 0.0 if rel else (-0.25 if over else -0.1)
    if over and not rel:
        ev.append('mass test not applied (non-kg masses)')
    if isinstance(r.ref_eol_output, str):
        ev.append(f"product EOL modelled here as '{r.ref_eol_output}'")
    E = lambda *a: '; '.join(ev + list(a))

    # 1. no mass of its own
    if r.has_mass_flag == 0:
        conf = 0.9 if role == 'service' else 0.75
        return 'no_EOL', 'service', '', conf, E('has_mass flag 0: no mass in the mass model')
    if role == 'service':
        return 'no_EOL', 'service', '', 0.7, E('service role but has_mass flag 1')
    if r.has_mass_flag == 1 and not (r.mu > 0):
        ev.append('mu = 0 in the mass model: EOL would carry no mass')
        c_mass -= 0.1
    # 2. the activity already outputs the matching waste / used product
    if r.waste_match_kind == 'strong' or (
            r.waste_match_kind == 'material' and role != 'fuel' and
            (not np.isfinite(r.waste_match_cover) or r.waste_match_cover >= WASTE_COVER)):
        conf = 0.85 if r.waste_match_kind == 'strong' else 0.7
        if np.isfinite(r.waste_match_cover) and r.waste_match_cover < WASTE_COVER:
            conf -= 0.15
        return 'no_EOL', 'waste_flow_present', '', conf, E(f"waste output '{r.waste_match}'"
                                                           f" covers {r.waste_match_cover:.2g} of input mass")
    # 3. shell products without mass: their parts leave as EOL here ("all eol flows included")
    if ot == 'no_mass_shell' and role in ('material', 'component', 'capital_good', 'packaging', 'tool',
                                          'consumable'):
        return 'needs_EOL', 'needs_EOL', 'capital_good' if role != 'material' else 'other', 0.7, \
            E('output is a shell product without mass: its parts cannot be embedded in the mass model')
    # 4. role-specific rules
    if role == 'fuel':
        if ot in ('material', 'fuel') and rel and np.isfinite(ratio) and 0.3 <= ratio <= MASS_TOL:
            return 'no_EOL', 'destroyed', '', 0.6, E('fuel possibly used as feedstock (ingredient); no EOL either way')
        return 'no_EOL', 'destroyed', '', 0.85, E('fuel is burned')
    if role == 'process_chemical':
        if ot in ('material', 'fuel', 'process_chemical', 'component', 'capital_good') and mass_ok and \
                np.isfinite(ratio) and \
                (ratio >= 0.05 or ot in ('component', 'capital_good')):
            return 'embedded', 'ingredient', '', 0.55 + c_mass, E('chemical with substantial mass share: feedstock')
        return 'no_EOL', 'destroyed', '', 0.75, E('process chemical consumed (emissions, reaction, waste water)')
    if role == 'material':
        if ot in ('treatment', 'no_mass_service', 'service'):
            if ADJOIN.search(r.activity_name):
                return 'embedded', 'adjoining', '', 0.6, E('material installed into a structure')
            return 'no_EOL', 'destroyed', '', 0.65, E('material consumed in a service or treatment activity')
        if mass_ok:
            return 'embedded', 'ingredient', '', (0.85 if rel else 0.7) if np.isfinite(ratio) else 0.6, \
                E('material within output mass')
        return 'no_EOL', 'destroyed', '', 0.5, E(f'material heavier than output (> {MASS_TOL}): excess lost')
    if role == 'packaging':
        if ot in DISCRETE | {'material', 'fuel'} and mass_ok:
            return 'embedded', 'packaging', '', 0.8 + c_mass, E('packaging leaves with the product')
        if ot in ('service', 'no_mass_service') and r.ref_unit == 'kg':
            return 'embedded', 'packaging', '', 0.6, E('packaging of the processed material (kg processing service)')
        return 'needs_EOL', 'needs_EOL', 'used_and_discarded', 0.6, E('packaging used where no product leaves')
    if role in ('component', 'capital_good'):
        assembly = ot in ('component', 'capital_good', 'tool', 'consumable')
        if role == 'component' and assembly and mass_ok and not infra:
            return 'embedded', 'component', '', 0.85 + c_mass, E('part assembled into a discrete output')
        if ot in ('service', 'no_mass_service') and ADJOIN.search(r.activity_name) and not infra:
            return 'embedded', 'adjoining', '', 0.6, E('installed into a structure by this activity')
        if role == 'component':
            why = 'infrastructure share' if infra else ('heavier than output' if not mass_ok else
                                                        'component not assembled into this output')
            conf = 0.55 if assembly else 0.6
            return 'needs_EOL', 'needs_EOL', 'used_and_discarded' if not infra else 'capital_good', conf, E(why)
        conf = 0.85 if r.capital_flag == 1 else 0.75
        if assembly and mass_ok and not infra:
            conf = 0.55  # capital good inside another capital good / device: could be built in -> LLM review
            ev.append('possibly built into the output')
        return 'needs_EOL', 'needs_EOL', 'capital_good', conf, E('capital good used, not built into the output')
    if role == 'tool':
        return 'needs_EOL', 'needs_EOL', 'tool_or_wear_part', 0.75, E('tool / wear part')
    if role == 'consumable':
        if ot in DISCRETE and mass_ok and not infra and np.isfinite(ratio) and ratio >= ASSEMBLY_MIN:
            return 'embedded', 'component', '', 0.5, E('consumable-type part assembled into a discrete output')
        return 'needs_EOL', 'needs_EOL', 'used_and_discarded', 0.65, E('consumable replaced and discarded')
    return 'needs_EOL', 'needs_EOL', 'other', 0.3, E('no rule matched')


def main():
    p = pd.read_parquet(CACHE / 'pairs_base.parquet')
    roles = pd.read_csv(HERE / 'product_roles.csv', index_col=0)
    p['role'] = p.product_id.map(roles.role)
    p['role_conf'] = p.product_id.map(roles.confidence)
    p['ref_role'] = p.ref_product_id.map(roles.role)
    p['output_type'] = [output_type(r) for r in p.itertuples()]
    res = [decide(r) for r in p.itertuples()]
    p['decision'], p['reason'], p['sub_reason'], conf, p['evidence'] = zip(*res)
    # combine with role confidence: a doubtful role makes the pair doubtful
    p['confidence'] = np.round(np.minimum(np.array(conf), 0.5 + 0.5 * p.role_conf.fillna(0.5).values), 2)
    p['eol_amount'] = np.where(p.decision == 'needs_EOL', p.amount, 0.0)
    p['eol_mass'] = np.where(p.decision == 'needs_EOL', p.mass, 0.0)
    p.to_parquet(CACHE / 'pair_decisions_rules.parquet', index=False)
    print(len(p), 'pairs')
    print(p.groupby(['decision', 'reason', 'sub_reason']).size().to_string())
    print('confidence < 0.7:', int((p.confidence < 0.7).sum()))
    print(pd.crosstab(p.role, p.decision))


if __name__ == '__main__':
    main()
