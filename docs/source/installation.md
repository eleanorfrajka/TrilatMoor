# Installation

## Requirements

- Python ≥ 3.10
- `numpy`
- `matplotlib`
- `xarray` and `netcdf4` (bathymetry and ship-track files)

## From source (recommended)

```bash
git clone https://github.com/eleanorfrajka/TrilatMoor.git
cd TrilatMoor
pip install -e .
```

## PyPI

```bash
pip install trilatmoor
```

## Development install

```bash
git clone https://github.com/eleanorfrajka/TrilatMoor.git
cd TrilatMoor
pip install -e ".[dev]"
```

The `dev` extra adds `pytest`, `ruff`, `codespell` and the packages that build the documentation.

## Verifying the install

```bash
trilatmoor --help
pytest
```

`pytest` needs the development install.
