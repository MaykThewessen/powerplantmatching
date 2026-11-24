<!--
SPDX-FileCopyrightText: 2025 Contributors to powerplantmatching <https://github.com/pypsa/powerplantmatching>

SPDX-License-Identifier: MIT
-->

# Getting Started

This guide will help you get started with Powerplantmatching.

## Get the Data

To directly load the already built data into a pandas dataframe, just call:

```python
import powerplantmatching as pm

pm.powerplants(from_url=True)
```

This will download the [released dataset](https://github.com/PyPSA/powerplantmatching/releases) matching the installed version of powerplantmatching.
This may take some time to download, but the downloads get cached locally, so the next call we be faster to finish.

The resulting dataset compared with the capacity statistics provided by the [ENTSOE SO&AF](https://data.open-power-system-data.org/national_generation_capacity/2019-02-22):

![Capacity statistics comparison](assets/images/powerplants.png)

The merged data is also available as a bigger dataset which provides the original data entries:

```python
pm.powerplants(reduced=False)
```

It links the entries of the matched power plants and lists all the related properties given by the different data-sources.
