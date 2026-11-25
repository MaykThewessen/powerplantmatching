# SPDX-FileCopyrightText: Contributors to powerplantmatching <https://github.com/pypsa/powerplantmatching>
#
# SPDX-License-Identifier: MIT

import numpy as np
import pandas as pd
import pytest

from powerplantmatching.cleaning import (
    aggregate_units,
    clean_name,
    clean_technology,
    gather_and_replace,
    gather_specifications,
)
from powerplantmatching.core import get_config

TEST_DATA = {
    "Name": [
        "Powerplant",
        "an hydro powerplant",
        " another    powerplant with whitespaces",
        " Power II coalition",
        " Kraftwerk Besonders besonders '2' CHP",
    ],
    "Fueltype": [
        "",
        "Run of-River",
        "OCGT",
        "Nuclear Power",
        "",
    ],
    "Technology": [
        "Natural Gas",
        "Run of-River",
        "",
        " Nuclear",
        "",
    ],
    "Set": [
        np.nan,
        "",
        "",
        "Powerplant",
        "",
    ],
}


@pytest.fixture
def data():
    data = pd.DataFrame(TEST_DATA)
    return data


def test_gather_and_replace(data):
    mapping = {
        "Nuclear": ["nuclear"],
        "Natural Gas": ["natural gas", "ocgt"],
        "Hydro": "",
    }
    res = gather_and_replace(data, mapping)
    assert res[0] == "Natural Gas"
    assert res[1] == "Hydro"
    assert res[2] == "Natural Gas"
    assert res[3] == "Nuclear"

    # test overwrite
    mapping = {"Nuclear": "", "Coal": "(?i)Coalition"}
    res = gather_and_replace(data, mapping)
    assert res[3] == "Coal"


def test_gather_specifications(data):
    res = gather_specifications(data)
    assert res.Fueltype[0] == "Natural Gas"
    assert res.Fueltype[1] == "Hydro"
    assert res.Fueltype[2] == "Natural Gas"
    assert res.Fueltype[3] == "Nuclear"
    assert res.Technology[2] == "OCGT"
    assert np.isnan(res.Technology[4])
    assert res.Set[4] == "CHP"


@pytest.mark.parametrize(
    "name, fueltype, technology, expected",
    [
        pytest.param("Zelzate Tj", "Oil", None, "OCGT", id="zelzate-turbojet"),
        pytest.param(
            "Angleur Tg", "Natural Gas", "Gas turbine", "OCGT", id="angleur-gas-turbine"
        ),
        pytest.param(
            "Centrale Roca", "Natural Gas", "Combined cycle", "CCGT", id="roca-ccgt"
        ),
        pytest.param(
            "Hemweg Ccgt Chp",
            "Natural Gas",
            "Steam Turbine",
            "CCGT",
            id="hemweg-9-ccgt",
        ),
        pytest.param("Velsen", "Natural Gas", None, None, id="velsen-fuel-only"),
    ],
)
def test_gather_specifications_technology(name, fueltype, technology, expected):
    df = pd.DataFrame(
        {
            "Name": [name],
            "Fueltype": [fueltype],
            "Technology": [technology],
            "Set": [""],
        }
    )
    res = gather_specifications(df)
    assert res.Technology[0] == expected if expected else pd.isna(res.Technology[0])


def test_clean_technology_keeps_combustion_engines():
    df = pd.DataFrame({"Technology": ["Combustion Engine", "Combined cycle"]})
    assert clean_technology(df).Technology.tolist() == ["Combustion Engine", "CCGT"]


def test_clean_name(data):
    res = clean_name(data)
    assert res.Name[0] == "Powerplant"
    assert res.Name[1] == "An Powerplant"
    assert res.Name[2] == "Another Powerplant With Whitespaces"
    assert res.Name[3] == "Coalition"
    assert res.Name[4] == "Besonders Chp"


@pytest.mark.parametrize(
    "fueltype, with_blocks, n_plants",
    [
        ("Hard Coal", ["Nuclear"], 1),
        ("Nuclear", ["Nuclear"], 2),
        ("Nuclear", [], 1),
    ],
)
def test_aggregate_units(fueltype, with_blocks, n_plants):
    config = get_config()
    config["clean_name"]["fueltypes_with_blocks"] = with_blocks
    df = pd.DataFrame(
        {
            "Name": "Kraftwerk Musterstadt",
            "Fueltype": [fueltype, fueltype],
            "Country": "Germany",
            "Capacity": 400.0,
            "lat": 51.0,
            "lon": 10.0,
        }
    ).reindex(columns=config["target_columns"])
    res = aggregate_units(df, dataset_name="GCPT", config=config)
    assert len(res) == n_plants


def test_aggregate_units_keeps_retired_units_apart():
    """Maasvlakte: GEM lists MV1 and MV2 (retired 2017) with MPP3 (2016)."""
    config = get_config()
    df = pd.DataFrame(
        {
            "Name": "Maasvlakte Uniper",
            "Fueltype": "Hard Coal",
            "Country": "Netherlands",
            "Capacity": [603.0, 603.0, 1100.0],
            "DateIn": [1988.0, 1987.0, 2016.0],
            "DateOut": [2017.0, 2017.0, np.nan],
            "lat": 51.9587,
            "lon": 4.0272,
            "projectID": ["G100000106536", "G100000106537", "G100000106534"],
        }
    ).reindex(columns=config["target_columns"])

    res = aggregate_units(df, dataset_name="GEM", config=config)

    date_out = res.set_index("Capacity").DateOut
    assert sorted(date_out.index) == [1100.0, 1206.0]
    assert date_out[1206.0] == 2017.0 and pd.isna(date_out[1100.0])
