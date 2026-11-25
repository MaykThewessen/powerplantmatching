# SPDX-FileCopyrightText: Contributors to powerplantmatching <https://github.com/pypsa/powerplantmatching>
#
# SPDX-License-Identifier: MIT

import numpy as np
import pandas as pd
import pytest

from powerplantmatching import linkage as lk
from powerplantmatching.core import get_config

BASE = {
    "Name": "Alpha Power Station",
    "Fueltype": "Hard Coal",
    "Technology": "Steam Turbine",
    "Country": "Germany",
    "Capacity": 100.0,
    "lat": 51.0,
    "lon": 7.0,
}
KM_IN_DEGREES = 1 / 111.19


def record(**overrides: object) -> dict[str, object]:
    return {**BASE, **overrides}


def frame(
    records: list[dict[str, object]], index: list[int] | None = None
) -> pd.DataFrame:
    return pd.DataFrame(records, index=index)


def scores_of(left: pd.DataFrame, right: pd.DataFrame) -> pd.DataFrame:
    return lk.match([left, right], threshold=0.0)


@pytest.fixture
def left() -> pd.DataFrame:
    return frame(
        [
            record(),
            record(
                Name="Beta Hydro", Fueltype="Hydro", Capacity=40.0, lat=48.0, lon=11.0
            ),
        ]
    )


@pytest.fixture
def right(left: pd.DataFrame) -> pd.DataFrame:
    df = left.copy()
    df.loc[0, "Name"] = "Alpha Power Stn"
    df.loc[1, "Capacity"] = 41.0
    return df


def test_links_near_duplicates_and_reports_scores(
    left: pd.DataFrame, right: pd.DataFrame
) -> None:
    out = lk.match([left, right], labels=["one", "two"])

    assert list(out.columns) == ["one", "two", "scores"]
    assert out["scores"].between(0, 1).all()
    assert set(zip(out["one"], out["two"])) == {(0, 0), (1, 1)}


@pytest.mark.parametrize(
    "overrides, linked",
    [
        pytest.param({"Name": "Alpha Power Stn"}, True, id="near-duplicate-name"),
        pytest.param(
            {
                "Name": "Gamma Nuclear",
                "Fueltype": "Nuclear",
                "Country": "France",
                "Capacity": 900.0,
                "lat": 45.0,
                "lon": 2.0,
            },
            False,
            id="unrelated-record",
        ),
        pytest.param(
            {"Name": "Alpha Works", "Fueltype": "Nuclear", "Country": "France"},
            False,
            id="fueltype-and-country-differ",
        ),
        pytest.param(
            {"Name": "Delta Works", "Capacity": 5000.0},
            False,
            id="different-name-and-50x-capacity-at-identical-position",
        ),
        pytest.param(
            {"Name": "Alpha Works", "lat": 51.0 + 10 * KM_IN_DEGREES},
            False,
            id="10-km-apart",
        ),
    ],
)
def test_dissimilar_records_are_rejected(
    overrides: dict[str, object], linked: bool
) -> None:
    out = lk.match([frame([record()]), frame([record(**overrides)])])

    assert out.empty != linked


@pytest.mark.parametrize(
    "first, second",
    [("Kozloduy 1", "Kozloduy 5"), ("Doel 1", "Doel 4"), ("Neurath", "Neurath F")],
)
def test_units_of_one_station_stay_separate(first: str, second: str) -> None:
    """Units share site, fueltype and technology -- only the designator separates them."""
    unit = record(Name=first, Capacity=440.0)
    other = record(Name=second, Capacity=1040.0)

    assert lk.match(frame([unit, other], index=[0, 1])).empty


def test_linkage_prefers_the_matching_unit() -> None:
    """Across sources the 1:1 reduction, not the threshold, resolves sibling units."""
    left = frame([record(Name="Kozloduy 1", Capacity=440.0)])
    right = frame(
        [
            record(Name="Kozloduy 5", Capacity=1040.0),
            record(Name="Kozloduy 1", Capacity=440.0),
        ]
    )

    out = lk.match([left, right], singlematch=True)

    assert list(out["two"]) == [1]


def test_name_matching_ignores_word_order() -> None:
    """Reordered names must still link, even 10 km apart -- token set, not plain ratio."""
    reordered = record(Name="Station Alpha Power", lat=51.0 + 10 * KM_IN_DEGREES)

    out = lk.match([frame([record()]), frame([reordered])])

    assert len(out) == 1


@pytest.mark.parametrize(
    "counterpart", [np.nan, "", "Hard Coal"], ids=["nan", "empty", "present"]
)
def test_missing_categorical_is_neutral_not_a_bonus(counterpart: object) -> None:
    """A field missing on one side must not score better or worse than any counterpart."""
    reference = scores_of(
        frame([record(Fueltype=np.nan)]), frame([record(Name="Alpha Power")])
    )

    out = scores_of(
        frame([record(Fueltype=np.nan)]),
        frame([record(Name="Alpha Power", Fueltype=counterpart)]),
    )

    assert out["scores"].to_list() == reference["scores"].to_list()


@pytest.mark.parametrize(
    "missing",
    [{"lat": np.nan, "lon": np.nan}, {"Capacity": np.nan}],
    ids=["geo", "capacity"],
)
def test_missing_numeric_fields_do_not_block_a_link(missing: dict[str, float]) -> None:
    out = lk.match(
        [frame([record(**missing)]), frame([record(Name="Alpha Power", **missing)])]
    )

    assert len(out) == 1


@pytest.mark.parametrize(
    "gem_name, entsoe_name, linked",
    [
        pytest.param("Enecogen", "Enecogen", True, id="enecogen-vs-entsoe-enecogen"),
        pytest.param("Enecogen", "Flevo", False, id="enecogen-vs-entsoe-flevo"),
        pytest.param(
            "Magnum Eemshaven", "Eemshaven", True, id="magnum-vs-entsoe-eemshaven"
        ),
    ],
)
def test_link_without_coordinate_needs_a_strong_name(
    gem_name: str, entsoe_name: str, linked: bool
) -> None:
    """ENTSOE units have no coordinate; capacity and fuel alone linked the
    Maxima unit 'Flevo' (907 MW) to the GEM Enecogen row (870 MW). A name that
    lies inside the other (Magnum's ENTSOE unit 'Eemshaven') is evidence."""
    gem = frame([record(Name=gem_name, Fueltype="Natural Gas", Capacity=870.0)])
    entsoe = frame(
        [
            record(
                Name=entsoe_name,
                Fueltype="Natural Gas",
                Capacity=907.0,
                lat=np.nan,
                lon=np.nan,
            )
        ]
    )

    assert lk.match([gem, entsoe]).empty != linked


def test_gud_does_not_link_to_gud_on_generic_words_alone() -> None:
    """OPSD 'Gud' and an ENTSOE unit 'Gud' (no coordinate) are two German
    plants with different EICs. A name made of a generic word only ('Gud',
    held by many names) is no evidence, however equal the names are."""
    gas = {"Fueltype": "Natural Gas", "Capacity": 400.0}
    no_xy = {"lat": np.nan, "lon": np.nan}
    opsd = frame(
        [record(Name="Gud", **gas)]
        + [record(Name=f"{n} Gud", Fueltype="Hydro") for n in ("Nord", "Ost")]
    )
    entsoe = frame([record(Name="Gud", **gas, **no_xy)])
    config = get_config()
    config = {
        **config,
        "matching": {**config["matching"], "generic_token_min_names": 3},
    }

    assert lk.match([opsd, entsoe], config=config).empty


@pytest.mark.parametrize("singlematch, expected", [(True, 1), (False, 2)])
def test_singlematch_keeps_only_the_best_candidate(
    singlematch: bool, expected: int
) -> None:
    left = frame([record()])
    right = frame(
        [record(Capacity=130.0), record(Name="Alpha Power Stn")], index=[7, 8]
    )

    out = lk.match([left, right], singlematch=singlematch)

    assert len(out) == expected
    assert out.loc[out["scores"].idxmax(), "two"] == 7


def test_linkage_returns_index_labels_not_positions() -> None:
    left = frame(
        [record(), record(Name="Beta Hydro", Fueltype="Hydro", lat=48.0, lon=11.0)],
        index=[10, 20],
    )
    right = frame(
        [record(Name="Beta Hydro", Fueltype="Hydro", lat=48.0, lon=11.0), record()],
        index=[7, 8],
    )

    out = lk.match([left, right])

    assert set(zip(out["one"], out["two"])) == {(10, 8), (20, 7)}


def test_dedup_returns_index_labels_not_positions() -> None:
    df = frame(
        [
            record(),
            record(Name="Alpha Power Stn"),
            record(Name="Beta Hydro", Fueltype="Hydro", lat=48.0, lon=11.0),
        ],
        index=[10, 20, 30],
    )

    out = lk.match(df)

    assert set(zip(out["one"], out["two"])) == {(10, 20), (20, 10)}


@pytest.mark.parametrize(
    "kwargs", [{"showmatches": True}, {"singlmatch": True}, {"n_jobs": 2}]
)
def test_unknown_keyword_fails_fast(
    left: pd.DataFrame, kwargs: dict[str, object]
) -> None:
    with pytest.raises(TypeError):
        lk.match(left, **kwargs)


def test_geo_contributes_nothing_beyond_the_cutoff() -> None:
    near = scores_of(
        frame([record()]), frame([record(lat=51.0 + 4 * KM_IN_DEGREES)])
    ).at[0, "scores"]
    beyond = scores_of(
        frame([record()]), frame([record(lat=51.0 + 5.1 * KM_IN_DEGREES)])
    ).at[0, "scores"]
    far = scores_of(
        frame([record()]), frame([record(lat=51.0 + 50 * KM_IN_DEGREES)])
    ).at[0, "scores"]

    assert beyond == far
    assert beyond < near


def test_dedup_returns_reciprocal_pairs_for_duplicates_only() -> None:
    df = frame(
        [
            record(),
            record(),
            record(
                Name="Beta Hydro",
                Fueltype="Hydro",
                Technology="Run-Of-River",
                Capacity=40.0,
                lat=48.0,
                lon=11.0,
            ),
        ]
    )

    out = lk.match(df, labels=["one", "two"])

    assert list(out.columns) == ["one", "two"]
    forward = set(zip(out["one"], out["two"]))
    assert forward == {(0, 1), (1, 0)}


def test_dedup_ignores_technology_that_is_missing_on_both_sides() -> None:
    """aggregate_units fills missing strings with "" -- that must not count as agreement."""
    blank = frame(
        [
            record(Technology=""),
            record(
                Name="Delta Works",
                Technology="",
                Capacity=5000.0,
                lat=51.0 + 10 * KM_IN_DEGREES,
            ),
        ]
    )

    out = lk.match(blank)

    assert out.empty


@pytest.mark.parametrize("block_cells", [1, 3, 2_000_000])
def test_results_are_invariant_to_row_blocking(
    monkeypatch: pytest.MonkeyPatch, block_cells: int
) -> None:
    df = frame(
        [
            record(),
            record(Name="Alpha Power Stn"),
            record(Name="Alpha Power Station"),
            record(Name="Beta Hydro", Fueltype="Hydro", lat=48.0, lon=11.0),
        ],
        index=[10, 20, 30, 40],
    )
    dedup_reference, linkage_reference = lk.match(df), lk.match([df, df.iloc[::-1]])

    monkeypatch.setattr(lk, "BLOCK_CELLS", block_cells)

    assert lk.match(df).equals(dedup_reference)
    assert lk.match([df, df.iloc[::-1]]).equals(linkage_reference)


def test_scores_are_pinned_across_row_blocks(
    monkeypatch: pytest.MonkeyPatch, left: pd.DataFrame, right: pd.DataFrame
) -> None:
    """Exact scores guard refactors of the comparators and the block loop."""
    monkeypatch.setattr(lk, "BLOCK_CELLS", 1)

    out = scores_of(left, right)

    assert out.scores.to_list() == [0.9959109530990096, 0.9996611995315136]


def test_matching_settings_come_from_the_config(
    left: pd.DataFrame, right: pd.DataFrame
) -> None:
    config = get_config()
    strict = {**config, "matching": {**config["matching"], "linkage_threshold": 1.0}}

    assert len(lk.match([left, right], config=config)) == 2
    assert lk.match([left, right], config=strict).empty


def test_empty_input_returns_empty_links(left: pd.DataFrame) -> None:
    out = lk.match([left, left.iloc[0:0]], labels=["one", "two"])

    assert out.empty
    assert list(out.columns) == ["one", "two", "scores"]


def test_scores_and_acceptance_are_symmetric() -> None:
    left = frame([record(Name="Alpha Alpho", lat=53.0)])
    right = frame([record(Name="Alpha Power", lat=53.028)])
    forward = scores_of(left, right)
    reverse = scores_of(right, left)
    np.testing.assert_allclose(forward.scores, reverse.scores, rtol=0, atol=1e-12)
    assert lk.match([left, right]).empty == lk.match([right, left]).empty


def test_singlematch_uses_global_one_to_one_assignment() -> None:
    left = frame([record(), record(Name="Alpha Power Stn")], index=[10, 20])
    right = frame([record(), record(Name="Alpha Station Power")], index=[30, 40])
    forward = lk.match([left, right], labels=["A", "B"], singlematch=True)
    reverse = lk.match(
        [right.iloc[::-1], left.iloc[::-1]], labels=["B", "A"], singlematch=True
    )
    assert forward.A.is_unique and forward.B.is_unique
    assert len(forward) == 2
    assert set(map(tuple, forward[["A", "B"]].to_numpy())) == set(
        map(tuple, reverse[["A", "B"]].to_numpy())
    )


def test_deduplication_does_not_depend_on_row_order() -> None:
    units = frame(
        [record(Name="Alpha Alpho"), record(Name="Alpha Power")], index=[10, 20]
    )
    forward = lk.match(units)
    reverse = lk.match(units.iloc[::-1])
    assert set(map(tuple, forward.to_numpy())) == set(map(tuple, reverse.to_numpy()))


def test_duplicate_index_cannot_collapse_fuzzy_matches() -> None:
    units = frame([record(), record(Name="Beta Plant")], index=[0, 0])
    with pytest.raises(ValueError, match="unique index"):
        lk.match([units, units], singlematch=True)


def test_fuzzy_selection_maximizes_total_score() -> None:
    links = pd.DataFrame(
        {
            "A": [10, 10, 20, 20],
            "B": [30, 40, 30, 40],
            "scores": [0.99, 0.98, 0.97, 0.86],
        }
    )
    expected = {(10, 40), (20, 30)}
    assert (
        set(map(tuple, lk.select_one_to_one(links)[["A", "B"]].to_numpy())) == expected
    )
    reversed_links = links.iloc[::-1][["B", "A", "scores"]]
    assert (
        set(map(tuple, lk.select_one_to_one(reversed_links)[["A", "B"]].to_numpy()))
        == expected
    )


def test_certain_link_is_fixed_before_the_total_score() -> None:
    """Maximising the total took GEM Velsen-ENTSOE Enecogen (0.92) and GEM
    Enecogen-ENTSOE Flevo (0.91) over GEM Enecogen-ENTSOE Enecogen (0.9985)."""
    links = pd.DataFrame(
        {
            "GEM": ["Velsen", "Enecogen", "Enecogen"],
            "ENTSOE": ["Enecogen", "Flevo", "Enecogen"],
            "scores": [0.92, 0.91, 0.9985],
        }
    )
    certain = get_config()["matching"]["certain_link_score"]

    chosen = lk.select_one_to_one(links, certain)

    assert set(zip(chosen.GEM, chosen.ENTSOE)) == {("Enecogen", "Enecogen")}


@pytest.mark.parametrize(
    "left_fuel, right_fuel, linked",
    [
        pytest.param("Natural Gas", "Wind", False, id="velsen-gas-vs-gpd-wind"),
        pytest.param("Hard Coal", "Natural Gas", False, id="eemshaven-coal-vs-magnum"),
        pytest.param("Hard Coal", "Solid Biomass", False, id="amer-coal-vs-biomass"),
        pytest.param("Natural Gas", "Other", True, id="claus-gas-vs-other"),
        pytest.param("Waste", "Solid Biomass", True, id="waste-vs-bioenergy"),
        pytest.param("Hard Coal", "", True, id="missing-fuel-blocks-nothing"),
    ],
)
def test_fuel_groups_decide_whether_rows_can_link(
    left_fuel: str, right_fuel: str, linked: bool
) -> None:
    """Incompatible fuel groups are never scored; compatible ones are, and
    the soft Fueltype field then weighs the disagreement."""
    left = frame([record(Name="Velsen", Fueltype=left_fuel)])
    right = frame([record(Name="Velsen", Fueltype=right_fuel)])
    units = frame([*left.to_dict("records"), *right.to_dict("records")])

    assert scores_of(left, right).empty != linked
    assert lk.match(units, threshold=0.0).empty != linked
