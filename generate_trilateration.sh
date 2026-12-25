#!/usr/bin/env bash
set -euo pipefail

trilatmoor -c examples/data/dsG1_triangulation.txt -o examples/output --output dsG1 --figsize 6 5 --bathy-dir ../cruiseplan/data/bathymetry
