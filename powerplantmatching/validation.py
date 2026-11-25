# SPDX-FileCopyrightText: Contributors to powerplantmatching <https://github.com/pypsa/powerplantmatching>
#
# SPDX-License-Identifier: MIT

"""
Plausibility checks on a built power plant list. Findings are logged as
warnings and returned, never raised.
"""

import logging

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from .linkage import EARTH_RADIUS_M, fuel_groups

logger = logging.getLogger(__name__)
EXAMPLES = 5  # largest findings named in each warning


def close_operating_rows(df: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Pairs of rows without DateOut, of one fuel group, within the set distance,
    that share no source.

    Two rows that share a source are units that source lists apart (Knapsack
    GT and steam turbine); rows from disjoint sources could be one plant that
    failed to link. Rows only from ``aggregate_only_matching_sources`` are
    unit-level by design and left out.
    """
    unit_level = set(config.get("aggregate_only_matching_sources", []))
    sources = df.projectID.map(lambda ids: set(ids) if isinstance(ids, dict) else set())
    rows = df[
        df.DateOut.isna()
        & df.lat.notna()
        & df.lon.notna()
        & sources.map(lambda s: not s <= unit_level)
    ]
    lat, lon = (
        np.radians(rows.lat.to_numpy(float)),
        np.radians(rows.lon.to_numpy(float)),
    )
    xyz = np.column_stack(
        [np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)]
    )
    km = config["validation"]["duplicate_distance_km"]
    chord = 2 * np.sin(km * 1e3 / (2 * EARTH_RADIUS_M))
    pairs = cKDTree(xyz).query_pairs(chord, output_type="ndarray").reshape(-1, 2)
    group = fuel_groups(rows.Fueltype, config["matching"]["fuel_groups"])
    pairs = pairs[group[pairs[:, 0]] == group[pairs[:, 1]]]
    held = sources[rows.index].to_numpy()
    pairs = pairs[[not held[i] & held[j] for i, j in pairs]].reshape(-1, 2)
    a, b = rows.iloc[pairs[:, 0]], rows.iloc[pairs[:, 1]]
    return pd.DataFrame(
        {
            "Name": a.Name.to_numpy(),
            "other": b.Name.to_numpy(),
            "Country": a.Country.to_numpy(),
            "Fueltype": a.Fueltype.to_numpy(),
            "Capacity": a.Capacity.to_numpy() + b.Capacity.to_numpy(),
        }
    )


def mixed_fuel_rows(matched: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Rows of a matched (not reduced) frame whose sources span fuel groups."""
    fuels = matched["Fueltype"]
    groups = config["matching"]["fuel_groups"]
    labels = fuels.apply(lambda col: pd.Series(fuel_groups(col, groups), col.index))
    mixed = labels.replace("", np.nan).nunique(axis=1) > 1
    return pd.DataFrame(
        {
            "Name": matched.loc[mixed, "Name"].bfill(axis=1).iloc[:, 0],
            "Country": matched.loc[mixed, "Country"].bfill(axis=1).iloc[:, 0],
            "Fueltype": fuels[mixed].apply(
                lambda r: ", ".join(sorted(set(r.dropna()))), axis=1
            ),
            "Capacity": matched.loc[mixed, "Capacity"].max(axis=1),
        }
    )


def unlinked_entsoe_units(df: pd.DataFrame, entsoe: pd.DataFrame) -> pd.DataFrame:
    """ENTSOE units whose projectID sits on no row of ``df``."""
    held = {
        str(i)
        for ids in df.projectID
        if isinstance(ids, dict)
        for i in ids.get("ENTSOE", ())
    }
    return entsoe[~entsoe.projectID.astype(str).isin(held)]


def validate(
    df: pd.DataFrame, matched: pd.DataFrame, entsoe: pd.DataFrame, config: dict
) -> dict[str, pd.DataFrame]:
    """Run all checks on the final list ``df``, its matched sources and ENTSOE."""
    findings = {
        "operating rows of one fuel group within "
        f"{config['validation']['duplicate_distance_km']} km": close_operating_rows(
            df, config
        ),
        "matched rows whose sources span fuel groups": mixed_fuel_rows(matched, config),
        "ENTSOE units on no row": unlinked_entsoe_units(df, entsoe),
    }
    for what, found in findings.items():
        if found.empty:
            continue
        largest = found.nlargest(EXAMPLES, "Capacity")
        logger.warning(
            "Validation: %d %s (%.0f MW); per country MW: %s; largest: %s",
            len(found),
            what,
            found.Capacity.sum(),
            found.groupby("Country").Capacity.sum().round().to_dict(),
            "; ".join(
                " / ".join(str(v) for v in r if pd.notna(v))
                for r in largest.reindex(columns=["Name", "other", "Country"]).values
            ),
        )
    return findings
