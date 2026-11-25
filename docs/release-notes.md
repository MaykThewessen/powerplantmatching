<!--
SPDX-FileCopyrightText: 2025 Contributors to powerplantmatching <https://github.com/pypsa/powerplantmatching>

SPDX-License-Identifier: MIT
-->

# Release Notes

## Upcoming Version

* Replace Java DUKE with a blocked Python matcher using rapidfuzz. Java, the bundled jars, XML matching files and `powerplantmatching.duke` are removed. Matching results change.
* Score plant names symmetrically and select fuzzy links with sparse maximum-score one-to-one assignment. Exact EIC matching still runs first and accepts only isolated one-to-one pairs.
* Preserve EICs as sorted unique lists throughout unit aggregation, reduction and cached reload. Missing EICs are `[]`.
* Rename `parallel_duke_processes` to `parallel_processes`. Update custom configuration keys; no compatibility alias is provided.
* Add opt-in enrichment of missing ENTSOE locations from JRC-PPDB-OPEN through unambiguous production or generation EICs. Set `ENTSOE.coordinate_source: JRC_PPDB_OPEN` to enable it. It is off by default: about 9% of JRC coordinates lie more than 20 km from the plant, which turns correct matches into rejected ones (about 9 GW, see PR #306). Historical JRC capacities are not included in the default plant inventory.
* Add list-valued `GeopositionSource` to retain coordinate source, reference version and identifier level through aggregation, source selection and cached reload. Incomplete coordinate pairs are not combined across sources.
* Add optional `JRC_PPDB_OPEN` importer with normalized fuel types, both EIC levels and production capacity preserved once per plant. Conflicting capacities are reported; ambiguous locations remain missing.
* Rebuild cached datasets with `powerplants(update=True)` after these matching and schema changes. Scores inherited from PR #301 need fresh dataset validation under the symmetric comparison and assignment rules.

* **Breaking change:** The option `matched_data_url` in the config must now be an http(s) URL; local paths no longer work.

* **Breaking change:** Remove the ignored arguments `use_saved_matches`, `use_saved_aggregation` and `save_aggregation` of `link_multiple_datasets()`, `compare_two_datasets()` and `aggregate_units()`. `aggregate_units()` no longer accepts arbitrary keyword arguments. Remove the alias `pm.data.GEM_GGPT()`; use `pm.data.GGPT()`. powerplantmatching no longer creates the unused `matches/` and `aggregations/` output folders and no longer warns about pre-v0.5 configuration files.

* **Feature:** Record-linkage thresholds, `[low, high]` field bounds and the geo cutoff are configurable in the new `matching` block of the config. `linkage.match()` takes a `config` argument. Defaults reproduce the former constants, so scores do not change. A custom config replaces the whole `matching` block.

* **Feature:** New config keys `GCPT.mothballed_retirement_year` and `GGPT.mothballed_retirement_year` (default 2024) and `JRC_PPDB_OPEN.member` (default `JRC_OPEN_UNITS.csv`) replace hard-coded values.

* Run one rapidfuzz worker per process when `parallel_processes` makes the dataset comparisons run in parallel processes, and pass the caller's config to these processes.

* Speed up matching and loading without changing results: right-side linkage features are built once per `match()` call, one-to-one selection runs once per dataset pair, unit aggregation groups by country in one pass, MASTR heat units get their dominant fuel in one groupby, and loaders convert columns with vectorised `pd.to_numeric`.

* Bugfix: `pm.data.GBPT()` re-raises read errors instead of logging them and failing with an unbound variable. `pm.data.ENTSOE()` falls back to the archive only on API and network errors, not on code errors. `pm.data.MASTR()` takes the maximum `ElektrischeKwkLeistung` of a CHP group and logs conflicting groups instead of raising. `pm.data.IRENASTAT()` returns a stable column and row order.

* Loaders log the number of rows dropped by capacity, identifier and status filters at debug level.

* **Feature:** `pm.powerplants(from_url=...)` now also accepts a release tag starting with `v` (e.g. `"v0.9.0"`) or an http(s) URL of a CSV file.

* Avoid country conversion warnings for IRENASTAT regional aggregates (`Eurasia` and `Oceania`) while preserving the original dataset. ([PR #336](https://github.com/PyPSA/powerplantmatching/pull/336))

* Deprecate the argument `extend_by_vres` of `pm.powerplants()` and the function `extend_by_VRE()`. Both will be removed in v0.11.0. Wind and solar power plants are already included from GEM and MASTR, and the option added them again from outdated OPSD data (2020). ([#232](https://github.com/PyPSA/powerplantmatching/issues/232))
    * Bugfix: `pm.powerplants(from_url=True)` now applies `extend_by_vres` like the other code paths, and the deprecated argument `extendby_kwargs` now raises a `FutureWarning` instead of a logging error.
* Replace `six` with the standard library, since `python-dateutil` 4.0 no longer installs it, and exclude pandas 3.1 until `country_converter` supports it. ([PR #335](https://github.com/PyPSA/powerplantmatching/pull/335))
* Bugfix: `utils.to_categorical_columns()` no longer overwrites the `Fueltype` and `Country` columns with the values of `Set`. ([PR #339](https://github.com/PyPSA/powerplantmatching/pull/339))
* Bugfix: `aggregate_units()` no longer merges units of the fuel types listed in `fueltypes_with_blocks` in the config section `clean_name` (default: nuclear). Before, a misspelled config key disabled this setting. An empty list no longer raises an error in `clean_name()`. ([PR #332](https://github.com/PyPSA/powerplantmatching/pull/332))
* Bugfix: `pm.data.GEM()` keeps the source name `GEM` after combining the trackers, so `combine_multiple_datasets` no longer fails on it. ([PR #341](https://github.com/PyPSA/powerplantmatching/pull/341))
* `reduce_matched_dataframe()` takes `DateIn` from the most reliable source, like the other columns, instead of the earliest year of all sources. The earliest year was often a site date (OSM gives Saint-Ghislain 1959, GEO gives Amercoeur 1994); on the NL and BE plants matched to a hand-checked reference it was further from the commissioning year in 7 of 8 rows where the two rules differ.
* Bugfix: The GEM tracker loaders no longer give an operating unit a `DateOut` before the current year. GEM keeps a planned retirement year after it has passed (Maxima FL5: 2023), which made the operating unit read as retired.
* `cross_matches()` joins links between rows that both have coordinates before links where a row has none. Before, an exact-name link of a coordinate-less ENTSOE unit to a duplicate GPD row ('Flevo') blocked the located GEM-OPSD link, so Maxima came out as two plants. `compare_two_datasets()` returns the column `located`.
* **Feature:** New config key `matching.certain_link_score` (default 0.99). `linkage.select_one_to_one()` fixes links at or above it first, best first, and assigns the other links for the maximum total score. Before, the assignment could drop a near-certain link to keep two weaker ones (GEM Enecogen-ENTSOE Enecogen at 0.9985 lost to Velsen-Enecogen and Enecogen-Flevo). On the EIC-confirmed OPSD/ENTSOE pairs recall rises from 0.76 to 0.78 and precision from 0.82 to 0.85.
* **Feature:** New config key `matching.generic_token_min_names` (default 15). Words held by at least this many distinct names of the sources being linked, counted over all countries, do not count toward `linkage.name_coverage` for a link without coordinates: they name a kind of plant, not a plant ('centrale', 'hpp', 'vindpark', 'gt', 'gud', the 'Im' prefix of Italian ENTSOE units). A name made of such words only is no evidence ('Gud' against 'Gud'). New function `linkage.generic_tokens()`; `linkage.match()` takes `generic`. On the EIC-confirmed OPSD/ENTSOE pairs at gate 0.85 recall rises from 0.727 to 0.743 and precision from 0.953 to 0.957. Adding the same words to the `clean_name` removal list instead dropped precision to 0.91, because it changes every name score. Matching results change.
* **Feature:** New config key `matching.min_name_coverage_without_geo` (default 0.85). A fuzzy link where one side has no coordinate needs at least this `linkage.name_coverage`: the share of the shorter name's tokens matched in the other name. Before, capacity and fuel alone could link a coordinate-less ENTSOE unit to a plant 100 km away (the Onyx unit on the Nijmegen row, the Maxima unit 'Flevo' on the Enecogen row). On the EIC-confirmed OPSD/ENTSOE pairs, with `certain_link_score`, the precision of the fuzzy links rises from 0.85 to 0.95 and the recall falls from 0.78 to 0.73. Matching results change.
* Bugfix: `reduce_matched_dataframe()` returns `NaN`, not `None`, for a value that no source of a plant holds (for example `Technology`), so a fresh result equals the one read back from the cache.
* **Feature:** `powerplants(update=True)` runs plausibility checks on its result and logs the findings as warnings: operating rows of one fuel group that share no source and lie closer than `validation.duplicate_distance_km` (default 1 km), matched rows whose sources span fuel groups, and ENTSOE units that end on no row, with MW per country. New module `powerplantmatching.validation`; switch it off with `validation.enabled: false`.
* Bugfix: `aggregate_units()` sums retired units (`DateOut` before the current year), operating units and units not yet built (`DateIn` after the current year) separately. Before, GEM summed the retired Maasvlakte units MV1 and MV2 with MPP3 into one 2306 MW plant.
* Bugfix: `cross_matches()` no longer drops linked rows. When pairwise links formed a chain with two rows of one source, it kept one row per identifier in turn and could discard a whole plant; `powerplants()` then appended the fully included rows of that plant again as separate rows (Onyx Maasvlakte three times, about 22 GW of linked rows in the Netherlands alone). Links now join plants in descending score order, EIC links first, and a link that would give a plant two rows of one source is skipped. `compare_two_datasets()` returns the link `scores` (1 for EIC links). **Breaking change:** `cross_matches()` needs these scores, and `best_matches()` is removed; use `linkage.select_one_to_one()`.
* **Feature:** New config key `matching.fuel_groups`. Rows whose fuel types sit in different groups never link, neither between sources (EIC links included) nor when units of one source are aggregated. Before, the fuel type only lowered the matching score, so a wind turbine could join a gas plant (Velsen), a gas unit a coal plant (Eemshaven) and a biomass unit retired coal units (Amer 9), and the combined row took its dates from the wrong unit. Matching results change.
* Bugfix: Technology parsing no longer turns every gas unit into `CCGT` and every gas turbine into `Steam Turbine`. In `target_technologies`, the words `gas` and `natural gas` no longer set `CCGT`, the bare word `turbine` no longer sets `Steam Turbine`, and `gas turbine`, `open cycle`, `turbojet` and `TJ` set `OCGT`. `pm.data.GGPT()` maps GEM `gas turbine` to `OCGT` and `internal combustion` to `Combustion Engine` (both were `Steam Turbine`). `clean_technology()` keeps `Combustion Engine` instead of turning it into `CCGT`. `pm.data.OSM()` drops the technology `Combustion Engine`, which osm-powerplants writes for every `plant:method=combustion` plant.
* Bugfix: `pm.data.GCPT()` keeps the `Set` (CHP) and `Efficiency` it derives from the tracker. Before, the column selection dropped both, so they were empty for all coal units.

## [v0.9.1](https://github.com/PyPSA/powerplantmatching/releases/tag/v0.9.1) (7th October 2026)

* Bugfix: `pm.powerplants()` no longer drops entries that share name, fuel type and country. In v0.9.0, this removed all but one unit of each wind park in the Marktstammdatenregister. The operating wind capacity in Germany fell from 77 GW to 18 GW, and biogas from 7 GW to 3 GW. ([PR #328](https://github.com/PyPSA/powerplantmatching/pull/328))
* For OPSD EU, use the most specific fuel classification (`energy_source_level_3`) for `Fueltype` when available. Correct the capacity of Borssele 1 nuclear power plant to the net value of 485 MW. ([PR #288](https://github.com/PyPSA/powerplantmatching/pull/288))

## [v0.9.0](https://github.com/PyPSA/powerplantmatching/releases/tag/v0.9.0) (3rd October 2026)

* Updated BEYONDCOAL, IRENASTAT, ENTSOE, JRC, Marktstammdatenregister (August 2026), European Energy Storage Inventory and the Global Energy Monitor datasets (oil and gas, coal, geothermal, nuclear, hydropower) to the latest versions. ([PR #319](https://github.com/PyPSA/powerplantmatching/pull/319))
* OSM dataset upgraded from a Europe-only snapshot (`osm_europe.csv`) to a global snapshot (`osm_global.csv.gz`) taken from [`osm-powerplants`](https://github.com/open-energy-transition/osm-powerplants). ([PR #292](https://github.com/PyPSA/powerplantmatching/pull/292))
* Include OSM dataset in the matching. ([PR #311](https://github.com/PyPSA/powerplantmatching/pull/311))
* Improved matching with EIC codes, which increases the number of matched entries from 26 to 1216. ([PR #312](https://github.com/PyPSA/powerplantmatching/pull/312))
* In `pm.data.MASTR()`, improved assignment of CHP and PP: units that share a CHP number are only classified as CHP if their capacity matches the electrical CHP capacity. ([PR #313](https://github.com/PyPSA/powerplantmatching/pull/313))
* Add support for pandas 3. ([PR #294](https://github.com/PyPSA/powerplantmatching/pull/294)) ([PR #317](https://github.com/PyPSA/powerplantmatching/pull/317))
* Drop support for Python 3.10, add support for Python 3.14. Minimum required Python version is now 3.11. ([PR #310](https://github.com/PyPSA/powerplantmatching/pull/310))
* Bugfix isinstance check in `powerplantmatching.utils.read_csv_if_string()` to correctly handle string input for data source. ([PR #318](https://github.com/PyPSA/powerplantmatching/pull/318))
* Bug fixes: avoid leaks in mutable arguments, fix MASTR for biogas unit with wind fueltype, drop outdated argument to OPSD. ([PR #317](https://github.com/PyPSA/powerplantmatching/pull/317))

## [v0.8.1](https://github.com/PyPSA/powerplantmatching/releases/tag/v0.8.1) (11th February 2026)

* Updated Global Energy Monitor / Transition Zero datasets to the latest versions (February 2026) for wind and solar power plants.

## [v0.8.0](https://github.com/PyPSA/powerplantmatching/releases/tag/v0.8.0) (13th January 2026)

* Fix 403 Forbidden responses for Zenodo downloads by sending `powerplantmatching/{base_version}` as user agent. ([PR #276](https://github.com/PyPSA/powerplantmatching/pull/276))
* Added [OpenStreetMap (OSM)](https://github.com/open-energy-transition/osm-powerplants) power plant data as optional data source via `pm.data.OSM()`. Data is provided by the external `osm-powerplants` package. ([PR #272](https://github.com/PyPSA/powerplantmatching/pull/272))
* ENTSOE API retrieval now falls back to URL download if API call fails. ([PR #278](https://github.com/PyPSA/powerplantmatching/pull/278))
* Update Marktstammdatenregister data for Germany from [open-MaStR (February 25, 2025)](https://zenodo.org/records/14783581).
* Drop support for Python 3.9, add support for Python 3.13. Minimum required Python version is now 3.10.
* Restructure documentation and move to use `mkdocs` for a nicer user experience.
* Added [GeoNuclearData](https://github.com/cristianst85/GeoNuclearData) dataset as `pm.data.GND()`.
* Added [European Energy Storage Inventory](https://ses.jrc.ec.europa.eu/storage-inventory-maps) dataset as `pm.data.EESI()`.
* Added [GloHydroRES](https://zenodo.org/records/14526360) dataset as `pm.data.GHR()`.
* Updated ENTSOE, BEYONDCOAL, JRC, IRENASTAT and the Global Energy Monitor datasets to the latest versions.
* Fix in `pm.data.MASTR()` the distinction of hydro technologies and between offshore and onshore wind. Also read in storage technologies.
* Improved recognition of CHP power plants.
* In Global Energy Monitor datasets, also read entries below capacity threshold.
* In `pm.data.GCPT()`, add estimate for coal plant efficiency.
* Include mothballed gas, oil and coal power plants.
* Initially, include unit/block name in power plant name before matching.
* Added option to retain blocks for subsets of fuel types (e.g. `clean_name: fueltypes_with_blocks: ['Nuclear']`).
* For fully included datasets, add option to only aggregate units included in the matching process (e.g. `aggregate_only_matching_sources: ['MASTR']`).
* Added option for multiprocessing when aggregating units of non-matched power plants (e.g. `threads_extend_by_non_matched: 16`).
* Updating matching logic configuration.
* Update GBPT importer to support newer version of the database (from V3 on without sheet "Below Threshold").
* Corrects GPD file name in `config.yaml`.
* Sets `parallel_duke_processes` to false (instead of 16) to make powerplantmatching executable out-of-the-box also for Windows systems.
* Updates path to `powerplants.png` in README.
* Fixes typo in docstring of `gather_fueltype_info()` (`cleaning.py`) and `MASTR()` (`data.py`).

## [v0.7.1](https://github.com/PyPSA/powerplantmatching/releases/tag/v0.7.1) (30th January 2024)

### Bug fixes

* Patch for a bug in matching caused by faulty names for BNA hydro powerplants in the OPSD_EU input dataset. ([PR #217](https://github.com/PyPSA/powerplantmatching/pull/217))
* Minor manual correction for CCGT powerplant. ([PR #221](https://github.com/PyPSA/powerplantmatching/pull/221))

## [v0.7.0](https://github.com/PyPSA/powerplantmatching/releases/tag/v0.7.0) (23rd January 2025)

### Features

* Add "Marktstammdatenregister" (MaStR) data source for Germany ([PR #165](https://github.com/PyPSA/powerplantmatching/pull/165)).

## [v0.6.1](https://github.com/PyPSA/powerplantmatching/releases/tag/v0.6.1) (15th January 2025)

### Bug fixes

* Remove duplicate conventional power plants coming from different OPSD input files ([PR #213](https://github.com/PyPSA/powerplantmatching/pull/213)).

## [v0.6.0](https://github.com/PyPSA/powerplantmatching/releases/tag/v0.6.0) (18th September 2024)

### Features

* Add support for new power plant types: biomass and geothermal. ([PR #200](https://github.com/PyPSA/powerplantmatching/pull/200))
* Include additional parameters for hydro power plants. ([PR #205](https://github.com/PyPSA/powerplantmatching/pull/205))

### Bug fixes

* Fix issue with negative capacity values for some plants. ([PR #207](https://github.com/PyPSA/powerplantmatching/pull/207))
* Corrected data for onshore and offshore wind farms. ([PR #209](https://github.com/PyPSA/powerplantmatching/pull/209))

## [v0.5.0](https://github.com/PyPSA/powerplantmatching/releases/tag/v0.5.0) (10th August 2024)

### Features

* Introduce new matching algorithm for improved accuracy. ([PR #180](https://github.com/PyPSA/powerplantmatching/pull/180))
* Allow user-defined priority for input data sources. ([PR #185](https://github.com/PyPSA/powerplantmatching/pull/185))

### Bug fixes

* Resolve issue with duplicate entries in the final output. ([PR #190](https://github.com/PyPSA/powerplantmatching/pull/190))
* Fix incorrect mapping of some fuel types. ([PR #195](https://github.com/PyPSA/powerplantmatching/pull/195))

## [v0.4.0](https://github.com/PyPSA/powerplantmatching/releases/tag/v0.4.0) (5th June 2024)

### Features

* Enhanced support for renewable energy sources. ([PR #150](https://github.com/PyPSA/powerplantmatching/pull/150))
* Added new geographical regions for plant matching. ([PR #155](https://github.com/PyPSA/powerplantmatching/pull/155))

### Bug fixes

* Fixed critical bug causing crashes with certain input data. ([PR #160](https://github.com/PyPSA/powerplantmatching/pull/160))
* Minor documentation fixes and improvements. ([PR #165](https://github.com/PyPSA/powerplantmatching/pull/165))

## [v0.3.0](https://github.com/PyPSA/powerplantmatching/releases/tag/v0.3.0) (1st March 2024)

### Features

* Initial release of the Powerplantmatching tool.
* Support for matching power plants based on various input data sources.
