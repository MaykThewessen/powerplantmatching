<!--
SPDX-FileCopyrightText: 2025 Contributors to powerplantmatching <https://github.com/pypsa/powerplantmatching>

SPDX-License-Identifier: MIT
-->

# Make your own configuration

You have the option to easily manipulate the resulting data by modifying the global configuration. Just save the [config.yaml file](https://github.com/PyPSA/powerplantmatching/blob/master/powerplantmatching/package_data/config.yaml) as `~/.powerplantmatching_config.yaml` manually or for Linux users:

```bash
wget -O ~/.powerplantmatching_config.yaml https://raw.githubusercontent.com/PyPSA/powerplantmatching/master/powerplantmatching/package_data/config.yaml
```

and change the `.powerplantmaching_config.yaml` file according to your wishes. Thereby you can:

- determine the global set of **countries** and **fueltypes**
- determine which data sources to combine and which data sources should completely be contained in the final dataset
- individually filter data sources via [`pandas.DataFrame.query`](http://pandas.pydata.org/pandas-docs/stable/indexing.html#the-query-method) statements set as an argument of data source name. See the default [config.yaml file](https://github.com/PyPSA/powerplantmatching/blob/master/powerplantmatching/package_data/config.yaml) as an example

Optionally you can:

- add your ENTSOE security token to the `.powerplantmaching_config.yaml` file. To enable updating the ENTSOE data by yourself. The token can be obtained by following section 2 of the [RESTful API documentation](https://transparency.entsoe.eu/content/static_content/Static%20content/web%20api/Guide.html#_authentication_and_authorisation) of the ENTSOE-E Transparency platform.
- add your Google API key to the config.yaml file to enable geoparsing. The key can be obtained by following the [instructions](https://developers.google.com/maps/documentation/geocoding/get-api-key).

## Matching settings

The `matching` block tunes the record linkage in `powerplantmatching.linkage.match`. It links two sources and aggregates the units of one source. Each compared field maps its similarity in [0, 1] onto a `[low, high]` probability range and updates a belief that starts at 0.5, in the listed order. A pair is accepted when the belief reaches the threshold. A custom config file replaces the whole `matching` block, so copy all its keys.

| Key | Default | Meaning |
|---|---|---|
| `linkage_threshold` | 0.85 | Acceptance probability for links between two sources |
| `linkage_fields` | Name, Fueltype, Country, Capacity, geo | `[low, high]` bounds per field when linking two sources |
| `dedup_threshold` | 0.96 | Acceptance probability for duplicate units within one source |
| `dedup_fields` | Name, Fueltype, Technology, Country, Capacity, geo | `[low, high]` bounds per field when aggregating units |
| `geo_max_distance_m` | 5000.0 | Distance in metres at which the geo similarity falls to zero |
| `min_name_coverage_without_geo` | 0.85 | A pair where one side has no coordinate links only when the tokens of the shorter name match the other name to at least this share (`linkage.name_coverage`). EIC links are not affected |
| `generic_token_min_names` | 15 | Words held by at least this many distinct names of the linked sources (all countries) do not count toward that name coverage; a name of such words only covers nothing |
| `certain_link_score` | 0.99 | The one-to-one selection fixes links at or above this score first, best first, then assigns the rest for the maximum total score |
| `fuel_groups` | gas, oil and other; hard coal and lignite; biomass, biogas and waste | Fuel families. Rows of different groups never link, between sources (EIC links included) or within one. A fuel type outside every group is a group of its own |

Field names are `Name`, `Fueltype`, `Technology`, `Country`, `Capacity` and `geo` (the `lat`/`lon` pair).

## Source settings

| Key | Default | Meaning |
|---|---|---|
| `GCPT.mothballed_retirement_year`, `GGPT.mothballed_retirement_year` | 2024 | Retirement year assumed for mothballed coal, gas and oil units without a retirement date |
| `JRC_PPDB_OPEN.member` | `JRC_OPEN_UNITS.csv` | Units table inside the JRC-PPDB-OPEN zip archive |

## Parsing patterns

| Key | Meaning |
|---|---|
| `target_technologies` | Patterns that set `Technology` from `Name`, `Fueltype` and `Technology`. Later keys overwrite earlier ones. A fuel name alone sets no technology. A gas turbine or turbojet (`TJ`) is `OCGT`; `combined cycle` comes later and wins for a plant described by both |

## Validation

`powerplants(update=True)` checks its result and logs the findings as warnings: operating rows of one fuel group that lie close together (possible duplicates of one plant), matched rows whose sources span fuel groups, and ENTSOE units that end on no row, with MW per country.

| Key | Default | Meaning |
|---|---|---|
| `validation.enabled` | true | Run the checks |
| `validation.duplicate_distance_km` | 1.0 | Rows without `DateOut`, of one fuel group, closer than this and sharing no source, are reported as possible duplicates |
