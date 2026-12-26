"""One target's reward. Invalid submissions score zero, infrastructure errors propagate."""

from pathlib import Path
from tempfile import TemporaryDirectory

from .geometry import GeometryError, diagnostics
from .tmalign import tm_score
from .validator import validate_structure, write_backbone


def score_prediction(
    prediction: Path,
    reference: Path,
    sequence: str,
    binary: str = "TMalign",
) -> dict:
    try:
        ref = validate_structure(reference, sequence)
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"invalid reference: {exc}") from exc

    try:
        pred = validate_structure(prediction, sequence)
    except ValueError as exc:
        status = "geometry_error" if isinstance(exc, GeometryError) else "format_error"
        return {"score": 0.0, "status": status, "tm_free": None, "error": str(exc)}

    with TemporaryDirectory(prefix="score-") as tmp:
        pred_path = Path(tmp) / "prediction.pdb"
        ref_path = Path(tmp) / "reference.pdb"
        write_backbone(pred_path, sequence, pred)
        write_backbone(ref_path, sequence, ref)
        return {
            "status": "ok",
            "score": tm_score(pred_path, ref_path, len(sequence), binary, fixed=True),
            "tm_free": tm_score(pred_path, ref_path, len(sequence), binary, fixed=False),
            "geometry": diagnostics(pred),
        }
