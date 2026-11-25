# SPDX-FileCopyrightText: Contributors to powerplantmatching <https://github.com/pypsa/powerplantmatching>
#
# SPDX-License-Identifier: MIT

"""
Vectorised record-linkage and deduplication engine.

``match`` takes a list of two frames for record linkage or a single frame for
deduplication and returns the matched index pairs. Scoring is a Fellegi-Sunter
belief update over a 0.5 prior: every field maps its similarity linearly onto
its ``[low, high]`` probability bounds and updates the running belief. The
comparators are vectorised: symmetric best-token Jaro-Winkler for names, a factorised
q-gram Dice for categorical fields, a min/max ratio for capacity and a haversine
linear falloff for position.

Thresholds, bounds and the geo cutoff live in the ``matching`` block of
``config.yaml``. They originate in PR #301's GEO/GPD benchmark. Symmetric
name scoring and one-to-one assignment change its results and require separate
dataset validation before claiming the benchmark's precision or recall.
"""

from collections import Counter
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any

import numpy as np
import pandas as pd
from rapidfuzz import process
from rapidfuzz.distance import JaroWinkler
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import min_weight_full_bipartite_matching

from .core import get_config

BLOCK_CELLS = 2_000_000
EARTH_RADIUS_M = 6_371_000.0
UNMATCHED_COST = 2.0

Comparison = tuple[np.ndarray, np.ndarray]


def _strings(frame: pd.DataFrame, column: str) -> tuple[np.ndarray, np.ndarray]:
    values = frame[column].fillna("").astype(str).str.lower().to_numpy()
    return values, values != ""


def _bigrams(s: str) -> set[str]:
    return {s[i : i + 2] for i in range(len(s) - 1)} if len(s) > 1 else {s}


def _qgram_features(frame: pd.DataFrame, column: str) -> tuple:
    values, present = _strings(frame, column)
    codes, uniques = pd.factorize(values)
    return codes, [_bigrams(x) for x in uniques], present


def _qgram_matrix(left: tuple, right: tuple, threads: int) -> Comparison:
    """Dice coefficient over character bigrams, computed on unique values only."""
    codes_a, grams_a, present_a = left
    codes_b, grams_b, present_b = right
    table = np.empty((len(grams_a), len(grams_b)))
    for i, ga in enumerate(grams_a):
        for j, gb in enumerate(grams_b):
            table[i, j] = 2 * len(ga & gb) / (len(ga) + len(gb))
    return table[codes_a[:, None], codes_b[None, :]], present_a[:, None] & present_b[
        None, :
    ]


def _token_codes(values: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Pad the per-record token lists into a (records, width) vocabulary index."""
    tokens = pd.Series(values).str.split().explode().dropna()
    records = tokens.rename_axis("record").reset_index(name="token").drop_duplicates()
    flat_codes, vocabulary = pd.factorize(records.token)
    row_indices = records.record.to_numpy(dtype=np.intp)
    positions = records.groupby("record").cumcount().to_numpy(dtype=np.intp)
    counts = np.bincount(row_indices, minlength=len(values))
    width = max(int(counts.max(initial=0)), 1)
    codes = np.full((len(values), width), len(vocabulary), dtype=np.intp)
    codes[row_indices, positions] = flat_codes
    return codes, counts, np.append(vocabulary, "")


def _name_features(frame: pd.DataFrame, column: str) -> tuple:
    values, present = _strings(frame, column)
    return *_token_codes(values), present


def _name_matrix(left: tuple, right: tuple, threads: int) -> Comparison:
    """Use the lower directional token total over the longer token list.

    Character-level ratios cannot resolve unit designators -- ``token_set_ratio``
    scores "Doel 1" against "Doel 4" at 0.83 and "Neurath" against "Neurath F" at
    1.0 -- which merges the units of a station into a single record. Aligning
    token by token scores the mismatched designator at 0 instead.
    """
    codes_a, counts_a, vocabulary_a, present_a = left
    codes_b, counts_b, vocabulary_b, present_b = right
    tokens = process.cdist(
        vocabulary_a, vocabulary_b, scorer=JaroWinkler.similarity, workers=threads
    )
    tokens[-1, :] = tokens[:, -1] = 0.0
    forward = _token_totals(tokens, codes_a, counts_a, codes_b)
    reverse = _token_totals(tokens.T, codes_b, counts_b, codes_a).T
    total = np.minimum(forward, reverse)
    width = np.maximum(counts_a[:, None], counts_b[None, :])
    sim = np.divide(total, width, out=np.zeros_like(total), where=width > 0)
    return sim, present_a[:, None] & present_b[None, :]


def _token_totals(
    similarities: np.ndarray,
    left_codes: np.ndarray,
    left_counts: np.ndarray,
    right_codes: np.ndarray,
) -> np.ndarray:
    """Sum best token matches in one direction without iterating record pairs."""
    best = np.zeros((similarities.shape[0], len(right_codes)))
    for token in range(right_codes.shape[1]):
        np.maximum(best, similarities[:, right_codes[:, token]], out=best)
    total = np.zeros((len(left_codes), len(right_codes)))
    for token in range(left_codes.shape[1]):
        total += np.where(left_counts[:, None] > token, best[left_codes[:, token]], 0.0)
    return total


def _numeric_features(frame: pd.DataFrame, column: str) -> np.ndarray:
    return frame[column].to_numpy(dtype=float)


def _numeric_matrix(left: np.ndarray, right: np.ndarray, threads: int) -> Comparison:
    av, bv = left[:, None], right[None, :]
    lo, hi = np.minimum(av, bv), np.maximum(av, bv)
    with np.errstate(invalid="ignore", divide="ignore"):
        sim = np.where(hi > 0, lo / hi, 1.0)
    return sim, np.isfinite(av) & np.isfinite(bv) & (av >= 0) & (bv >= 0)


def _geo_features(frame: pd.DataFrame, column: str) -> tuple[np.ndarray, np.ndarray]:
    """Radians of ``lat``/``lon``; ``column`` is a label, not a column."""
    return (
        np.radians(frame["lat"].to_numpy(dtype=float)),
        np.radians(frame["lon"].to_numpy(dtype=float)),
    )


def _geo_matrix(
    left: tuple, right: tuple, threads: int, max_distance_m: float
) -> Comparison:
    """Haversine falloff from zero distance to ``max_distance_m``."""
    la1, lo1 = (values[:, None] for values in left)
    la2, lo2 = (values[None, :] for values in right)
    h = (
        np.sin((la2 - la1) / 2) ** 2
        + np.cos(la1) * np.cos(la2) * np.sin((lo2 - lo1) / 2) ** 2
    )
    dist = 2 * EARTH_RADIUS_M * np.arcsin(np.sqrt(np.clip(h, 0, 1)))
    return np.clip(1 - dist / max_distance_m, 0.0, None), np.isfinite(dist)


@dataclass(frozen=True)
class FieldSpec:
    """Comparator of one field: ``features`` runs once per frame or row block."""

    column: str
    features: Callable[[pd.DataFrame, str], Any]
    compare: Callable[[Any, Any, int], Comparison]
    low: float
    high: float


COMPARATORS: dict[str, tuple[Callable, Callable]] = {
    "Name": (_name_features, _name_matrix),
    "Fueltype": (_qgram_features, _qgram_matrix),
    "Technology": (_qgram_features, _qgram_matrix),
    "Country": (_qgram_features, _qgram_matrix),
    "Capacity": (_numeric_features, _numeric_matrix),
    "geo": (_geo_features, _geo_matrix),
}


def _fields(
    bounds: dict[str, Sequence[float]], geo_max_distance_m: float
) -> list[FieldSpec]:
    """Comparators for the ``[low, high]`` bounds of a config, in config order."""
    fields = []
    for column, (low, high) in bounds.items():
        features, compare = COMPARATORS[column]
        if column == "geo":
            compare = partial(compare, max_distance_m=geo_max_distance_m)
        fields.append(FieldSpec(column, features, compare, low, high))
    return fields


def fuel_groups(fueltype: pd.Series, groups: Sequence[Sequence[str]]) -> np.ndarray:
    """Fuel group label per row: the group's first fuel, else the fuel itself.

    A missing fuel type gives an empty label, which is compatible with all.
    """
    first = {fuel: group[0] for group in groups for fuel in group}
    return fueltype.map(lambda f: first.get(f, f)).fillna("").to_numpy(dtype=str)


def compatible_fuels(left: np.ndarray, right: np.ndarray) -> np.ndarray:
    """Pairwise matrix: True unless both labels are present and differ."""
    a, b = left[:, None], right[None, :]
    return (a == b) | (a == "") | (b == "")


def generic_tokens(names: Iterable, min_names: int) -> frozenset[str]:
    """Lower-case tokens held by at least ``min_names`` distinct names.

    Such words name a kind of plant or a naming scheme ('centrale', 'hpp',
    'vindpark', the 'Im' prefix of Italian ENTSOE units), not one plant.
    """
    distinct = {name for name in names if isinstance(name, str)}
    counts = Counter(t for name in distinct for t in set(name.lower().split()))
    return frozenset(t for t, n in counts.items() if n >= min_names)


def name_coverage(
    left: str, right: str, generic: Collection[str] = frozenset()
) -> float:
    """Best-token Jaro-Winkler total over the shorter token list.

    1 when every token of the shorter name has an exact counterpart in the
    other ('Eemshaven' in 'Magnum Eemshaven'); the lower of the two directional
    totals, as in ``_name_matrix``. Tokens in ``generic`` do not count, so a
    name made of generic words only covers nothing ('Offshore Wind').
    """
    a, b = (
        [t for t in x.lower().split() if t not in generic] if isinstance(x, str) else []
        for x in (left, right)
    )
    if not a or not b:
        return 0.0
    tokens = process.cdist(a, b, scorer=JaroWinkler.similarity)
    total = min(tokens.max(axis=1).sum(), tokens.max(axis=0).sum())
    return float(total / min(len(a), len(b)))


def _accepted_pairs(
    left: pd.DataFrame,
    right: pd.DataFrame,
    fields: Sequence[FieldSpec],
    threshold: float,
    threads: int,
    upper_triangle: bool,
    groups: Sequence[Sequence[str]],
    min_name_without_geo: float,
    generic: Collection[str],
) -> list[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """Fellegi-Sunter belief update per row block, kept below ``BLOCK_CELLS`` cells.

    Right-side features are built once; left-side features per row block.
    Pairs of incompatible fuel groups are never accepted, nor pairs where a
    side has no coordinate unless their ``name_coverage`` without the
    ``generic`` tokens reaches ``min_name_without_geo``.
    """
    right_features = [spec.features(right, spec.column) for spec in fields]
    right_groups = fuel_groups(right.Fueltype, groups)
    right_located = right.lat.notna().to_numpy() & right.lon.notna().to_numpy()
    rows_per_block = max(1, BLOCK_CELLS // max(len(right), 1))
    column_index = np.arange(len(right))
    blocks = []
    for start in range(0, len(left), rows_per_block):
        block = left.iloc[start : start + rows_per_block]
        prob = np.full((len(block), len(right)), 0.5)
        for spec, features in zip(fields, right_features):
            sim, present = spec.compare(
                spec.features(block, spec.column), features, threads
            )
            p = np.where(present, spec.low + sim * (spec.high - spec.low), 0.5)
            prob = (prob * p) / (prob * p + (1 - prob) * (1 - p))
        compatible = compatible_fuels(fuel_groups(block.Fueltype, groups), right_groups)
        keep = (prob >= threshold) & compatible
        if upper_triangle:
            keep &= column_index[None, :] > (start + np.arange(len(block)))[:, None]
        li, ri = np.nonzero(keep)
        located = (block.lat.notna() & block.lon.notna()).to_numpy()[li]
        located &= right_located[ri]
        names = block.Name.to_numpy()[li], right.Name.to_numpy()[ri]
        evidence = np.array(
            [
                xy or name_coverage(a, b, generic) >= min_name_without_geo
                for a, b, xy in zip(*names, located)
            ],
            dtype=bool,
        )
        li, ri = li[evidence], ri[evidence]
        blocks.append((li + start, ri, prob[li, ri]))
    return blocks


def _stack(parts: list[np.ndarray], dtype: type) -> np.ndarray:
    return np.concatenate(parts) if parts else np.empty(0, dtype=dtype)


def select_one_to_one(
    links: pd.DataFrame, certain_score: float | None = None
) -> pd.DataFrame:
    """One link per row: certain links first, then the maximum total score.

    Links scoring ``certain_score`` or more are fixed first, best score first,
    so the assignment cannot trade a near-certain link for two weaker ones.
    The other links of rows still free get a maximum-total-score assignment.
    Sort source labels and identifiers before assignment so source reversal and
    input row order cannot change tie resolution.
    """
    if links.empty:
        return links.copy()
    labels = sorted(links.columns.difference(["scores"]))
    if len(labels) != 2:
        raise ValueError("One-to-one selection requires two source columns")
    candidates = links.groupby(labels, as_index=False, sort=True).scores.max()
    scores = candidates.scores.to_numpy(dtype=float)
    if not (np.isfinite(scores) & (scores >= 0) & (scores <= 1)).all():
        raise ValueError("Matching scores must be finite and between zero and one")
    fixed = candidates.iloc[:0]
    if certain_score is not None:
        certain = candidates[candidates.scores >= certain_score].sort_values(
            "scores", ascending=False, kind="stable"
        )
        taken: list[set] = [set(), set()]
        keep = []
        for left_id, right_id in zip(certain[labels[0]], certain[labels[1]]):
            free = left_id not in taken[0] and right_id not in taken[1]
            keep.append(free)
            if free:
                taken[0].add(left_id)
                taken[1].add(right_id)
        fixed = certain[keep]
        candidates = candidates[
            ~candidates[labels[0]].isin(taken[0])
            & ~candidates[labels[1]].isin(taken[1])
        ]
    return pd.concat([fixed, _max_total_score(candidates, labels)], ignore_index=True)[
        links.columns
    ]


def _max_total_score(candidates: pd.DataFrame, labels: list[str]) -> pd.DataFrame:
    """Sparse assignment; dummy columns let every row stay unmatched."""
    if candidates.empty:
        return candidates
    scores = candidates.scores.to_numpy(dtype=float)
    rows, left_ids = pd.factorize(candidates[labels[0]], sort=True)
    cols, right_ids = pd.factorize(candidates[labels[1]], sort=True)
    unmatched = np.arange(len(left_ids))
    graph = coo_matrix(
        (
            np.concatenate(
                [UNMATCHED_COST - scores, np.full(len(left_ids), UNMATCHED_COST)]
            ),
            (
                np.concatenate([rows, unmatched]),
                np.concatenate([cols, len(right_ids) + unmatched]),
            ),
        ),
        shape=(len(left_ids), len(right_ids) + len(left_ids)),
    ).tocsr()
    chosen_rows, chosen_cols = min_weight_full_bipartite_matching(graph)
    matched = chosen_cols < len(right_ids)
    pairs = pd.DataFrame(
        {
            labels[0]: left_ids[chosen_rows[matched]],
            labels[1]: right_ids[chosen_cols[matched]],
        }
    )
    return pairs.merge(candidates, on=labels, validate="one_to_one")


def _deduplicate(
    df: pd.DataFrame,
    labels: Sequence[str],
    fields: Sequence[FieldSpec],
    threshold: float,
    threads: int,
    groups: Sequence[Sequence[str]],
    min_name_without_geo: float,
    generic: Collection[str],
) -> pd.DataFrame:
    blocks = _accepted_pairs(
        df,
        df,
        fields,
        threshold,
        threads,
        upper_triangle=True,
        groups=groups,
        min_name_without_geo=min_name_without_geo,
        generic=generic,
    )
    idx = df.index.to_numpy()
    a = idx[_stack([li for li, _, _ in blocks], int)]
    b = idx[_stack([ri for _, ri, _ in blocks], int)]
    return pd.DataFrame(
        {labels[0]: np.concatenate([a, b]), labels[1]: np.concatenate([b, a])}
    )


def match(
    datasets: pd.DataFrame | Sequence[pd.DataFrame],
    labels: Sequence[str] = ("one", "two"),
    singlematch: bool = False,
    threshold: float | None = None,
    threads: int = -1,
    config: dict | None = None,
    generic: Collection[str] | None = None,
) -> pd.DataFrame:
    """
    Link two datasets or deduplicate one.

    A single frame is deduplicated (returns reciprocal index pairs as
    ``cliques()`` requires); a list of two frames is linked and additionally
    carries a ``scores`` column. ``singlematch=True`` selects one link per row
    (``select_one_to_one`` with ``certain_link_score``). Rows of different ``fuel_groups`` never link.
    ``threshold`` overrides the acceptance probability
    of ``config["matching"]`` (``dedup_threshold`` / ``linkage_threshold``);
    ``threads`` is the rapidfuzz worker count, ``-1`` meaning all cores.
    ``generic`` holds the tokens that do not count toward the name coverage of
    a pair without coordinates; by default ``generic_tokens`` of the given
    frames. Callers that match a source country by country pass the tokens of
    the whole sources.
    """
    if len(labels) != 2 or labels[0] == labels[1] or "scores" in labels:
        raise ValueError(
            "Matching requires two distinct source labels other than scores"
        )
    frames = [datasets] if isinstance(datasets, pd.DataFrame) else list(datasets)
    if any(not frame.index.is_unique for frame in frames):
        raise ValueError("Matching requires a unique index in each source")
    if threshold is not None and not 0 <= threshold <= 1:
        raise ValueError("Matching threshold must be between zero and one")
    settings = (get_config() if config is None else config)["matching"]
    geo_max_distance_m = settings["geo_max_distance_m"]
    groups = settings["fuel_groups"]
    min_name = settings["min_name_coverage_without_geo"]
    if generic is None:
        names = pd.concat([frame.Name for frame in frames])
        generic = generic_tokens(names, settings["generic_token_min_names"])
    if isinstance(datasets, pd.DataFrame):
        fields = _fields(settings["dedup_fields"], geo_max_distance_m)
        cut = settings["dedup_threshold"] if threshold is None else threshold
        return _deduplicate(
            datasets, labels, fields, cut, threads, groups, min_name, generic
        )

    left, right = datasets
    fields = _fields(settings["linkage_fields"], geo_max_distance_m)
    cut = settings["linkage_threshold"] if threshold is None else threshold
    empty = left.empty or right.empty
    blocks = (
        []
        if empty
        else _accepted_pairs(
            left,
            right,
            fields,
            cut,
            threads,
            upper_triangle=False,
            groups=groups,
            min_name_without_geo=min_name,
            generic=generic,
        )
    )
    res = pd.DataFrame(
        {
            labels[0]: left.index.to_numpy()[_stack([li for li, _, _ in blocks], int)],
            labels[1]: right.index.to_numpy()[_stack([ri for _, ri, _ in blocks], int)],
            "scores": _stack([s for _, _, s in blocks], float),
        }
    )
    if singlematch:
        res = select_one_to_one(res, settings["certain_link_score"])
    return res.reset_index(drop=True)
