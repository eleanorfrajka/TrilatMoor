#!/usr/bin/env python3
"""Example showing the multi-survey plotting API.

This example demonstrates how to:
1. Process multiple survey files
2. Plot them together on a single figure
3. Compare sound speeds
"""

from pathlib import Path

import matplotlib.pyplot as plt

from trilatmoor import fig_surveys, process_survey_file, write_figure


def main() -> None:
    """Run the multi-survey plotting example."""
    # Find example data files
    data_dir = Path("data")
    if data_dir.exists():
        survey_files = [str(path) for path in sorted(data_dir.glob("*.txt"))]
    else:
        # The example survey, from the top folder of the repository
        survey_files = ["tests/surveys/dsG1_survey.txt"]

    if not survey_files:
        print(
            "No survey data files found. Please add some data files to the data/ directory."
        )
        return

    print(f"Found {len(survey_files)} survey files:")
    for f in survey_files:
        print(f"  - {f}")

    # Example 1: Process a single survey file
    print("\n=== Example 1: Single Survey Processing ===")
    if survey_files:
        triang_data, solution = process_survey_file(survey_files[0])

        print(f"Location: {triang_data['loc_name']}")
        print(
            f"Anchor position: {solution['anchor_lat']:.6f}°N, {solution['anchor_lon']:.6f}°W"
        )
        print(f"RMS residual: {solution['rms_residual']:.1f}m")
        print(f"Fallback distance: {solution['fallback_distance']:.0f}m")

    # Example 2: Figure of all surveys
    print("\n=== Example 2: Figure of all surveys ===")
    solutions = []
    for survey_path in survey_files:
        try:
            triang_data, solution = process_survey_file(survey_path)
        except (OSError, ValueError) as exc:
            print(f"Error processing {survey_path}: {exc}")
        else:
            solutions.append((triang_data["loc_name"], triang_data, solution))

    fig = fig_surveys(
        solutions, figsize=(12, 8), colors=["red", "blue", "green", "orange"]
    )
    write_figure(fig, "multi_survey_plot.png")

    print(f"\nProcessed {len(solutions)} surveys:")
    for loc_name, _, solution in solutions:
        print(
            f"  {loc_name}: RMS {solution['rms_residual']:.1f}m, "
            f"Fallback {solution['fallback_distance']:.0f}m"
        )

    plt.show()

    # Example 3: Custom sound speed
    print("\n=== Example 3: Custom Sound Speed ===")
    if survey_files:
        # Compare default vs custom sound speed
        triang_data1, solution1 = process_survey_file(survey_files[0])  # Default
        triang_data2, solution2 = process_survey_file(
            survey_files[0], sound_speed=1480
        )  # Custom

        print("Default sound speed:")
        print(
            f"  Position: {solution1['anchor_lat']:.6f}°N, {solution1['anchor_lon']:.6f}°W"
        )
        print(f"  RMS: {solution1['rms_residual']:.1f}m")

        print("Custom sound speed (1480 m/s):")
        print(
            f"  Position: {solution2['anchor_lat']:.6f}°N, {solution2['anchor_lon']:.6f}°W"
        )
        print(f"  RMS: {solution2['rms_residual']:.1f}m")


if __name__ == "__main__":
    main()
