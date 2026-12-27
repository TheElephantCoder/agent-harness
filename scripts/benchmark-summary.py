"""Recalculate the original Wordbox comparison from the published attempts."""
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean


def summarize(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row["model"], row["task"], row["arm"]].append(row)
    comparisons = sorted({(model, task) for model, task, _ in groups})
    if len(comparisons) != 6 or len(groups) != 12:
        raise ValueError("Expected six model/task pairs with two arms each")

    table = [
        "| Model | Task | Bare tokens | Harness tokens | Change | Passed (bare → harness) |",
        "| --- | --- | ---: | ---: | ---: | --- |",
    ]
    higher = lower = 0
    for model, task in comparisons:
        bare, harness = (groups[model, task, arm] for arm in ("bare", "harness"))
        for arm in (bare, harness):
            if sorted(row["rep"] for row in arm) != [1, 2, 3]:
                raise ValueError(f"Missing or duplicate attempt for {model} {task}")
        before, after = (
            mean(row["input_tokens"] + row["output_tokens"] for row in arm)
            for arm in (bare, harness)
        )
        higher += after > before
        lower += after < before
        passed = [sum(row["success"] for row in arm) for arm in (bare, harness)]
        table.append(
            f"| {model.split('/')[-1]} | {task} | {before:,.0f} | {after:,.0f} | "
            f"{after / before - 1:+.1%} | {passed[0]}/3 → {passed[1]}/3 |"
        )
    print(f"Mean token use with harness was higher in {higher} of 6 comparisons and lower in {lower}.")
    print()
    print("\n".join(table))


if __name__ == "__main__":
    data = Path(__file__).resolve().parents[1] / "research/evidence/ab-results.jsonl"
    with data.open(encoding="utf-8") as stream:
        summarize(json.loads(line) for line in stream)
