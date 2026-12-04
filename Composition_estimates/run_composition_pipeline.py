#!/usr/bin/env python
"""
run_composition_pipeline.py
===========================
Runs the three-phase elemental-composition project through the Claude API:
one request per product per phase, with the project prompt as system prompt.

    Phase 1  blind estimate (web search on)          -> phase1_*.csv
    Phase 2  comparison with ecoinvent (search on)   -> phase2_*.csv
    Phase 3  check against your total masses         -> phase3_*.csv

Every response is saved under <out>/phaseN/raw/ so nothing is lost. Re-running
the same command skips finished products, so you can stop and resume at will.
The CSVs are rebuilt from the raw files at the end of every phase.

Two backends:
    claude-code (default)  runs `claude -p` for each product, using your Claude
                           subscription login. No API key needed; your plan's usage
                           limits apply.
    api                    Claude API with an ANTHROPIC_API_KEY (Message Batches or --sync).

Setup for claude-code (once): install Claude Code, run `claude` once and log in.
Save the project prompt as project_prompt.md and edit CONFIG below.

Pilot:
    python run_composition_pipeline.py --phase all --limit 10 --mass-method "..."
"""
import argparse
import gzip
import json
import os
import pickle
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd

# ============================================================== CONFIG =====
CONFIG = {
    "prompt_file": "project_prompt.md",
    "prep_dir": "composition_prep",                          # output of prepare_composition_files
    "properties_pickle": "master_properties.csv",              # CSV exported in the notebook (or the .gz.pickle)
    "total_mass_csv": "total_mass.csv",                      # your reconciled masses (Phase 3)
    "total_mass_key": "product_id",                          # column in total_mass_csv holding the product id
    "total_mass_value_col": "Mass",                          # column in total_mass_csv holding the mass per reference unit
    "skip_zero_mass": True,                                  # total mass 0 = service: skip Phases 2 and 3
    "mass_method": "Total mass per reference unit, includes water and packaging, services get 0, reconciled with mass balance over all activities in the database.",
                                                             # REQUIRED for phase 3: how you computed the totals
    "out_dir": "composition_results",
    "backend": "claude-code",                                # "claude-code" (subscription) or "api" (API key)
    "model": "claude-sonnet-5-5",
    "max_turns": 30,                                         # claude-code: max agent turns per call
    "group_size": 6,                                         # claude-code: products per call in phases 1 and 3
    "group_size_phase2": 2,                                  # claude-code: products per call in phase 2 (long inputs)
    "auto_out_of_scope_units": "kWh;MJ;kW;metric ton*km;person*km;vehicle-km;m2*year;m3*year;"
                              "hour;guest night;kg*day;ha", # ';'-separated: marked OUT_OF_SCOPE without a call
                                                             # ("km" is NOT here: pipelines, lines, roads have mass)
    "auto_scope_exceptions": "trellis system;green manure",  # ';'-separated name fragments never auto-skipped
    "cli_timeout_s": 1800,                                   # claude-code: give up on one product after this
    "stop_after_errors": 3,                                  # claude-code: N failed calls in a row = usage limit
    "wait_on_limit": True,                                   # claude-code: wait for the limit to reset and continue
    "wait_minutes": 30,                                      # retry interval when no reset time can be read
    "max_wait_hours": 168,                                   # give up after waiting this long in total
    "max_call_retries": 3,                                   # retries for a call that fails for other reasons
    "max_tokens": 16000,
    "web_search_max_uses": 5,                                # cap on searches per request
    "extract_char_budget": 40_000,                           # ecoinvent text per product in Phase 2 (~10k tokens)
    "phase2_firewall": False,                                # PLANNED FOR REVIEW: --firewall = Phase 2 sees only stated
                                                             # compositions + names (no amounts). Off until then.
    "batch_chunk": 500,                                      # requests per submitted Message Batch
    "max_rounds": 4,                                         # continuations for pause_turn / long tool loops
}

TABLES = {
    1: {
        "phase1_elements": ["product_id", "element", "kg_per_kg_min", "kg_per_kg_best", "kg_per_kg_max",
                            "confidence", "route", "source_ids", "recall_suspected", "notes"],
        "phase1_summary": ["product_id", "scope_status", "route", "water_content_kg_per_kg_wet",
                           "overall_confidence", "sum_best_kg", "intermediate_breakdown", "key_assumptions"],
        "phase1_search_log": ["product_id", "query", "date", "result", "source_id", "url",
                              "value_extracted", "basis"],
    },
    2: {
        "phase2_context": ["product_id", "physical_scope", "context_from_names", "scope_changed", "notes"],
        "phase2_comparison": ["product_id", "element", "phase1_best", "context_estimate", "ecoinvent_value",
                              "ecoinvent_label", "ecoinvent_basis_original", "conversion_applied", "agreement",
                              "decision", "final_min", "final_best", "final_max", "final_confidence",
                              "independent_source_ids", "independent_of_ecoinvent", "reason"],
        "phase2_summary": ["product_id", "n_elements", "n_agree", "n_ecoinvent_silent", "n_keep_phase1",
                           "n_keep_ecoinvent", "n_revised_evidence", "n_unresolved", "scope_changed",
                           "basis_issues_found", "notes"],
        "phase2_search_log": ["product_id", "query", "date", "result", "source_id", "url",
                              "value_extracted", "basis"],
    },
    3: {
        "phase3_mass_check": ["product_id", "unit", "total_mass_kg_per_unit", "composition_implied_mass_kg_per_unit",
                              "plausible_total_mass_kg_per_unit", "mass_choice", "mass_choice_confidence",
                              "mass_choice_reason", "composition_sum_kg_per_kg", "within_tolerance", "action",
                              "elements_affected", "flags", "explanation"],
        "phase3_elements_per_unit": ["product_id", "element", "kg_per_kg_final", "kg_per_reference_unit",
                                     "confidence"],
        "phase3_revisions": ["product_id", "element", "old_best", "new_best", "method", "reason"],
    },
    4: {   # --phase mass: mass per reference unit for products missing from the total-mass file
        "mass_estimates": ["product_id", "unit", "mass_kg_per_unit_min", "mass_kg_per_unit_best",
                           "mass_kg_per_unit_max", "confidence", "basis", "source_ids", "notes"],
        "mass_search_log": ["product_id", "query", "date", "result", "source_id", "url",
                            "value_extracted", "basis"],
    },
}

MASS_INSTRUCTIONS = """
## PHASE 4 - Mass per reference unit (products missing from my reconciled masses)
This phase is not in the project instructions above; follow this section. For each product, estimate
the total mass of ONE reference unit (e.g. kg per unit, per m3, per m2, per km, per l), defined like
my reconciled masses: {mass_method}
Use, in this order:
1. The ecoinvent extract: the sum of material inputs per reference unit, removing inputs that do not
   end up in the product (energy, fuels, auxiliaries consumed, losses to waste and emissions), and
   stated properties (density, wet/dry mass). Remember that exchanges cover ALL outputs of the activity.
2. Web sources (datasheets, densities, unit weights), following the search rule.
3. Engineering judgement.
For m3, m2, l products: mass = density (or areal mass) x 1 reference unit as delivered.
For a product without physical mass, give 0 and say why. Give min/best/max, a grade with the A-D
rubric, and basis = INPUT_SUM, DENSITY, DATASHEET, ANALOGY or JUDGEMENT. Explain in notes.
Do not change the element composition in this phase.
"""

PHASE2_FIREWALL = """
## PHASE 2 - Comparison with ecoinvent's stated compositions (qualitative firewall)
This section replaces any other Phase 2 instructions.

### What you may use from ecoinvent
- QUANTITATIVE: only composition data that ecoinvent states for THIS product: its properties (element
  contents, carbon content, water content, dry or wet mass and similar) and explicit composition
  statements about this product in the documentation. Label them STATED_PROPERTY or STATED_COMMENT.
- QUALITATIVE ONLY: the names of the inputs and other outputs of the supplying activities, and the
  documentation text, to understand what the product physically is and what one unit includes (for
  example: a pipeline includes its sand bedding; a conveyor belt includes its steel frame). You receive
  no input amounts. Do not use any amount, ratio, mass or other number from the documentation unless it
  is a composition statement about this product.
- NEVER: element or mass balances over inputs; arguments of the form "no X-bearing input is listed, so X
  is absent or low"; proportions taken from the inventory; the properties of inputs. The absence of an
  element from the input names or the documentation says nothing about the product.

### Step 1 - Context
From the qualitative information, describe what one unit of the product physically comprises (its
components and materials, and what is included or excluded). Record it in phase2_context. If this
differs from what you assumed in Phase 1, revise the estimate into a context estimate. Its proportions
and compositions must come from independent knowledge or sources (search as in Phase 1), never from
ecoinvent amounts. context_estimate = phase1_best when nothing changed.

### Step 2 - Decision tree, per element
1. Does ecoinvent state a composition value for this element (STATED_PROPERTY or STATED_COMMENT)?
   No -> ECOINVENT_SILENT. final = context estimate. Never remove or reduce an element because
   ecoinvent says nothing about it.
2. Convert both to kg element per kg wet product as delivered, and record the conversion. Do they agree?
   Agreement: the ecoinvent value lies within the context estimate's min-max range, or differs by at
   most 10% relative or 0.001 kg/kg absolute.
   Yes -> AGREE. final = context estimate.
3. They disagree. Look for evidence independent of ecoinvent (standards, datasheets, safety data
   sheets, measured analyses, peer-reviewed data). A source is NOT independent if it cites ecoinvent,
   uses ecoinvent background data, or is an EPD or LCA database built on it. Record
   independent_of_ecoinvent as Y, N or unknown, and the sources in independent_source_ids.
   - Independent evidence supports the context estimate -> KEEP_PHASE1. final = context estimate.
     (This marks a potential ecoinvent error.)
   - Independent evidence supports ecoinvent -> KEEP_ECOINVENT. final = ecoinvent value.
   - Independent evidence gives a value that differs from both -> REVISED_EVIDENCE. final = that value.
   - No independent evidence -> UNRESOLVED. final = context estimate; the ecoinvent value is recorded.
4. An element that ecoinvent states but your estimate lacks goes through the same tree, with a context
   estimate of 0.
Set agreement to Y, N or "no ecoinvent value". Agreement with ecoinvent does not by itself raise a
grade. The final grade is that of the evidence behind the final value.
"""

PHASE3_RULES = """
### Phase 3 - resolving conflicts (these rules replace any other conflict handling in Phase 3)
Resolve every conflict yourself. Nothing is left for manual resolution: where you are unsure, choose the
more plausible option and say how confident you are.

A. Element sum (per kg). If the elements do not sum to 1.000 +/- 0.01 kg/kg:
   - revise one element only when a clear error (unit, basis, typo) or evidence points to it
     (action revise_element);
   - otherwise rescale proportionally the grade C and D elements (action rescale); grade A and B elements
     are not changed to absorb weaker values. If every element is grade A or B, rescale all of them.
   - Never remove an element. Afterwards the per-kg composition sums to 1. If nothing needed changing,
     action = none.

B. Total mass per reference unit. "total_mass_kg_per_unit" is my mass (as received). Put in
   composition_implied_mass_kg_per_unit the mass of one reference unit implied by the composition estimate
   and its assumptions (the unit mass or density assumed in Phase 1 or in the documentation; for products
   measured in kg this is normally 1 kg per kg, plus packaging or water only if the estimate includes them).
   Leave it empty if the estimate implies no unit mass.
   - Products measured in a mass unit (kg, t, g): the reference unit IS that mass of product. Never
     replace the total with the mass of one item, piece or connector. Keep my total (normally 1 kg per
     kg, more if it includes packaging or water); mass_choice = USER_TOTAL, unless my total is 0 or
     clearly a typo, then use 1 kg per kg (OTHER_EVIDENCE).
   - Services: if the product is a service (processing, transport, spreading, treatment, operation of
     equipment) rather than a physical good, its total is 0, whatever material it handles: set
     plausible_total_mass_kg_per_unit = 0, mass_choice = OTHER_EVIDENCE, flag SERVICE_NO_MASS, and say so.
     A near-zero total of mine for such a product means the same thing.
   - If the two agree within 10%, or there is no implied mass: mass_choice = USER_TOTAL.
   - If they disagree, decide which is more plausible for one reference unit, whoever produced it, using
     the nature of the product, its unit, typical densities and unit weights, and at most two targeted
     web searches if needed:
       USER_TOTAL           my total is the more plausible;
       COMPOSITION_IMPLIED  the mass implied by the composition estimate is the more plausible;
       OTHER_EVIDENCE       both are implausible; use the best-supported value and cite it.
     Give mass_choice_confidence (A-D, the rubric) and mass_choice_reason. Add the flag MY_TOTAL_SUSPECT
     whenever my total is not chosen.
   - plausible_total_mass_kg_per_unit = the chosen total. In phase3_elements_per_unit,
     kg_per_reference_unit = final kg/kg x plausible total, so the element masses per unit add up to the
     plausible total.
   - The total mass never changes the per-kg fractions: it only sets the total they are scaled to.
"""

PHASE3_FIREWALL = """
- Phase 2 decisions stand: do not move a value towards ecoinvent unless Phase 2 recorded independent
  evidence for it.
"""


def phase_system_text(system_text, phase, cfg):
    """The instructions sent for one phase. With the firewall, the project prompt's own Phase 2 section
    is replaced, so no older rule (e.g. inferring from inputs) can still apply."""
    text = system_text
    if phase == 2 and cfg.get("phase2_firewall"):
        m = re.search(r"^##\s*PHASE\s*2\b.*?(?=^##\s*PHASE\s*3\b|\Z)", text, flags=re.M | re.S | re.I)
        if m:
            text = text[:m.start()] + PHASE2_FIREWALL.strip() + "\n\n" + text[m.end():]
        else:
            text = text + "\n" + PHASE2_FIREWALL
    if phase == 3:
        text = text + "\n" + PHASE3_RULES + (PHASE3_FIREWALL if cfg.get("phase2_firewall") else "")
    if phase == 4:
        text = text + "\n" + MASS_INSTRUCTIONS.format(mass_method=cfg["mass_method"])
    return text


PHASE_NAMES = {"1": [1], "2": [2], "3": [3], "mass": [4], "all": [1, 2, 3]}

API_ADDENDUM = """
## API mode (overrides the chat, file and batch instructions above)
This request covers the product(s) listed in the input, in Phase {phase}. Treat each product
separately and copy each product_id exactly into its rows. There is no project, no uploaded file
and no later turn: you cannot ask me questions, so where the instructions say "ask", state your
assumption in the notes and proceed. Do all searching you need now.

Search rule: products you can grade A (stoichiometry, or a standard you know well) need no search.
Every other product needs at least one targeted search for that specific product (up to 3), and a
web fetch of the most promising page, before you finalise it. Grade B requires a source opened in
this run. A product may end at grade C or D only after such a search; record it in the search log,
including when it found nothing. Search for the specific product first, not the generic category.
Products in one request may share a search only when the same evidence genuinely applies to each.

Individual assessment: products in one request are often similar but are not the same. Assess
each one on its own (moisture, purity, grade, additives, ash). Give two products identical values
only if you have reason to think they are identical, and say so in their notes.
Completeness check before answering: for organics and biomass consider C, H, O, N, S and the ash
elements (Ca, K, Mg, P, Si, Na, Cl, Fe, Al); for minerals, chemicals and inorganic materials, every
element of the main compounds plus typical impurities; for metals and alloys, the base metal plus
alloying and tramp elements. Report each element at or above the threshold, even when uncertain
(with a wide range and grade D), rather than leaving it out.

Finish with ONE JSON object (no Markdown fences, nothing after it) with exactly these keys,
each a list of row objects with exactly these fields:
{schema}
Use numbers for numeric fields and "" for unknown text. Every row includes product_id.
Your actual web searches are also logged automatically from the API; still fill the search log
table, including searches that found nothing.
"""

PL_FIELDS = ["product_id", "product_name", "unit", "unit_is_mass", "cpc", "status",
             "n_supplying_activities", "geographies", "example_producers", "example_users",
             "waste_flow_hint"]
ID_COLS = ["productId", "productName", "unitName", "unitId", "cpc"]


# ============================================================ helpers ======
def safe_id(pid):
    return re.sub(r"[^A-Za-z0-9_-]", "_", str(pid))[:60]


def raw_path(out_dir, phase, pid):
    return os.path.join(out_dir, f"phase{phase}", "raw", safe_id(pid) + ".json")


from contextlib import contextmanager


@contextmanager
def atomic_open(path):
    """Write to a temporary file and move it into place, so a crash never leaves half a file."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        yield f
    os.replace(tmp, path)


def read_json_safe(path):
    """Read a result file; a damaged one (e.g. from a crash) is set aside and treated as missing."""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        bad = path + ".corrupt"
        try:
            os.replace(path, bad)
        except OSError:
            pass
        print(f"  damaged result file set aside ({e.msg if hasattr(e, 'msg') else e}): {os.path.basename(path)} -> .corrupt; it will be redone")
        return None


def load_raw(out_dir, phase, pid):
    p = raw_path(out_dir, phase, pid)
    if os.path.exists(p):
        return read_json_safe(p)
    return None


def is_done(out_dir, phase, pid):
    r = load_raw(out_dir, phase, pid)
    return bool(r and r.get("parsed"))


def extract_json(text, keys):
    """Last JSON object in the text that contains at least one expected key."""
    dec, best = json.JSONDecoder(), None
    for m in re.finditer(r"\{", text):
        try:
            obj, _ = dec.raw_decode(text[m.start():])
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and any(k in obj for k in keys):
            best = obj
    return best


def final_text(content):
    return "".join(b.get("text", "") for b in content if b.get("type") == "text")


def to_csv_text(df, cols=None, max_cell=400):
    if df is None or len(df) == 0:
        return "(none)\n"
    d = df[cols] if cols else df
    d = d.astype(str).apply(lambda s: s.str.slice(0, max_cell))
    return d.to_csv(index=False)


# ===================================================== master properties ===
def load_master_properties(path):
    """Master-data properties, from a CSV exported in the notebook or from the ecospold2matrix pickle."""
    if path.lower().endswith(".csv"):
        mp = pd.read_csv(path, dtype=str, keep_default_na=False)
        print(f"  master properties: {len(mp)} values, {mp['property_name'].nunique()} distinct properties")
        return mp
    opener = gzip.open if path.endswith(".gz.pickle") else open
    try:
        with opener(path, "rb") as f:
            obj = pickle.load(f)
    except ModuleNotFoundError as e:
        sys.exit(f"Cannot unpickle {path} with pandas {pd.__version__} ({e}). The pickle was written "
                 "with another pandas version. Export master_properties.csv from your notebook and use it.")
    frames = []
    for key, df in (obj.items() if isinstance(obj, dict) else [("root", obj)]):
        if not isinstance(df, pd.DataFrame) or "productId" not in df.columns:
            continue
        pcols = [c for c in df.columns if c not in ID_COLS]
        print(f"  properties pickle['{key}']: {len(pcols)} property columns")
        if not pcols:
            continue
        idc = [c for c in ["productId", "productName", "unitName"] if c in df.columns]
        long = df[idc + pcols].melt(id_vars=idc, var_name="col", value_name="amount")
        long = long[long["amount"].notna() & (long["amount"].astype(str).str.strip() != "")]
        parts = long["col"].astype(str).str.rsplit(" [", n=1, expand=True)
        long["property_name"] = parts[0]
        long["property_unit"] = parts[1].str.rstrip("]") if parts.shape[1] > 1 else ""
        frames.append(long.drop(columns="col"))
    if not frames:
        raise ValueError(f"No product table with property columns found in {path}")
    mp = pd.concat(frames).drop_duplicates()
    mp = mp.rename(columns={"productId": "product_id", "productName": "product_name",
                            "unitName": "product_unit"})
    mp["source"] = "MASTER_DATA"
    n = mp["property_name"].nunique()
    print(f"  master properties: {len(mp)} values, {n} distinct properties")
    if n <= 6:
        print("  WARNING: very few distinct properties. Check that this is the right pickle. "
              "Dataset-level properties from the spold files are included anyway.")
    return mp


# ========================================================= extracts ========
class Extracts:
    """Builds the per-product ecoinvent text for Phase 2 within a character budget."""

    def __init__(self, full, master):
        ex, pr = full["exchanges"], full["exchange_properties"]
        self.ds = full["datasets"].set_index("dataset_file")
        self.ex, self.pr = ex, pr
        self.ex_by_ds = ex.groupby("dataset_file").indices
        self.pr_by_ds = pr.groupby("dataset_file").indices
        inter = ex["exchange_type"] == "intermediate"
        out = ex[inter & (ex["direction"] == "output")]
        self.suppliers = out.groupby("flow_id")["dataset_file"].apply(lambda s: list(dict.fromkeys(s))).to_dict()
        self.inn = ex[inter & (ex["direction"] == "input")]
        self.inn_by_flow = self.inn.groupby("flow_id").indices
        self.inpr = pr[(pr["exchange_type"] == "intermediate") & (pr["direction"] == "input")]
        self.inpr_by_flow = self.inpr.groupby("flow_id").indices
        self.master = master
        self.master_by_pid = master.groupby("product_id").indices

    NON_COMPOSITION = re.compile(r"price|heating value|energy|calorific|cost", re.I)

    def build_firewall(self, pid, budget):
        """Phase 2 extract behind the firewall: stated composition properties of this product, plus
        names and documentation for context. No amounts, no input properties, no elementary flows."""
        parts, used, omitted = [], 0, []

        def add(text):
            nonlocal used
            if used + len(text) > budget:
                return False
            parts.append(text)
            used += len(text)
            return True

        keep = lambda df: df[~df["property_name"].astype(str).str.contains(self.NON_COMPOSITION)] if df is not None else None
        m = self.master.iloc[self.master_by_pid[pid]] if pid in self.master_by_pid else None
        add("### COMPOSITION PROPERTIES STATED FOR THIS PRODUCT (ecoinvent master data)\n"
            + to_csv_text(keep(m), ["property_name", "amount", "property_unit"]) + "\n")

        dsets = list(self.suppliers.get(pid, []))
        dsets.sort(key=lambda d: (str(self.ds.at[d, "special_activity_type"]) != "0", d))
        if dsets:
            own = []
            for d in dsets:
                idx = self.pr_by_ds.get(d)
                if idx is None:
                    continue
                p = self.pr.iloc[idx]
                p = p[(p["flow_id"] == pid) & (p["direction"] == "output")]
                if len(p):
                    own.append(p.assign(activity_name=self.ds.at[d, "activity_name"], geography=self.ds.at[d, "geography"]))
            own = keep(pd.concat(own)) if own else None
            add(f"### COMPOSITION PROPERTIES OF THIS PRODUCT IN ITS {len(dsets)} SUPPLYING DATASETS\n"
                + to_csv_text(own, ["activity_name", "geography", "property_name", "amount", "property_unit",
                                    "comment"]) + "\n")
            for d in dsets:
                meta = self.ds.loc[d]
                txt = (f"### CONTEXT ONLY - DATASET: {meta['activity_name']} | {meta['geography']} | "
                       f"specialActivityType={meta['special_activity_type']}\n")
                for c in ["general_comment", "included_activities_start", "included_activities_end", "technology_comment"]:
                    if str(meta[c]).strip():
                        txt += f"{c}: {str(meta[c])[:2500]}\n"
                exs = self.ex.iloc[self.ex_by_ds[d]]
                inter = exs[exs["exchange_type"] == "intermediate"]
                ins = sorted(set(inter.loc[inter["direction"] == "input", "flow_name"].astype(str)))
                outs = sorted(set(inter.loc[(inter["direction"] == "output") & (inter["flow_id"] != pid), "flow_name"].astype(str)))
                txt += "Input names (no amounts): " + ("; ".join(ins) or "none") + "\n"
                txt += "Other output names (no amounts): " + ("; ".join(outs) or "none") + "\n\n"
                if not add(txt):
                    omitted.append(d)
        else:
            idx = self.inn_by_flow.get(pid)
            cons = self.inn.iloc[idx] if idx is not None else None
            names = sorted(set(cons["dataset_file"].map(self.ds["activity_name"]).astype(str))) if cons is not None else []
            add("### NO SUPPLYING DATASET. CONTEXT ONLY - activities that consume this product (names only):\n"
                + ("; ".join(names) or "none") + "\n\n")
            idx = self.inpr_by_flow.get(pid)
            add("### COMPOSITION PROPERTIES STATED FOR THIS PRODUCT WHERE IT IS CONSUMED\n"
                + to_csv_text(keep(self.inpr.iloc[idx]) if idx is not None else None,
                              ["property_name", "amount", "property_unit", "comment"]) + "\n")
        if omitted:
            parts.append(f"[TRUNCATED: context of {len(omitted)} of {len(dsets)} supplying datasets omitted for length.]\n")
        return "".join(parts)

    def build(self, pid, budget):
        parts, used, omitted = [], 0, []

        def add(text):
            nonlocal used
            if used + len(text) > budget:
                return False
            parts.append(text)
            used += len(text)
            return True

        m = self.master.iloc[self.master_by_pid[pid]] if pid in self.master_by_pid else None
        add("### MASTER-DATA PROPERTIES (product level, source: IntermediateExchanges master data)\n"
            + to_csv_text(m, ["property_name", "amount", "property_unit"]) + "\n")

        dsets = self.suppliers.get(pid, [])
        # transforming activities first, then markets and the rest
        dsets.sort(key=lambda d: (str(self.ds.at[d, "special_activity_type"]) != "0", d))

        if dsets:
            own = []
            for d in dsets:
                idx = self.pr_by_ds.get(d)
                if idx is None:
                    continue
                p = self.pr.iloc[idx]
                p = p[(p["flow_id"] == pid) & (p["direction"] == "output")]
                if len(p):
                    own.append(p.assign(activity_name=self.ds.at[d, "activity_name"],
                                        geography=self.ds.at[d, "geography"]))
            own = pd.concat(own) if own else None
            add(f"### PROPERTIES OF THIS PRODUCT IN ITS {len(dsets)} SUPPLYING DATASETS (dataset level)\n"
                + to_csv_text(own, ["activity_name", "geography", "property_name", "amount", "property_unit",
                                    "is_defining_value", "mathematical_relation", "comment"]) + "\n")

            for d in dsets:
                meta = self.ds.loc[d]
                head = (f"### DATASET: {meta['activity_name']} | {meta['geography']} | "
                        f"specialActivityType={meta['special_activity_type']} | ISIC={meta['isic']}\n")
                for c in ["general_comment", "included_activities_start", "included_activities_end",
                          "technology_comment", "allocation_comment"]:
                    if str(meta[c]).strip():
                        head += f"{c}: {str(meta[c])[:3000]}\n"
                exs = self.ex.iloc[self.ex_by_ds[d]]
                body = "Exchanges (ALL inputs/outputs of the activity, not normalised to this product):\n" + \
                    to_csv_text(exs, ["exchange_type", "direction", "group", "flow_name", "amount", "unit",
                                      "compartment", "subcompartment", "comment"], max_cell=200)
                idx = self.pr_by_ds.get(d)
                if idx is not None:
                    p = self.pr.iloc[idx]
                    p = p[~((p["flow_id"] == pid) & (p["direction"] == "output"))]
                    p = p[~p["property_name"].isin(["price"])]
                    body += "Properties of the other exchanges:\n" + to_csv_text(
                        p, ["direction", "flow_name", "property_name", "amount", "property_unit"], max_cell=120)
                if not add(head + body + "\n"):
                    omitted.append(d)
        else:
            idx = self.inn_by_flow.get(pid)
            cons = self.inn.iloc[idx] if idx is not None else None
            if cons is not None:
                cons = cons.assign(activity_name=cons["dataset_file"].map(self.ds["activity_name"]),
                                   geography=cons["dataset_file"].map(self.ds["geography"]))
            add("### NO SUPPLYING DATASET. Rows where this product is consumed:\n"
                + to_csv_text(cons, ["activity_name", "geography", "amount", "unit", "comment"]) + "\n")
            idx = self.inpr_by_flow.get(pid)
            add("### Properties attached to those consumption rows:\n"
                + to_csv_text(self.inpr.iloc[idx] if idx is not None else None,
                              ["property_name", "amount", "property_unit", "comment"]) + "\n")

        if omitted:
            parts.append(f"[TRUNCATED: {len(omitted)} of {len(dsets)} supplying datasets omitted for length; "
                         "their properties for this product are in the table above.]\n")
        return "".join(parts)


# ===================================================== message builders ====
def phase1_msg(row):
    return ("PHASE 1. Estimate the elemental composition of this product.\n\nProduct (from product_list.csv):\n"
            + json.dumps({k: (None if pd.isna(v) else v) for k, v in row.items() if k in PL_FIELDS},
                         ensure_ascii=False, indent=1, default=str))


def phase2_msg(pid, p1, extract, firewall=True):
    title = ("## ecoinvent extract (firewall: stated composition properties of this product, and names and "
             "documentation for context only; no amounts)\n") if firewall else "## ecoinvent extract for this product\n"
    return ("PHASE 2. Compare your Phase 1 estimate with ecoinvent's stated compositions.\n\n"
            "## Phase 1 results for this product\n" + json.dumps(p1, ensure_ascii=False, default=str)
            + "\n\n" + title + extract)


def phase3_msg(pid, p2, mass_rows, method, p1_summary=None):
    return ("PHASE 3. Check the composition against the total mass and resolve every conflict.\n\n"
            f"## How I calculated the total masses\n{method}\n\n"
            "## Phase 1 summary for this product (assumptions, including any assumed unit mass)\n"
            + json.dumps(p1_summary or [], ensure_ascii=False, default=str)
            + "\n\n## Phase 2 final results for this product\n" + json.dumps(p2, ensure_ascii=False, default=str)
            + "\n\n## My total mass data for this product (mass_note says where the mass comes from)\n"
            + to_csv_text(mass_rows))


# ========================================================= API calls =======
def make_params(cfg, system_text, phase, messages, search):
    schema = "\n".join(f'"{k}": [{{{", ".join(v)}}}]' for k, v in TABLES[phase].items())
    params = {
        "model": cfg["model"], "max_tokens": cfg["max_tokens"],
        "system": [{"type": "text", "text": phase_system_text(system_text, phase, cfg),
                    "cache_control": {"type": "ephemeral"}},
                   {"type": "text", "text": API_ADDENDUM.format(phase=phase, schema=schema)}],
        "messages": messages,
    }
    if search:
        params["tools"] = [{"type": "web_search_20250305", "name": "web_search",
                            "max_uses": cfg["web_search_max_uses"]}]
    return params


def run_sync(client, reqs, concurrency):
    def one(item):
        cid, params = item
        try:
            return cid, ("ok", client.messages.create(**params).model_dump(exclude_none=True))
        except Exception as e:
            return cid, ("error", repr(e))
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        return dict(pool.map(one, reqs.items()))


def run_batches(client, reqs, chunk):
    ids, out = [], {}
    items = list(reqs.items())
    for i in range(0, len(items), chunk):
        b = client.messages.batches.create(
            requests=[{"custom_id": cid, "params": p} for cid, p in items[i:i + chunk]])
        ids.append(b.id)
        print(f"  submitted batch {b.id} ({len(items[i:i + chunk])} requests)")
    t0 = time.time()
    while True:
        st = [client.messages.batches.retrieve(i) for i in ids]
        done = sum(s.processing_status == "ended" for s in st)
        counts = {k: sum(getattr(s.request_counts, k) for s in st)
                  for k in ["processing", "succeeded", "errored", "canceled", "expired"]}
        print(f"  [{(time.time() - t0) / 60:.0f} min] batches ended {done}/{len(ids)} | {counts}", flush=True)
        if done == len(ids):
            break
        time.sleep(60)
    for i in ids:
        for r in client.messages.batches.results(i):
            if r.result.type == "succeeded":
                out[r.custom_id] = ("ok", r.result.message.model_dump(exclude_none=True))
            else:
                out[r.custom_id] = ("error", r.result.type + ": " + str(getattr(r.result, "error", "")))
    return out


# ===================================================== Claude Code (CLI) ===
def find_claude():
    exe = shutil.which("claude")
    if not exe:
        sys.exit("The 'claude' command was not found. Install Claude Code, open a NEW terminal, "
                 "check with 'claude --version', and log in once by running 'claude'.")
    return exe


def run_claude_code(exe, cfg, system_file, message, workdir):
    """One `claude -p` run. Returns (status, content_blocks, meta, error_text)."""
    cmd = [exe, "-p", "Carry out the task in the input below, following the appended system instructions. "
                      "Use only web search and web fetch; there are no local files to use.",
           "--output-format", "stream-json", "--verbose",
           "--append-system-prompt-file", system_file,
           "--allowedTools", "WebSearch,WebFetch",
           "--disallowedTools", "Bash,PowerShell,Read,Edit,Write,Glob,Grep,NotebookEdit,Task",
           "--max-turns", str(cfg["max_turns"]),
           "--model", cfg["model"]]
    try:
        p = subprocess.run(cmd, input=message, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", cwd=workdir, timeout=cfg["cli_timeout_s"])
    except subprocess.TimeoutExpired:
        return "error", [], {}, f"timeout after {cfg['cli_timeout_s']} s"
    content, result, meta = [], "", {}
    for line in p.stdout.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "assistant":
            for b in (ev.get("message") or {}).get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    content.append({"type": "cli_tool_use", "name": b.get("name"), "input": b.get("input")})
        elif ev.get("type") == "result":
            result = ev.get("result") or ""
            meta = {k: ev.get(k) for k in ("subtype", "is_error", "num_turns", "total_cost_usd", "usage")}
    content.append({"type": "text", "text": result})
    if not result or meta.get("is_error"):
        err = (result or "") + " | " + (p.stderr or "")[-1500:]
        return "error", content, meta, err.strip(" |") or f"exit code {p.returncode}, no output"
    return "ok", content, meta, None


MAIN_TABLE = {1: "phase1_summary", 2: "phase2_summary", 3: "phase3_mass_check", 4: "mass_estimates"}


def parse_reset_time(text):
    """Seconds until the usage limit resets, if the error text says so; else None."""
    if not text:
        return None
    now = time.time()
    m = re.search(r"\|(\d{10})\b", text)                  # "...limit reached|1712345678"
    if m and 0 < int(m.group(1)) - now < 8 * 24 * 3600:
        return int(m.group(1)) - now
    m = re.search(r"resets?\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", text, re.I)
    if m:
        h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
        h = h % 12 + (12 if ap == "pm" else 0) if ap else h
        if h < 24 and mi < 60:
            t = time.localtime(now)
            target = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, h, mi, 0, 0, 0, -1))
            if target <= now:
                target += 24 * 3600
            return target - now
    return None


def sleep_until(seconds, reason):
    resume = time.strftime("%a %H:%M", time.localtime(time.time() + seconds))
    print(f"\n{reason} Waiting until about {resume} ({seconds / 60:.0f} min). "
          "You can stop with Ctrl+C and re-run the same command later.", flush=True)
    end = time.time() + seconds
    while time.time() < end:
        time.sleep(min(600, max(1, end - time.time())))
        left = end - time.time()
        if left > 60:
            print(f"  ...{left / 60:.0f} min left", flush=True)


MAIN_TABLE = {1: "phase1_summary", 2: "phase2_summary", 3: "phase3_mass_check", 4: "mass_estimates"}


def run_phase_cli(cfg, args, phase, jobs, system_text):
    """jobs: {product_id: message}. Groups of products per `claude -p` call; waits out usage limits."""
    exe = find_claude()
    keys = list(TABLES[phase])
    schema = "\n".join(f'"{k}": [{{{", ".join(v)}}}]' for k, v in TABLES[phase].items())
    os.makedirs(cfg["out_dir"], exist_ok=True)
    system_file = os.path.abspath(os.path.join(cfg["out_dir"], f"_system_phase{phase}.md"))
    with open(system_file, "w", encoding="utf-8") as f:
        f.write(phase_system_text(system_text, phase, cfg) + "\n" + API_ADDENDUM.format(phase=phase, schema=schema))
    workdir = tempfile.mkdtemp(prefix="cc_composition_")   # empty folder: no project files, no CLAUDE.md
    gsize = max(1, cfg["group_size_phase2"] if phase in (2, 4) else cfg["group_size"])
    gdir = os.path.join(cfg["out_dir"], f"phase{phase}", "groups")
    os.makedirs(gdir, exist_ok=True)

    def group_message(g):
        head = (f"PHASE {phase}. This request contains {len(g)} product(s). Process each one separately, "
                "then return ONE JSON object with the rows for all of them.\n\n")
        return head + "\n\n".join(f"=== PRODUCT {i + 1} of {len(g)} | product_id: {pid} ===\n{jobs[pid]}"
                                   for i, pid in enumerate(g))

    def save_group(g, status, content, meta, err):
        parsed = extract_json(final_text(content), keys) if status == "ok" else None
        gid = f"{int(time.time() * 1000)}_{safe_id(g[0])}"
        with atomic_open(os.path.join(gdir, gid + ".json")) as f:
            json.dump({"group_id": gid, "product_ids": g, "phase": phase, "model": cfg["model"], "error": err,
                       "meta": meta, "parsed": parsed, "content": content, "user_message": group_message(g)},
                      f, ensure_ascii=False, default=str)
        n_ok = 0
        for pid in g:
            if is_done(cfg["out_dir"], phase, pid):        # never overwrite an earlier success
                n_ok += 1
                continue
            mine = None
            if parsed:
                mine = {k: [r for r in (parsed.get(k) or []) if isinstance(r, dict)
                            and str(r.get("product_id", "")).strip() == pid] for k in keys}
                if len(g) == 1 and not mine[MAIN_TABLE[phase]]:   # single product: trust all rows
                    mine = {k: [r for r in (parsed.get(k) or []) if isinstance(r, dict)] for k in keys}
                if not mine[MAIN_TABLE[phase]]:
                    mine = None
            p = raw_path(cfg["out_dir"], phase, pid)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with atomic_open(p) as f:
                json.dump({"product_id": pid, "phase": phase, "model": cfg["model"], "backend": "claude-code",
                           "group_id": gid, "stop_reason": meta.get("subtype"),
                           "error": err if not mine else None, "parsed": mine, "usage": [], "content": [],
                           "user_message": jobs[pid]}, f, ensure_ascii=False, default=str)
            n_ok += bool(mine)
        return n_ok

    todo = [p for p in jobs if not is_done(cfg["out_dir"], phase, p)]
    n_groups = -(-len(todo) // gsize)
    print(f"Phase {phase}: {len(todo)} products in ~{n_groups} calls of up to {gsize}, Claude Code, "
          f"model {cfg['model']}, {args.concurrency} in parallel"
          + (", waits for usage-limit resets" if cfg["wait_on_limit"] else ""))
    if not args.yes and input("Proceed? [y/N] ").strip().lower() != "y":
        sys.exit("Aborted.")

    cost, waited, calls, missing_pass = 0.0, 0.0, 0, 0
    retries = {}
    t_start = time.time()
    while True:
        todo = [p for p in jobs if not is_done(cfg["out_dir"], phase, p)]
        if not todo:
            break
        groups = [todo[i:i + gsize] for i in range(0, len(todo), gsize)]
        groups = [g for g in groups if retries.get(tuple(g), 0) <= cfg["max_call_retries"]]
        if not groups:
            print(f"  {len(todo)} products still failing after {cfg['max_call_retries']} retries; "
                  "they are retried on the next run.")
            break
        errs_in_row, limit_hit, last_err, n_ok_round = 0, False, "", 0
        with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
            futs = {pool.submit(run_claude_code, exe, cfg, system_file, group_message(g), workdir): g
                    for g in groups}
            for fut in as_completed(futs):
                g = futs[fut]
                if fut.cancelled():
                    continue
                status, content, meta, err = fut.result()
                calls += 1
                cost += meta.get("total_cost_usd") or 0
                n_ok = save_group(g, status, content, meta, err)
                n_ok_round += n_ok
                if status == "ok":
                    errs_in_row = 0
                else:
                    errs_in_row += 1
                    last_err = err or ""
                    retries[tuple(g)] = retries.get(tuple(g), 0) + 1
                done_total = sum(is_done(cfg["out_dir"], phase, p) for p in jobs)
                el = (time.time() - t_start - waited) / 60
                print(f"  [{done_total}/{len(jobs)} done, {el:.0f} min active] call with {len(g)}: {n_ok} OK"
                      + (f" ({str(err)[:120]})" if err else ""), flush=True)
                if errs_in_row >= cfg["stop_after_errors"] and not limit_hit:
                    limit_hit = True
                    for f2 in futs:
                        f2.cancel()
        if limit_hit:
            for g in groups:                     # limit failures do not count as retries
                retries.pop(tuple(g), None)
            if not cfg["wait_on_limit"]:
                print("\nUsage limit (probably). Stopping; re-run the same command after it resets.")
                sys.exit(1)
            secs = parse_reset_time(last_err)
            secs = (secs + 120) if secs else cfg["wait_minutes"] * 60
            if waited + secs > cfg["max_wait_hours"] * 3600:
                print(f"\nStill limited after waiting {waited / 3600:.1f} h in total; stopping. "
                      f"Last error: {last_err[:300]}")
                sys.exit(1)
            sleep_until(secs, f"{errs_in_row} failed calls in a row, probably a usage limit "
                              f"(last error: {last_err[:150]}).")
            waited += secs
            continue
        if n_ok_round == 0:
            missing_pass += 1
            if missing_pass >= 2:
                print(f"  {len(todo)} products were not returned twice in a row; they are retried on the next run.")
                break
    done_total = sum(is_done(cfg["out_dir"], phase, p) for p in jobs)
    print(f"Phase {phase}: {done_total}/{len(jobs)} products done, {calls} calls, "
          f"cost-equivalent ${cost:.2f} (informational on a subscription).")


def run_phase(client, cfg, args, phase, jobs, system_text, search):
    """jobs: {product_id: user_message}. Handles pause_turn continuations, saves raw results."""
    if not jobs:
        print(f"Phase {phase}: nothing to do.")
        return
    if cfg["backend"] == "claude-code":
        return run_phase_cli(cfg, args, phase, jobs, system_text)
    print(f"Phase {phase}: {len(jobs)} products, model {cfg['model']}, "
          f"{'sync' if args.sync else 'Message Batches API'}")
    if not args.yes and input("Proceed? [y/N] ").strip().lower() != "y":
        sys.exit("Aborted.")

    keys = list(TABLES[phase])
    state = {safe_id(p): {"pid": p, "messages": [{"role": "user", "content": m}], "content": [], "usage": []}
             for p, m in jobs.items()}
    pending = set(state)
    totals = {"input_tokens": 0, "output_tokens": 0, "web_search_requests": 0}

    for rnd in range(cfg["max_rounds"]):
        if not pending:
            break
        reqs = {f"p{phase}-{cid}": make_params(cfg, system_text, phase, state[cid]["messages"], search)
                for cid in pending}
        res = run_sync(client, reqs, args.concurrency) if args.sync else run_batches(client, reqs, cfg["batch_chunk"])
        nxt = set()
        for rid, (status, payload) in res.items():
            cid = rid.split("-", 1)[1]
            s = state[cid]
            if status != "ok":
                s["error"] = payload
                continue
            s["content"] += payload["content"]
            u = payload.get("usage", {})
            s["usage"].append(u)
            for k in ["input_tokens", "output_tokens"]:
                totals[k] += u.get(k, 0) or 0
            totals["web_search_requests"] += (u.get("server_tool_use") or {}).get("web_search_requests", 0) or 0
            s["stop_reason"] = payload.get("stop_reason")
            if s["stop_reason"] == "pause_turn":
                s["messages"] = s["messages"] + [{"role": "assistant", "content": payload["content"]}]
                nxt.add(cid)
        pending = nxt
        if pending:
            print(f"  round {rnd + 1}: {len(pending)} paused requests, continuing")

    ok = 0
    for cid, s in state.items():
        parsed = extract_json(final_text(s["content"]), keys) if s["content"] else None
        ok += bool(parsed)
        p = raw_path(cfg["out_dir"], phase, s["pid"])
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with atomic_open(p) as f:
            json.dump({"product_id": s["pid"], "phase": phase, "model": cfg["model"],
                       "stop_reason": s.get("stop_reason"), "error": s.get("error"),
                       "parsed": parsed, "usage": s["usage"], "content": s["content"],
                       "user_message": s["messages"][0]["content"]}, f, ensure_ascii=False, default=str)
    print(f"Phase {phase}: {ok}/{len(state)} parsed OK. Tokens in {totals['input_tokens']:,}, "
          f"out {totals['output_tokens']:,}, web searches {totals['web_search_requests']:,}")
    if ok < len(state):
        print("  Failed/unparsed products are retried on the next run (raw responses kept for inspection).")


# ====================================================== CSV assembly =======
def rebuild_csvs(cfg, phase):
    d = os.path.join(cfg["out_dir"], f"phase{phase}", "raw")
    if not os.path.isdir(d):
        return
    rows = {k: [] for k in TABLES[phase]}
    actual, status = [], []
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".json"):
            continue
        r = read_json_safe(os.path.join(d, fn))
        if r is None:
            continue
        pid = r.get("product_id") or fn[:-5]
        status.append({"product_id": pid, "parsed": bool(r.get("parsed")), "stop_reason": r.get("stop_reason"),
                       "error": r.get("error")})
        for k in rows:
            for row in (r.get("parsed") or {}).get(k, []) or []:
                if isinstance(row, dict):
                    rows[k].append({**row, "product_id": pid})  # trust our id, not the model's
        queries = {}
        for b in r.get("content", []):
            if b.get("type") == "server_tool_use" and b.get("name") == "web_search":
                queries[b.get("id")] = (b.get("input") or {}).get("query", "")
            if b.get("type") == "cli_tool_use":
                inp = b.get("input") or {}
                actual.append({"product_id": pid, "query": inp.get("query", ""), "title": f"({b.get('name')})",
                               "url": inp.get("url", "")})
            if b.get("type") == "web_search_tool_result":
                res = b.get("content")
                q = queries.get(b.get("tool_use_id"), "")
                if isinstance(res, list):
                    for x in res:
                        actual.append({"product_id": pid, "query": q, "title": x.get("title"),
                                       "url": x.get("url"), "page_age": x.get("page_age")})
                    if not res:
                        actual.append({"product_id": pid, "query": q, "title": "(no results)"})
                else:
                    actual.append({"product_id": pid, "query": q, "title": f"(error: {res})"})
    for k, v in rows.items():
        df = pd.DataFrame(v)
        cols = [c for c in TABLES[phase][k] if c in df.columns] + [c for c in df.columns if c not in TABLES[phase][k]]
        (df[cols] if len(df) else pd.DataFrame(columns=TABLES[phase][k])).to_csv(
            os.path.join(cfg["out_dir"], f"{k}.csv"), index=False)
    gdir = os.path.join(cfg["out_dir"], f"phase{phase}", "groups")
    if os.path.isdir(gdir):
        for fn in sorted(os.listdir(gdir)):
            if not fn.endswith(".json"):
                continue
            g = read_json_safe(os.path.join(gdir, fn))
            if g is None:
                continue
            for b in g.get("content", []):
                if b.get("type") == "cli_tool_use":
                    inp = b.get("input") or {}
                    actual.append({"product_id": ";".join(str(x) for x in g["product_ids"]), "query": inp.get("query", ""),
                                   "title": f"({b.get('name')})", "url": inp.get("url", "")})
    pd.DataFrame(actual).to_csv(os.path.join(cfg["out_dir"], f"phase{phase}_search_log_actual.csv"), index=False)
    pd.DataFrame(status).to_csv(os.path.join(cfg["out_dir"], f"phase{phase}_status.csv"), index=False)
    print(f"  CSVs for phase {phase} written to {cfg['out_dir']}/")


# =============================================================== main ======
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--phase", choices=list(PHASE_NAMES), default="all",
                    help="1, 2, 3, all (=1-3), or mass (mass per unit for products missing from the total-mass file)")
    ap.add_argument("--limit", type=int, help="only the first N products of the selection (pilot)")
    ap.add_argument("--batches", nargs="*", help="only these product_list batches, e.g. 0001 0002")
    ap.add_argument("--products", nargs="*", help="only these product_ids")
    ap.add_argument("--sync", action="store_true", help="api backend: regular calls instead of Message Batches (faster feedback, 2x price)")
    ap.add_argument("--concurrency", type=int, default=2, help="parallel calls (--sync or claude-code)")
    ap.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    ap.add_argument("--rebuild-only", action="store_true", help="only rebuild CSVs from saved raw responses")
    ap.add_argument("--no-wait", action="store_true", help="stop at a usage limit instead of waiting for the reset")
    ap.add_argument("--firewall", action="store_true", help="Phase 2 behind the qualitative firewall (planned for the review)")
    for k, v in CONFIG.items():
        ap.add_argument("--" + k.replace("_", "-"), type=type(v), default=v)
    args = ap.parse_args()
    cfg = {k: getattr(args, k) for k in CONFIG}
    if args.no_wait:
        cfg["wait_on_limit"] = False
    if args.firewall:
        cfg["phase2_firewall"] = True
    os.makedirs(cfg["out_dir"], exist_ok=True)
    phases = PHASE_NAMES[args.phase]

    if args.rebuild_only:
        for ph in phases:
            rebuild_csvs(cfg, ph)
        return

    client = None
    if cfg["backend"] == "api":
        import anthropic
        client = anthropic.Anthropic()
    with open(cfg["prompt_file"], encoding="utf-8") as f:
        system_text = f.read()

    pl = pd.read_csv(os.path.join(cfg["prep_dir"], "product_list.csv"), dtype={"batch": str, "product_id": str})
    bad = pl["product_id"].isna() | (pl["product_id"].str.strip() == "")
    if bad.any():
        print(f"WARNING: {int(bad.sum())} rows in product_list.csv have no product_id; skipped: "
              + "; ".join(pl.loc[bad, "product_name"].astype(str).head(5)))
        pl = pl[~bad]
    dup = pl["product_id"].duplicated()
    if dup.any():
        print(f"WARNING: {int(dup.sum())} duplicate product_id rows in product_list.csv; using the first of each.")
        pl = pl[~dup]
    if args.batches:
        pl = pl[pl["batch"].isin(args.batches)]
    if args.products:
        pl = pl[pl["product_id"].isin(args.products)]
    if args.limit:
        pl = pl.head(args.limit)
    pids = list(pl["product_id"])
    rows = pl.set_index("product_id")

    # Your total masses: 0 means a service, so there is no composition to check
    zero_mass = set()
    if cfg["skip_zero_mass"] and os.path.exists(cfg["total_mass_csv"]):
        _tm = pd.read_csv(cfg["total_mass_csv"], dtype={cfg["total_mass_key"]: str})
        _m = pd.to_numeric(_tm[cfg["total_mass_value_col"]], errors="coerce")
        zero_mass = set(_tm.loc[_m == 0, cfg["total_mass_key"]]) & set(pids)
        if zero_mass:
            z = pl[pl["product_id"].isin(zero_mass)][["product_id", "product_name", "unit"]]
            z.to_csv(os.path.join(cfg["out_dir"], "skipped_zero_total_mass.csv"), index=False)
            print(f"{len(zero_mass)} products have total mass 0 (services): Phases 2 and 3 skipped for them "
                  f"(list in skipped_zero_total_mass.csv).")

    def out_of_scope(pid):
        """Skip Phase 2 for OUT_OF_SCOPE products, zero-mass services, and products without any
        element estimate (e.g. SCOPE_UNCLEAR with no composition): there is nothing to compare."""
        if pid in zero_mass:
            return True
        p1 = (load_raw(cfg["out_dir"], 1, pid) or {}).get("parsed") or {}
        s = " ".join(str(r.get("scope_status", "")) for r in p1.get("phase1_summary", []) or [])
        if "OUT_OF_SCOPE" in s.upper():
            return True
        best = [r.get("kg_per_kg_best") for r in p1.get("phase1_elements", []) or []]
        return not any(str(b).strip() not in ("", "None", "nan") for b in best)

    # ---------------- Phase 1
    if 1 in phases:
        auto_units = {u.strip() for u in cfg["auto_out_of_scope_units"].split(";") if u.strip()}
        exceptions = [x.strip().lower() for x in cfg["auto_scope_exceptions"].split(";") if x.strip()]
        auto = [p for p in pids if str(rows.loc[p, "unit"]) in auto_units
                and not any(x in str(rows.loc[p, "product_name"]).lower() for x in exceptions)
                and not is_done(cfg["out_dir"], 1, p)]
        for p in auto:
            u = rows.loc[p, "unit"]
            path = raw_path(cfg["out_dir"], 1, p)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with atomic_open(path) as f:
                json.dump({"product_id": p, "phase": 1, "model": "none", "backend": "auto",
                           "parsed": {"phase1_elements": [], "phase1_search_log": [],
                                      "phase1_summary": [{"product_id": p, "scope_status":
                                          f"OUT_OF_SCOPE (auto: unit '{u}' has no physical mass)"}]},
                           "content": [], "usage": []}, f)
        if auto:
            print(f"Phase 1: {len(auto)} products marked OUT_OF_SCOPE by unit without a call: "
                  + ", ".join(f"{u}: {n}" for u, n in rows.loc[auto, "unit"].value_counts().items()))
        jobs = {p: phase1_msg(rows.loc[p].to_dict() | {"product_id": p})
                for p in pids if not is_done(cfg["out_dir"], 1, p)}
        run_phase(client, cfg, args, 1, jobs, system_text, search=True)
        rebuild_csvs(cfg, 1)

    # ---------------- Phase 2
    if 2 in phases:
        todo = [p for p in pids if is_done(cfg["out_dir"], 1, p) and not out_of_scope(p)
                and not is_done(cfg["out_dir"], 2, p)]
        skipped = [p for p in pids if is_done(cfg["out_dir"], 1, p) and out_of_scope(p)]
        if skipped:
            print(f"Phase 2: skipping {len(skipped)} products that are OUT_OF_SCOPE or have no element estimate.")
        if todo:
            print("Loading ecoinvent data for Phase 2...")
            full = pd.read_pickle(os.path.join(cfg["prep_dir"], "full_tables.pkl"))
            master = load_master_properties(cfg["properties_pickle"])
            ext = Extracts(full, master)
            fw = cfg["phase2_firewall"]
            jobs = {p: phase2_msg(p, load_raw(cfg["out_dir"], 1, p)["parsed"],
                                  ext.build_firewall(p, cfg["extract_char_budget"]) if fw
                                  else ext.build(p, cfg["extract_char_budget"]), firewall=fw) for p in todo}
            # The parsed ecoinvent tables take several GB; free them before the long run starts
            del ext, full, master
            import gc
            gc.collect()
            print(f"  built {len(jobs)} extracts; ecoinvent tables released from memory")
        else:
            jobs = {}
        run_phase(client, cfg, args, 2, jobs, system_text, search=True)
        rebuild_csvs(cfg, 2)

    # ---------------- Phase 3
    if 3 in phases:
        if not cfg["mass_method"].strip():
            sys.exit("Phase 3 needs --mass-method \"...\" (or CONFIG['mass_method']): "
                     "describe how your total masses were calculated.")
        tm = pd.read_csv(cfg["total_mass_csv"], dtype={cfg["total_mass_key"]: str})
        todo = [p for p in pids if is_done(cfg["out_dir"], 2, p) and not is_done(cfg["out_dir"], 3, p)
                and p not in zero_mass]
        jobs, no_mass = {}, []
        for p in todo:
            mrows = tm[tm[cfg["total_mass_key"]] == p]
            if len(mrows) == 0:
                no_mass.append(p)
                continue
            p1sum = ((load_raw(cfg["out_dir"], 1, p) or {}).get("parsed") or {}).get("phase1_summary", [])
            jobs[p] = phase3_msg(p, load_raw(cfg["out_dir"], 2, p)["parsed"], mrows, cfg["mass_method"], p1sum)
        if no_mass:
            pd.DataFrame({"product_id": no_mass}).to_csv(
                os.path.join(cfg["out_dir"], "phase3_no_total_mass.csv"), index=False)
            print(f"Phase 3: {len(no_mass)} products have no row in {cfg['total_mass_csv']}; skipped "
                  "(list in phase3_no_total_mass.csv).")
        run_phase(client, cfg, args, 3, jobs, system_text, search=True)   # searches only to settle mass conflicts
        rebuild_csvs(cfg, 3)

    # ---------------- Phase 4 (--phase mass): mass per unit where the total-mass file has none
    if 4 in phases:
        tm = pd.read_csv(cfg["total_mass_csv"], dtype={cfg["total_mass_key"]: str})
        have = set(tm[cfg["total_mass_key"]])
        todo = [p for p in pids if is_done(cfg["out_dir"], 2, p) and p not in have
                and str(rows.loc[p, "unit"]) != "kg" and not is_done(cfg["out_dir"], 4, p)]
        print(f"Phase 4 (mass): {len(todo)} products without a total mass and with a unit other than kg.")
        jobs = {}
        if todo:
            print("Loading ecoinvent data for the mass estimates...")
            full = pd.read_pickle(os.path.join(cfg["prep_dir"], "full_tables.pkl"))
            master = load_master_properties(cfg["properties_pickle"])
            ext = Extracts(full, master)
            for p in todo:
                p1 = load_raw(cfg["out_dir"], 1, p)["parsed"] or {}
                info = rows.loc[p].to_dict() | {"product_id": p}
                jobs[p] = ("PHASE 4. Estimate the mass of one reference unit.\n\n## Product\n"
                           + json.dumps({k: (None if pd.isna(v) else v) for k, v in info.items() if k in PL_FIELDS},
                                        ensure_ascii=False, default=str)
                           + "\n\n## Your Phase 1 summary for this product\n"
                           + json.dumps(p1.get("phase1_summary", []), ensure_ascii=False, default=str)
                           + "\n\n## ecoinvent extract for this product\n"
                           + ext.build(p, cfg["extract_char_budget"]))
            del ext, full, master
            import gc
            gc.collect()
        run_phase(client, cfg, args, 4, jobs, system_text, search=True)
        rebuild_csvs(cfg, 4)


if __name__ == "__main__":
    main()
