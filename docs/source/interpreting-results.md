# Interpreting results

## Output files

### `_anchorposition.txt`

```
Trilatmoor Anchor Position Results
=====================================

Location: dsG1

Final Anchor Position:
  Decimal degrees: 65.589775°N, 29.462412°W
  Degrees/minutes: 65°35.39'N, 29°27.74'W

Position uncertainty (95 %): 52 m toward 153° and opposite, 36 m across
  Assumed errors: 5 m in range, 20 m in ship position (one standard deviation)
  Check: the ranges imply a depth 41 m greater than the launch depth

Survey Quality:
  Fallback distance: 220 m
  Max residual error: 87.4 m
  RMS residual error: 65.3 m

Individual Fix Residuals:
  Fix 1: 49.5 m
  Fix 2: 50.1 m
  Fix 3: 87.4 m
  Fix 4: 66.8 m

Survey Parameters:
  Water depth at launch: 690.0 m
  Depth implied by the ranges: 731 m
  Release height: 7.0 m
  Transducer depth: 7.7 m
```

## Position uncertainty

The ellipse in the figures holds the anchor with 95 % probability. The text file
gives its half-axes: the long one with its direction from north, and the short one.
The figure titles and the `--multi` table give the long one.

It is calculated from where the ship was and from two assumed errors, each one
standard deviation:

| Error | Default | Option |
|-------|---------|--------|
| Range | 5 m | `--range-error` |
| Ship position | 20 m | `--ship-position-error` |

Both are assumptions, not measurements. The ship position error is mostly the
distance between the GPS antenna and the transducer. If the ship keeps one heading
for all fixes, the whole position is off by that distance.

Errors common to all ranges are not included, because they hardly move the
position: 30 m on each range of the dsG1 survey moves it by 4 m. A range with a
large error of its own does move it, and with three ranges nothing shows that. The
text file says so.

## Lines that start with "Check"

These lines point to a likely error in the survey. They appear in the text file, the
figures and on the screen when a difference is more than twice what the assumed
errors explain.

- **The ranges imply a depth greater or less than the launch depth.** The depth that
  fits the ranges best is compared with `Water_depth_anchor_launch`. Possible causes
  are the launch depth, the sound speed, or a release that answers early or late.
  These hardly move the position. A wrong range or ship position is also possible.
- **The ranges are too short for the ship positions.** No depth fits them. Look for a
  mistyped ship position or range.
- **The ranges disagree more than the assumed errors explain.** With four or more
  ranges, no single position and depth fits all of them. Look for a mistyped range or
  ship position.

## Depth of each release

If the survey file gives [release serial numbers](data-format.md), the text file
lists the depth implied by the ranges of each release. Two releases on one mooring
should give nearly the same depth. Compared over several deployments, the
differences show which release is off.

## RMS residual

The residuals are the differences between the horizontal ranges and the distances
to the solved position. They include any error in the launch depth or the sound
speed, so a large RMS residual does not mean that the position is poor.

## Fallback distance

The fallback distance is the great-circle distance (m) from the **anchor
deployment position** (range = 0 in the survey file) to the **solved anchor
position**.

It is a sanity check, not an error metric.  For a typical slack-moored
deployment the anchor should land within 0–500 m of the deployment position
depending on depth and line scope.  Values much larger than the water depth
may indicate a data entry problem or a ship track error in the deployment fix.

## Launch depth vs GEBCO depth

When a bathymetry file is provided:

- **Launch depth** (`Water_depth_anchor_launch`) — the depth recorded at the
  moment of deployment, usually from the ship's echo sounder or a pre-survey
  CTD.  This value is used to compute the horizontal ranges, so it changes the range
  circles and the residuals, but not the position.

- **GEBCO depth at anchor** — the nearest-neighbour depth from the GEBCO grid
  at the *solved* anchor position.  This is a post-hoc check; agreement within
  ~50 m is reassuring.  A large discrepancy suggests either a coarse GEBCO grid
  cell or that the launch depth value in the survey file is inaccurate.

## When to distrust results

- A line that starts with "Check" — see above.
- Large position uncertainty — the fixes are too close together or on one side of
  the anchor.
- Fallback distance ≫ water depth — suspect the deployment fix (range = 0
  line in the survey file).
- GEBCO depth and launch depth differ by > 10 % — verify the launch depth
  header value.

## Sound speed sensitivity

A 1 m/s error in sound speed produces a fractional range error of ≈ 0.07 %
(1/1503 × 100 %).  For a 1 000 m range this is ≈ 0.7 m.  At typical RAPID
survey ranges (500–3 000 m), a 5 m/s sound speed error translates to a
position error of roughly 2–10 m.
