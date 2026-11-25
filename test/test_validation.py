# SPDX-FileCopyrightText: Contributors to powerplantmatching <https://github.com/pypsa/powerplantmatching>
#
# SPDX-License-Identifier: MIT

import logging

import numpy as np
import pandas as pd

from powerplantmatching.core import get_config
from powerplantmatching.validation import validate


def test_validation_reports_the_known_defects(caplog):
    """Onyx Maasvlakte in two rows, Amer coal and biomass in one matched row,
    the ENTSOE Eemshaven coal unit on no row; Velsen 3 km from IJmuiden and the
    two GEM units of Knapsack on one site are fine."""
    config = get_config()
    plants = pd.DataFrame(
        {
            "Name": [
                "Maasvlakte Onyx",
                "Onyx Centrale Rotterdam",
                "Velsen",
                "Ijmuiden",
                "Knapsack Gt",
                "Knapsack Dampfturbine",
            ],
            "Fueltype": ["Hard Coal", "Hard Coal"] + ["Natural Gas"] * 4,
            "Country": "Netherlands",
            "Capacity": [800.0, 736.0, 820.0, 144.0, 270.0, 160.0],
            "DateOut": np.nan,
            "lat": [51.94394, 51.94431, 52.4723, 52.4500, 50.8640, 50.8641],
            "lon": [4.07173, 4.07166, 4.6329, 4.6000, 6.8430, 6.8431],
            "projectID": [
                {"GEM": {"G100000106535"}},
                {"OSM": {"OSM_plant:way/608602718"}},
                {"GEM": {"G1"}, "ENTSOE": {"49W000000000046W"}},
                {"GEM": {"G2"}},
                {"GEM": {"G3"}, "OPSD": {"O3"}},
                {"GEM": {"G4"}},
            ],
        }
    )
    matched = pd.DataFrame(
        [
            [
                "Amer",
                "Amer",
                "Netherlands",
                "Netherlands",
                "Hard Coal",
                "Solid Biomass",
                701.0,
                631.0,
            ]
        ],
        columns=pd.MultiIndex.from_product(
            [["Name", "Country", "Fueltype", "Capacity"], ["GEM", "ENTSOE"]]
        ),
    )
    entsoe = pd.DataFrame(
        {
            "projectID": ["49W000000000046W", "49W000000000066Q"],
            "Country": "Netherlands",
            "Capacity": [869.0, 1580.0],
        }
    )

    with caplog.at_level(logging.WARNING, logger="powerplantmatching.validation"):
        found = validate(plants, matched, entsoe, config)

    close, mixed, unlinked = found.values()
    assert close[["Name", "other"]].values.tolist() == [
        ["Maasvlakte Onyx", "Onyx Centrale Rotterdam"]
    ]
    assert mixed.Name.tolist() == ["Amer"]
    assert unlinked.projectID.tolist() == ["49W000000000066Q"]
    assert len(caplog.records) == 3
