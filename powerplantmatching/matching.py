# SPDX-FileCopyrightText: Contributors to powerplantmatching <https://github.com/pypsa/powerplantmatching>
#
# SPDX-License-Identifier: MIT

"""
Functions for linking and combining different datasets
"""

import logging
from collections.abc import Sequence
from itertools import combinations

import numpy as np
import pandas as pd

from .cleaning import clean_technology
from .core import get_config, get_obj_if_Acc
from .linkage import fuel_groups, generic_tokens, match, select_one_to_one
from .utils import (
    collect_unique_strings,
    get_name,
    parmap,
    parmap_processes,
    read_csv_if_string,
)

logger = logging.getLogger(__name__)


def _match_by_eic(
    df0: pd.DataFrame,
    df1: pd.DataFrame,
    labels: Sequence[str],
    config: dict | None = None,
) -> pd.DataFrame:
    """
    Deterministic matching of two datasets by EIC (Energy Identification Code).

    Accept only isolated one-to-one links in the shared-code graph, after
    dropping links between incompatible fuel groups (``matching.fuel_groups``):
    a plant-level code on the coal and the gas units of one site then still
    links each unit to its own counterpart. Scheme identifiers shared by
    several stations remain available for fuzzy matching.

    Parameters
    ----------
    df0, df1 : pd.DataFrame
        Source dataframes with an 'EIC' column containing scalar or collected codes
        (as produced by ``aggregate_units``).
    labels : list of str
        Two-element list of dataset names for the output columns.

    Returns
    -------
    matches : pd.DataFrame
        DataFrame with columns ``labels``, containing matched index pairs.
    """
    empty = pd.DataFrame(columns=list(labels))

    if len(labels) != 2 or labels[0] == labels[1] or "EIC" in labels:
        raise ValueError(
            "EIC matching requires two distinct source labels other than EIC"
        )
    if not df0.index.is_unique or not df1.index.is_unique:
        raise ValueError("EIC matching requires a unique index in each source")
    if "EIC" not in df0.columns or "EIC" not in df1.columns:
        return empty

    def codes(df: pd.DataFrame, label: str) -> pd.DataFrame:
        expanded = df["EIC"].explode().dropna()
        expanded = expanded[expanded.map(lambda value: isinstance(value, str))]
        return expanded[expanded.ne("")].rename_axis(label).reset_index(name="EIC")

    links = pd.merge(codes(df0, labels[0]), codes(df1, labels[1]), on="EIC")
    links = links[list(labels)].drop_duplicates()
    if "Fueltype" in df0.columns and "Fueltype" in df1.columns:
        groups = (get_config() if config is None else config)["matching"]["fuel_groups"]
        left = fuel_groups(df0.Fueltype.reindex(links[labels[0]]), groups)
        right = fuel_groups(df1.Fueltype.reindex(links[labels[1]]), groups)
        links = links[(left == right) | (left == "") | (right == "")]
    if links.empty:
        return empty

    isolated = links.groupby(labels[0])[labels[1]].transform("size").eq(
        1
    ) & links.groupby(labels[1])[labels[0]].transform("size").eq(1)
    matches = links.loc[isolated].reset_index(drop=True)

    logger.info(
        "EIC matching: %d deterministic matches between `%s` and `%s`",
        len(matches),
        labels[0],
        labels[1],
    )

    return matches


def compare_two_datasets(dfs, labels, country_wise=True, config=None, **matchargs):
    """
    Fuzzy horizontal match of two databases. Returns the one-to-one
    links as index pairs in the columns ``labels`` with their ``scores``.
    Compares all properties of the given columns
    ['Name','Fueltype', 'Technology', 'Country',
    'Capacity','lat', 'lon'] in order to determine the same
    powerplant in different two datasets. The match is in one-to-one
    mode, that is every entry of the initial databases has maximally
    one link in order to obtain unique entries in the resulting
    dataframe. EIC links score 1, above every fuzzy belief. The column
    ``located`` marks links whose rows both have coordinates (EIC links
    count as located).

    Parameters
    ----------
    dfs : list of pandas.Dataframe or strings
        dataframes or csv-files to use for the matching
    labels : list of strings
        Names of the databases for the resulting dataframe
    **matchargs
        Passed to ``linkage.match``. The one-to-one selection runs once over
        the accepted links of all countries.
    """
    if config is None:
        config = get_config()

    dfs = list(map(read_csv_if_string, dfs))

    # Resolve isolated exact-EIC pairs before fuzzy matching.
    eic_matches = _match_by_eic(dfs[0], dfs[1], labels).assign(scores=1.0, located=True)

    # Remove EIC-matched rows from the fuzzy input
    remaining = [df.drop(index=eic_matches[label]) for df, label in zip(dfs, labels)]
    # Generic words count over both whole sources, not one country.
    matchargs.setdefault(
        "generic",
        generic_tokens(
            pd.concat([df.Name for df in dfs]),
            config["matching"]["generic_token_min_names"],
        ),
    )

    # Compare only the residual records; select one-to-one links once below.
    def country_link(dfs, country):
        # country_selector for both dataframes
        sel_country_b = [df["Country"] == country for df in dfs]
        # only append if country appears in both dataframes
        if all(sel.any() for sel in sel_country_b):
            return match(
                [df[sel] for df, sel in zip(dfs, sel_country_b)],
                labels,
                config=config,
                **matchargs,
            )
        else:
            return pd.DataFrame(columns=[*labels, "scores"])

    if country_wise:
        countries = config["target_countries"]
        links = [country_link(remaining, c) for c in countries]
        links = [link for link in links if not link.empty]
        if links:
            links = pd.concat(links, ignore_index=True)
        else:
            links = pd.DataFrame(columns=[*labels, "scores"])
    else:
        links = match(remaining, labels=labels, config=config, **matchargs)

    if links.empty:
        fuzzy_matches = pd.DataFrame(columns=[*labels, "scores"])
    else:
        fuzzy_matches = select_one_to_one(
            links, config["matching"]["certain_link_score"]
        )
    has_xy = [df.lat.notna() & df.lon.notna() for df in dfs]
    fuzzy_matches = fuzzy_matches.assign(
        located=has_xy[0].reindex(fuzzy_matches[labels[0]]).to_numpy(dtype=bool)
        & has_xy[1].reindex(fuzzy_matches[labels[1]]).to_numpy(dtype=bool)
    )

    # Combine disjoint exact and fuzzy pairs.
    matches = pd.concat([eic_matches, fuzzy_matches], ignore_index=True)
    return matches


def cross_matches(sets_of_pairs, labels=None):
    """
    Combine the pairwise links of several datasets into one row per plant.

    Rows of two datasets can share a plant without a direct link, through a
    row of a third dataset. Links join plants in descending score order (EIC
    links first), links between rows that both have coordinates before links
    where a row has none. A link that would give a plant two rows of one
    dataset is skipped, so every linked row ends in exactly one plant.

    Parameters
    ----------
    sets_of_pairs : list
        list of pd.Dataframe's with the index pairs of two datasets, their
        ``scores`` and optionally ``located``, as returned by
        compare_two_datasets()
    labels : list of strings
        list of names of the databases, used for specifying the order
        of the output

    """
    pairs = [m for m in sets_of_pairs if not m.empty]
    extra = ["scores", "located"]
    if labels is None:
        labels = sorted({c for m in pairs for c in m.columns if c not in extra})
    if not pairs:
        logger.warning("No matches found")
        return pd.DataFrame(columns=labels)

    edges = pd.concat(
        [
            pd.DataFrame(
                {
                    "u": [(a, i) for i in m[a]],
                    "v": [(b, j) for j in m[b]],
                    "scores": m.scores.astype(float).to_numpy(),
                    "located": (
                        m["located"].to_numpy(dtype=bool) if "located" in m else True
                    ),
                }
            )
            for m in pairs
            for a, b in [m.columns.drop(extra, errors="ignore")]
        ],
        ignore_index=True,
    ).sort_values(["located", "scores"], ascending=False, kind="stable")

    parent: dict = {}
    plants: dict = {}  # root row -> {dataset: index}

    def root(node):
        if node not in parent:
            parent[node], plants[node] = node, {node[0]: node[1]}
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for u, v in zip(edges.u, edges.v):
        ru, rv = root(u), root(v)
        if ru != rv and not plants[ru].keys() & plants[rv].keys():
            parent[rv] = ru
            plants[ru].update(plants.pop(rv))

    matches = pd.DataFrame([p for p in plants.values() if len(p) > 1])
    matches = matches.reindex(columns=labels)
    if matches.isnull().all().any():
        cols = ", ".join(matches.columns[matches.isnull().all()])
        logger.warning(f"No matches found for data source {cols}")
    return (
        matches.assign(length=matches.notna().sum(axis=1))
        .sort_values(by="length", ascending=False, kind="stable")
        .reset_index(drop=True)
        .drop("length", axis=1)
    )


def link_multiple_datasets(datasets, labels, config=None, **matchargs):
    """
    Fuzzy horizontal match of multiple databases. Returns the
    matching indices of the datasets. Compares all properties of the
    given columns ['Name','Fueltype', 'Technology', 'Country',
    'Capacity','lat', 'lon'] in order to determine the same
    powerplant in different datasets. The match is in one-to-one mode,
    that is every entry of the initial databases has maximally one
    link to the other database.  This leads to unique entries in the
    resulting dataframe.

    Parameters
    ----------
    datasets : list of pandas.Dataframe or strings
        dataframes or csv-files to use for the matching
    labels : list of strings
        Names of the databases in alphabetical order and corresponding
        order to the datasets
    """
    if config is None:
        config = get_config()

    dfs = list(map(read_csv_if_string, datasets))
    labels = [get_name(df) for df in dfs]

    combs = list(combinations(range(len(labels)), 2))

    def comp_dfs(dfs_lbs):
        logger.info("Comparing data sources `{}` and `{}`".format(*dfs_lbs[2:]))
        return compare_two_datasets(
            dfs_lbs[:2], dfs_lbs[2:], config=config, **matchargs
        )

    if parmap_processes(config) > 1:
        # Each process runs one comparison; one rapidfuzz worker per process
        # avoids oversubscribing the cores.
        matchargs.setdefault("threads", 1)
    mapargs = [[dfs[c], dfs[d], labels[c], labels[d]] for c, d in combs]
    all_matches = parmap(comp_dfs, mapargs, config=config)

    return cross_matches(all_matches, labels=labels)


def combine_multiple_datasets(datasets, labels=None, config=None, **matchargs):
    """
    Fuzzy horizontal match of multiple databases. Returns the
    matched dataframe including only the matched entries in a
    multi-indexed pandas.Dataframe. Compares all properties of the
    given columns ['Name','Fueltype', 'Technology', 'Country',
    'Capacity','lat', 'lon'] in order to determine the same
    powerplant in different datasets. The match is in one-to-one mode,
    that is every entry of the initial databases has maximally one
    link to the other database.  This leads to unique entries in the
    resulting dataframe.

    Parameters
    ----------
    datasets : list of pandas.Dataframe or strings
        dataframes or csv-files to use for the matching
    labels : list of strings
        Names of the databases in alphabetical order and corresponding
        order to the datasets
    """
    if config is None:
        config = get_config()

    def combined_dataframe(cross_matches, datasets, config):
        """
        Use this function to create a matched dataframe on base of the
        cross matches and a list of the databases. Always order the
        database alphabetically.

        Parameters
        ----------
        cross_matches : pandas.Dataframe of the matching indexes of
            the databases, created with
            powerplant_collection.cross_matches()
        datasets : list of pandas.Dataframes or csv-files in the same
            order as in cross_matches
        """
        datasets = list(map(read_csv_if_string, datasets))
        for i, data in enumerate(datasets):
            datasets[i] = data.reindex(cross_matches.iloc[:, i]).reset_index(drop=True)
        return (
            pd.concat(datasets, axis=1, keys=cross_matches.columns.tolist())
            .reorder_levels([1, 0], axis=1)
            .reindex(columns=config["target_columns"], level=0)
            .reset_index(drop=True)
        )

    crossmatches = link_multiple_datasets(datasets, labels, config=config, **matchargs)
    return combined_dataframe(crossmatches, datasets, config).reindex(
        columns=config["target_columns"], level=0
    )


def reduce_matched_dataframe(df, show_orig_names=False, config=None):
    """
    Reduce a matched dataframe to a unique set of columns. For each entry
    take the value of the most reliable data source included in that match.

    Parameters
    ----------
    df : pandas.Dataframe
        MultiIndex dataframe with the matched powerplants, as obtained from
        combined_dataframe() or match_multiple_datasets()
    """
    df = get_obj_if_Acc(df)

    if config is None:
        config = get_config()

    # define which databases are present and get their reliability_score
    sources = df.columns.levels[1]
    rel_scores = pd.Series(
        {s: config[s]["reliability_score"] for s in sources}, dtype=float
    ).sort_values(ascending=False)
    cols = config["target_columns"]
    props_for_groups = {col: "first" for col in cols}
    props_for_groups.update(
        {
            "DateRetrofit": "max",
            "DateOut": "max",
            "projectID": lambda x: dict(x.droplevel(0).dropna()),
            "EIC": collect_unique_strings,
        }
    )
    props_for_groups = pd.Series(props_for_groups)[cols].to_dict()

    # set low priority on Fueltype 'Other' and Set 'PP'
    # turn it since aggregating only possible for axis=0
    stacked = (
        df.assign(Set=lambda df: df.Set.where(df.Set != "PP"))
        .assign(Fueltype=lambda df: df.Fueltype.where(df.Fueltype != "Other"))
        .stack(1, future_stack=True)
        .reindex(rel_scores.index, level=1)
    )
    if {"lat", "lon"}.issubset(cols):
        complete_coordinates = stacked[["lat", "lon"]].notna().all(axis=1)
        coordinate_cols = ["lat", "lon"]
        if "GeopositionSource" in cols:
            coordinate_cols.append("GeopositionSource")
            provenance = stacked.GeopositionSource
            missing = provenance.isna() | provenance.map(
                lambda value: isinstance(value, (list, tuple, set)) and not value
            )
            native_sources = pd.Series(
                stacked.index.get_level_values(1), index=stacked.index
            ).map(lambda source: [source])
            stacked["GeopositionSource"] = provenance.where(~missing, native_sources)
        stacked.loc[~complete_coordinates, coordinate_cols] = np.nan
    sdf = (
        stacked.groupby(level=0)
        .agg(props_for_groups)
        # "first" gives None for an all-missing object group; NaN matches the cache
        .fillna(np.nan)
        .assign(Set=lambda df: df.Set.fillna("PP"))
        .assign(Fueltype=lambda df: df.Fueltype.fillna("Other"))
    )

    if show_orig_names:
        sdf = sdf.assign(**dict(df.Name))
    return sdf.pipe(clean_technology).reset_index(drop=True)
