def split_rubric(essay_max_pts: int) -> dict[str, int]:
    """Exact port of App\Support\RubricSplitter::split() (Accuracy 40% / Depth 40% / Clarity 20%)."""
    pts = max(0, int(essay_max_pts))
    if pts <= 0:
        return {"accuracy": 0, "depth": 0, "clarity": 0, "total": 0}
    if pts == 1:
        return {"accuracy": 1, "depth": 0, "clarity": 0, "total": 1}
    if pts == 2:
        return {"accuracy": 1, "depth": 1, "clarity": 0, "total": 2}

    clarity = max(1, int(round(pts * 0.2)))
    accuracy = int(round((pts - clarity) / 2))
    depth = pts - clarity - accuracy
    return {
        "accuracy": accuracy,
        "depth": depth,
        "clarity": clarity,
        "total": accuracy + depth + clarity,
    }
