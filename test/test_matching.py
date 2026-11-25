# SPDX-FileCopyrightText: Contributors to powerplantmatching <https://github.com/pypsa/powerplantmatching>
#
# SPDX-License-Identifier: MIT

from io import StringIO

import numpy as np
import pandas as pd
import pytest

from powerplantmatching.cleaning import aggregate_units
from powerplantmatching.core import get_config
from powerplantmatching.matching import (
    _match_by_eic,
    compare_two_datasets,
    cross_matches,
    reduce_matched_dataframe,
)
from powerplantmatching.utils import parse_string_to_dict


@pytest.fixture
def df_entsoe():
    """ENTSOE-like dataset with EIC codes as sets."""
    return pd.DataFrame(
        {
            "Name": ["Eemshavencentrale", "Eemscentrale", "Maasvlakte"],
            "Fueltype": ["Hard Coal", "Natural Gas", "Hard Coal"],
            "Country": ["Netherlands", "Netherlands", "Netherlands"],
            "Capacity": [1560.0, 2200.0, 1040.0],
            "EIC": [
                {"49W000000000EMSA"},
                {"49W00000000008xG", "49W00000000008xK"},
                {"49W000000000MVSQ"},
            ],
            "lat": [53.44, 53.44, 51.95],
            "lon": [6.83, 6.84, 4.03],
        }
    )


@pytest.fixture
def df_opsd():
    """OPSD-like dataset with EIC codes as sets."""
    return pd.DataFrame(
        {
            "Name": ["Eemshaven coal", "Eems gas", "Rijnmond"],
            "Fueltype": ["Hard Coal", "Natural Gas", "Natural Gas"],
            "Country": ["Netherlands", "Netherlands", "Netherlands"],
            "Capacity": [1560.0, 2200.0, 800.0],
            "EIC": [
                {"49W000000000EMSA"},
                {"49W00000000008xG"},
                set(),  # Rijnmond has no EIC
            ],
            "lat": [53.44, 53.44, 51.88],
            "lon": [6.83, 6.84, 4.50],
        }
    )


def test_eic_matching_basic(df_entsoe, df_opsd):
    """EIC matching correctly pairs plants sharing EIC codes."""
    labels = ["ENTSOE", "OPSD"]
    matches = _match_by_eic(df_entsoe, df_opsd, labels)

    # Eemshavencentrale (0) ↔ Eemshaven coal (0) via EMSA
    # Eemscentrale (1) ↔ Eems gas (1) via 008xG
    # Maasvlakte (2) and Rijnmond (2) do not match (no shared EIC)
    assert matches.to_dict("records") == [
        {"ENTSOE": 0, "OPSD": 0},
        {"ENTSOE": 1, "OPSD": 1},
    ]


@pytest.mark.parametrize(
    "codes0, codes1, expected",
    [
        pytest.param(None, [{"CODE1"}], [], id="no-eic-column"),
        pytest.param([set()], [set()], [], id="empty-sets"),
        pytest.param([None], [None], [], id="nan-only"),
        pytest.param(
            [{np.nan}, {"CODE1"}],
            [{np.nan}, {"CODE1"}],
            [{"L": 1, "R": 1}],
            id="nan-inside-sets",
        ),
    ],
)
def test_eic_matching_ignores_missing_codes(
    codes0: list | None, codes1: list, expected: list[dict[str, int]]
) -> None:
    """Missing columns, empty sets and NaN codes never produce a match."""
    df0 = pd.DataFrame({"Name": ["A", "B"][: len(codes1)]})
    if codes0 is not None:
        df0["EIC"] = codes0
    df1 = pd.DataFrame({"Name": ["X", "Y"][: len(codes1)], "EIC": codes1})

    assert _match_by_eic(df0, df1, ["L", "R"]).to_dict("records") == expected


def test_eic_matching_skips_other_fuel_groups() -> None:
    """Hemweg: OPSD tags the coal unit and the gas units with one plant EIC."""
    opsd = pd.DataFrame(
        {
            "Fueltype": ["Hard Coal", "Natural Gas"],
            "EIC": [["49W000000000045Y"], ["49W000000000045Y"]],
        },
        index=[107, 106],
    )
    entsoe = pd.DataFrame(
        {"Fueltype": ["Natural Gas"], "EIC": [["49W000000000045Y"]]}, index=[22]
    )

    matches = _match_by_eic(opsd, entsoe, ["OPSD", "ENTSOE"])

    assert matches.to_dict("records") == [{"OPSD": 106, "ENTSOE": 22}]


def test_eic_matching_one_to_one():
    """A shared scheme identifier cannot select a station arbitrarily."""
    # Plant A has {C1, C2}; Plant X has {C1}, Plant Y has {C2}
    df0 = pd.DataFrame({"Name": ["Plant A"], "EIC": [{"C1", "C2"}]})
    df1 = pd.DataFrame({"Name": ["Plant X", "Plant Y"], "EIC": [{"C1"}, {"C2"}]})

    matches = _match_by_eic(df0, df1, ["src0", "src1"])

    assert matches.empty


def test_eic_matching_non_set_values():
    """Scalar identifiers participate in the same matching as collections."""
    df0 = pd.DataFrame({"Name": ["A", "B"], "EIC": ["CODE1", {"CODE2"}]})
    df1 = pd.DataFrame({"Name": ["X", "Y"], "EIC": [{"CODE1"}, {"CODE2"}]})

    matches = _match_by_eic(df0, df1, ["L", "R"])
    assert matches.to_dict("records") == [{"L": 0, "R": 0}, {"L": 1, "R": 1}]


@pytest.mark.parametrize("codes", [["C2", "C1", "C1"], {"C1", "C2"}, "C1"])
def test_reduce_preserves_identifiers_across_sources(codes: object) -> None:
    """A higher-priority source without EICs cannot erase known identifiers."""
    columns = pd.MultiIndex.from_product(
        [["Name", "Fueltype", "Technology", "Set", "EIC"], ["ENTSOE", "GEM"]]
    )
    frame = pd.DataFrame(
        [
            [
                "Plant",
                "Plant",
                "Natural Gas",
                "Natural Gas",
                "CCGT",
                "CCGT",
                "PP",
                "PP",
                codes,
                None,
            ]
        ],
        columns=columns,
    )
    config = {
        "target_columns": ["Name", "Fueltype", "Technology", "Set", "EIC"],
        "ENTSOE": {"reliability_score": 5},
        "GEM": {"reliability_score": 6},
    }
    result = reduce_matched_dataframe(frame, config=config)
    assert result.EIC.iloc[0] == (["C1"] if isinstance(codes, str) else ["C1", "C2"])


def test_reduce_takes_datein_from_the_most_reliable_source() -> None:
    """OSM gives the Saint-Ghislain site 1959; GEM dates the CCGT 2001."""
    columns = pd.MultiIndex.from_product(
        [["Name", "Fueltype", "Technology", "Set", "DateIn"], ["GEM", "OSM"]]
    )
    row = ["Saint Ghislain"] * 2 + ["Natural Gas"] * 2 + ["CCGT"] * 2 + ["PP"] * 2
    frame = pd.DataFrame([[*row, 2001.0, 1959.0]], columns=columns)
    config = {
        "target_columns": ["Name", "Fueltype", "Technology", "Set", "DateIn"],
        "GEM": {"reliability_score": 7},
        "OSM": {"reliability_score": 3},
    }

    assert reduce_matched_dataframe(frame, config=config).DateIn.tolist() == [2001.0]


def test_eic_matching_lists_and_ambiguous_scheme() -> None:
    left = pd.DataFrame({"EIC": [["C1", "C2"], ["SCHEME"]]}, index=[10, 20])
    right = pd.DataFrame({"EIC": [["C1"], ["SCHEME"], ["SCHEME"]]}, index=[30, 40, 50])
    matches = _match_by_eic(left, right, ["A", "B"])
    assert matches.to_dict("records") == [{"A": 10, "B": 30}]


def test_eic_matching_rejects_duplicate_index() -> None:
    left = pd.DataFrame({"EIC": [["C1"], ["C2"]]}, index=[0, 0])
    right = pd.DataFrame({"EIC": [["C1"]]})
    with pytest.raises(ValueError, match="unique index"):
        _match_by_eic(left, right, ["A", "B"])


@pytest.mark.parametrize(
    "codes, expected",
    [(["C2", "C1", "C1", None, np.nan, "", 42], ["C1", "C2"]), (None, [])],
)
def test_aggregate_identifiers_survive_cache_roundtrip(
    codes: object, expected: list[str]
) -> None:
    """Unit aggregation and cached reload retain the same usable identifiers."""
    config = get_config()
    units = pd.DataFrame(
        [
            {
                "Name": "Alpha Plant",
                "Fueltype": "Natural Gas",
                "Technology": "CCGT",
                "Set": "PP",
                "Country": "Netherlands",
                "Capacity": 100.0,
                "lat": 53.0,
                "lon": 6.0,
                "EIC": codes,
                "projectID": "unit-1",
            }
        ]
    ).reindex(columns=config["target_columns"])
    aggregated = aggregate_units(units, dataset_name="test", config=config)
    assert aggregated.EIC.iloc[0] == expected
    cached = pd.read_csv(StringIO(aggregated.to_csv(index=False)))
    restored = parse_string_to_dict(cached, ["EIC", "GeopositionSource"])
    assert restored.EIC.iloc[0] == expected
    assert restored.GeopositionSource.iloc[0] == ["test"]


def test_cross_matches_keeps_every_linked_row_once() -> None:
    """Onyx Maasvlakte: GEM, BEYONDCOAL and OSM link pairwise, while the
    coordinate-less ENTSOE unit also links GEM Nijmegen. The conflicting
    chain must not drop the Onyx rows from the matched set."""
    gem_beyondcoal = pd.DataFrame(
        {"BEYONDCOAL": [11, 12], "GEM": [1, 2], "scores": [0.97, 0.99]}
    )
    gem_osm = pd.DataFrame({"GEM": [1], "OSM": [21], "scores": [0.98]})
    beyondcoal_osm = pd.DataFrame({"BEYONDCOAL": [11], "OSM": [21], "scores": [0.97]})
    beyondcoal_entsoe = pd.DataFrame(
        {"BEYONDCOAL": [11], "ENTSOE": [31], "scores": [0.9]}
    )
    entsoe_gem = pd.DataFrame({"ENTSOE": [31], "GEM": [2], "scores": [0.95]})
    labels = ["BEYONDCOAL", "ENTSOE", "GEM", "OSM"]

    out = cross_matches(
        [gem_beyondcoal, gem_osm, beyondcoal_osm, beyondcoal_entsoe, entsoe_gem],
        labels=labels,
    )

    plants = {frozenset(row.dropna().items()) for _, row in out.iterrows()}
    assert plants == {
        frozenset({("BEYONDCOAL", 11), ("GEM", 1), ("OSM", 21)}),
        frozenset({("BEYONDCOAL", 12), ("ENTSOE", 31), ("GEM", 2)}),
    }


def test_cross_matches_prefers_located_links_in_a_conflict() -> None:
    """GPD lists Maxima twice ('Flevo' 999 MW, 'Maxima' 880 MW). The exact
    name ties GPD 'Flevo' to the coordinate-less ENTSOE 'Flevo' at 0.998; the
    located GEM-OPSD link (0.95) must still join GEM Maxima to the plant."""
    opsd_entsoe = pd.DataFrame(
        {"OPSD": [1], "ENTSOE": [2], "scores": [1.0], "located": [True]}
    )
    gem_gpd = pd.DataFrame(
        {"GEM": [3], "GPD": [4], "scores": [0.9997], "located": [True]}
    )
    gpd_entsoe = pd.DataFrame(
        {"GPD": [5], "ENTSOE": [2], "scores": [0.998], "located": [False]}
    )
    gem_opsd = pd.DataFrame(
        {"GEM": [3], "OPSD": [1], "scores": [0.95], "located": [True]}
    )

    out = cross_matches([opsd_entsoe, gem_gpd, gpd_entsoe, gem_opsd])

    assert out.to_dict("records") == [{"ENTSOE": 2, "GEM": 3, "GPD": 4, "OPSD": 1}]


def test_eic_pairs_are_removed_before_python_fuzzy_matching() -> None:
    base = {
        "Fueltype": "Natural Gas",
        "Technology": "CCGT",
        "Country": "Netherlands",
        "Capacity": 100.0,
        "lat": 53.0,
        "lon": 6.0,
    }
    left = pd.DataFrame(
        [
            {**base, "Name": "Alpha", "EIC": ["C1"]},
            {**base, "Name": "Beta Plant", "EIC": []},
        ],
        index=[10, 20],
    )
    right = pd.DataFrame(
        [
            {**base, "Name": "Unrelated Registry Name", "lat": 51.0, "EIC": ["C1"]},
            {**base, "Name": "Beta Plant", "EIC": []},
        ],
        index=[30, 40],
    )
    result = compare_two_datasets([left, right], ["A", "B"])
    assert set(map(tuple, result[["A", "B"]].to_numpy())) == {(10, 30), (20, 40)}


def test_ludwigshafen_gud_sud_links_once_unit_type_words_are_generic() -> None:
    """OPSD 'Sud Gt' and the ENTSOE unit 'Sued Gud' (no coordinate) are
    Ludwigshafen GuD Sued. 'Gt' and 'Gud' name a kind of unit, so only 'Sud'
    and 'Sued' should count toward the name coverage. They count as generic
    across all countries of the sources, though each occurs once in Germany."""
    gas = {"Fueltype": "Natural Gas", "Technology": "CCGT", "Capacity": 980.0}
    hydro = {"Fueltype": "Hydro", "Technology": "Run-Of-River", "Capacity": 5.0}
    xy = {"lat": 49.5, "lon": 8.4}
    left = pd.DataFrame(
        [
            {**gas, **xy, "Name": "Sud Gt", "Country": "Germany"},
            {**hydro, **xy, "Name": "Nord Gt", "Country": "Netherlands"},
            {**hydro, **xy, "Name": "West Gt", "Country": "Netherlands"},
        ],
        index=[10, 11, 12],
    )
    no_xy = {"lat": np.nan, "lon": np.nan}
    right = pd.DataFrame(
        [
            {**gas, **no_xy, "Name": "Sued Gud", "Country": "Germany"},
            {**hydro, **no_xy, "Name": "Ost Gud", "Country": "Netherlands"},
            {**hydro, **no_xy, "Name": "Mitte Gud", "Country": "Netherlands"},
        ],
        index=[20, 21, 22],
    )
    config = get_config()
    config = {
        **config,
        "target_countries": ["Germany", "Netherlands"],
        "matching": {**config["matching"], "generic_token_min_names": 3},
    }

    result = compare_two_datasets([left, right], ["OPSD", "ENTSOE"], config=config)

    assert (10, 20) in set(map(tuple, result[["OPSD", "ENTSOE"]].to_numpy()))


def test_coordinate_pair_and_provenance_follow_the_same_source() -> None:
    columns = pd.MultiIndex.from_product(
        [
            [
                "Name",
                "Fueltype",
                "Technology",
                "Set",
                "lat",
                "lon",
                "GeopositionSource",
            ],
            ["ENTSOE", "GEM"],
        ]
    )
    frame = pd.DataFrame(
        [
            [
                "Plant",
                "Plant",
                "Natural Gas",
                "Natural Gas",
                "CCGT",
                "CCGT",
                "PP",
                "PP",
                53.0,
                52.0,
                6.0,
                np.nan,
                ["JRC@1.00:eic_p"],
                ["GEM"],
            ]
        ],
        columns=columns,
    )
    config = {
        "target_columns": list(columns.levels[0]),
        "ENTSOE": {"reliability_score": 5},
        "GEM": {"reliability_score": 6},
    }
    reduced = reduce_matched_dataframe(frame, config=config)
    assert reduced[["lat", "lon"]].iloc[0].tolist() == [53.0, 6.0]
    assert reduced.GeopositionSource.iloc[0] == ["JRC@1.00:eic_p"]
