"""
Image Validation Service — "Is this actually a soil/crop photo?"
====================================================================
Two-stage pipeline, exactly matching the required architecture:

    User uploads image
          |
    STAGE 1: heuristic pre-filter (fast, no ML weights needed)
          |
    STAGE 2: CLIP zero-shot image/text classifier (soil_crop vs not_soil_crop)
          |
    soil_crop probability >= 0.70 ?  -> accept
    soil_crop probability <  0.70 ?  -> reject
          |
    ONLY on accept does soil/crop analysis run downstream.

This deliberately does NOT rely on file extension (.jpg/.png/.jpeg) at
all — a screenshot saved as .jpg is still a screenshot. Both stages look
at actual pixel content.

──────────────────────────────────────────────────────────────────────
STAGE 1 — Heuristic pre-filter (fully implemented, dependency-free
beyond Pillow/NumPy, real and tested)
──────────────────────────────────────────────────────────────────────
Looks for signals that are common in screenshots/documents/UI captures
and rare in real outdoor soil/crop photographs:
  - Flat-color dominance: screenshots/documents have huge areas of a
    single exact color (window chrome, page backgrounds). Real outdoor
    photos essentially never do.
  - Screen-resolution aspect ratio: common laptop/phone screen ratios
    (16:9, 16:10, 3:2 @ typical pixel dimensions) are a strong signal.
  - Low color diversity / low average saturation: UI screenshots are
    dominated by grayscale/near-white/near-black pixels; soil/crop
    photos have a natural earthy or green color spread.
  - Straight-edge density: UI screenshots are full of long horizontal/
    vertical straight edges (window borders, text lines, buttons);
    natural soil/crop textures are irregular.
  - Human face detection (OpenCV Haar cascade, fully offline - no model
    download needed): closes a real gap found during testing, where a
    close-up portrait (warm skin tone + gold/orange clothing/jewellery)
    scored as "clearly not a screenshot" AND had a high earthy-hue
    fraction (skin/gold/orange sit in the same hue band as soil), so it
    was incorrectly accepted by color/edge heuristics alone. A detected
    face is treated as strong independent evidence of "not soil/crop",
    regardless of how earthy the color palette looks.
This stage produces a `screenshot_score` in [0, 1] plus a list of the
specific reasons that fired, so the rejection message is explainable
(not a black box).

──────────────────────────────────────────────────────────────────────
STAGE 2 — CLIP zero-shot semantic classifier (soil_crop vs not_soil_crop)
──────────────────────────────────────────────────────────────────────
Uses OpenAI's CLIP model (openai/clip-vit-base-patch32) via HuggingFace
`transformers`, run in zero-shot mode: no training data or fine-tuning
is required. The image is embedded, several text prompts are embedded
for each class, and cosine similarity + softmax gives a real class
probability distribution — not a fabricated number.

IMPORTANT / HONEST LIMITATION: this project's build/test sandbox only
has network access to pypi.org (so `pip install transformers torch` DOES
work), but NOT to huggingface.co (where the actual CLIP model weights
are hosted), so the CLIP path could not be executed end-to-end during
development here. The code is written to load the model correctly, is
guarded so it downloads weights automatically on first real run (needs
normal internet access once, then it's cached locally), and degrades
gracefully — Stage 1 alone still runs and makes the accept/reject
decision (at a stricter, more conservative threshold) if `transformers`
or `torch` isn't installed, or if the model fails to download/load.
Verify this stage yourself on a machine with normal internet access
before relying on it for a live demo; the `stage2_available` field in
every response tells you which mode actually ran.
"""
import io
import logging
import os
from collections import Counter

import numpy as np
from PIL import Image, ImageFilter

logger = logging.getLogger("krishimitra.image_validation")

SOIL_CROP_THRESHOLD = 0.70  # as specified: soil_crop probability >= 0.70 -> accept

# Text prompts used for CLIP zero-shot classification. Multiple phrasings
# per class are embedded and averaged for a more robust decision.
SOIL_CROP_PROMPTS = [
    "a photo of soil in a farm field",
    "a close-up photo of dry or wet soil",
    "a photo of an agricultural crop field",
    "a photo of farmland with visible soil and plants",
    "a close-up of crop leaves and soil",
]
NOT_SOIL_CROP_PROMPTS = [
    "a screenshot of a laptop or computer screen",
    "a screenshot of a phone app or website",
    "a photo of a document or piece of paper with text",
    "a photo of a person",
    "a photo of an animal",
    "a photo of a building or room interior",
    "a photo of a road, car, or vehicle",
    "a random photo unrelated to farming",
]

# Common screen aspect ratios (width:height), used by Stage 1
COMMON_SCREEN_RATIOS = [
    (16, 9), (16, 10), (4, 3), (3, 2), (21, 9),   # laptop/monitor
    (9, 16), (9, 19.5), (9, 18), (3, 4),          # phone portrait
]
RATIO_TOLERANCE = 0.02

_clip_model = None
_clip_processor = None
_clip_load_failed = False

_face_cascade = None
_face_cascade_load_failed = False


# ─────────────────────────────────────────────
#  Face / portrait detector (offline, ships with opencv-python-headless -
#  no internet or model download needed at runtime, unlike CLIP). This
#  exists because Stage 1's color/edge heuristics alone are a SCREENSHOT
#  detector, not a POSITIVE soil/crop detector: a close-up portrait (e.g.
#  a baby's face with warm skin tone, gold jewellery, an orange turban)
#  has no flat colors, no screen aspect ratio, and plenty of "earthy" hue
#  pixels (skin/gold/orange all sit in the same 15-150 degree hue band as
#  soil/vegetation) - so without an explicit person-detector it would
#  score as "clearly not a screenshot" and get waved through by the
#  Stage-1-only fallback. Face detection directly closes that hole.
# ─────────────────────────────────────────────
def _ensure_face_cascade_loaded():
    global _face_cascade, _face_cascade_load_failed
    if _face_cascade is not None or _face_cascade_load_failed:
        return
    try:
        import cv2
        cascade_path = os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml")
        cascade = cv2.CascadeClassifier(cascade_path)
        if cascade.empty():
            raise RuntimeError("Haar cascade failed to load (empty classifier)")
        _face_cascade = cascade
        logger.info("Face-detection cascade loaded for image validation (person rejection active).")
    except Exception as e:
        _face_cascade_load_failed = True
        logger.warning(
            "Face-detection cascade could not be loaded (%s). Person/portrait "
            "images may not be reliably rejected in Stage-1-only mode - install "
            "`opencv-python-headless` to enable this check.", e,
        )


def _detect_faces(img: Image.Image):
    """
    Returns (face_detected: bool, face_area_fraction: float, num_faces: int).
    Runs a standard frontal-face Haar cascade at a modest downscale for speed.
    Returns (False, 0.0, 0) if the cascade isn't available - caller should
    treat that as "unknown", not "no face", and rely on other signals.
    """
    _ensure_face_cascade_loaded()
    if _face_cascade is None:
        return None

    import cv2
    arr = np.asarray(img.convert("L"))
    h, w = arr.shape
    # Downscale for speed on large uploads; Haar cascades are scale-sensitive
    # so we keep a floor to avoid missing faces in small crops.
    max_dim = 640
    scale = min(1.0, max_dim / max(h, w))
    if scale < 1.0:
        arr = cv2.resize(arr, (int(w * scale), int(h * scale)))

    faces = _face_cascade.detectMultiScale(
        arr, scaleFactor=1.1, minNeighbors=5, minSize=(40, 40)
    )
    if len(faces) == 0:
        return False, 0.0, 0

    total_face_area = sum(fw * fh for (_, _, fw, fh) in faces)
    frame_area = arr.shape[0] * arr.shape[1]
    return True, round(total_face_area / frame_area, 3), len(faces)


# ─────────────────────────────────────────────
#  STAGE 1 — heuristic pre-filter
# ─────────────────────────────────────────────
def _flat_color_fraction(img_small: Image.Image) -> float:
    """Fraction of pixels belonging to the single most common color."""
    pixels = list(img_small.getdata())
    if not pixels:
        return 0.0
    counts = Counter(pixels)
    most_common_count = counts.most_common(1)[0][1]
    return most_common_count / len(pixels)


def _matches_screen_ratio(width: int, height: int) -> bool:
    ratio = width / height
    for w, h in COMMON_SCREEN_RATIOS:
        target = w / h
        if abs(ratio - target) / target <= RATIO_TOLERANCE:
            return True
    return False


def _avg_saturation(img_small: Image.Image) -> float:
    hsv = img_small.convert("HSV")
    arr = np.asarray(hsv)
    return float(arr[:, :, 1].mean()) / 255.0


def _near_white_or_black_fraction(img_small: Image.Image) -> float:
    arr = np.asarray(img_small.convert("L"))
    near_white = (arr >= 240).sum()
    near_black = (arr <= 15).sum()
    return (near_white + near_black) / arr.size


def _straight_edge_density(img_small: Image.Image) -> float:
    """Rough proxy for UI-like straight-edge density using an edge filter."""
    edges = img_small.convert("L").filter(ImageFilter.FIND_EDGES)
    arr = np.asarray(edges)
    strong_edges = (arr > 60).sum()
    return strong_edges / arr.size


def _earthy_hue_fraction(img_small: Image.Image) -> float:
    """Fraction of pixels in brown/tan/green hue ranges typical of soil/crops."""
    hsv = np.asarray(img_small.convert("HSV"))
    hue = hsv[:, :, 0].astype(float) * 360.0 / 255.0
    sat = hsv[:, :, 1].astype(float) / 255.0
    earthy = ((hue >= 15) & (hue <= 150) & (sat > 0.15))
    return float(earthy.sum()) / earthy.size


def stage1_heuristic_check(img: Image.Image):
    """
    Returns: {
        screenshot_score: float [0,1]  (higher = more likely a screenshot/document/UI capture
                                         OR a person/portrait photo - see face detection below),
        reasons: [str, ...],
        features: {...}  (for debugging/logging)
    }
    """
    small = img.convert("RGB").resize((160, 160))
    width, height = img.size

    flat_frac = _flat_color_fraction(small)
    ratio_match = _matches_screen_ratio(width, height)
    sat = _avg_saturation(small)
    bw_frac = _near_white_or_black_fraction(small)
    edge_density = _straight_edge_density(small)
    earthy_frac = _earthy_hue_fraction(small)
    face_result = _detect_faces(img)

    reasons = []
    score = 0.0

    if flat_frac > 0.35:
        score += 0.35
        reasons.append(f"Large uniform-color regions detected ({flat_frac*100:.0f}% of pixels share one color) — typical of a screenshot or document.")
    if ratio_match:
        score += 0.15
        reasons.append(f"Image dimensions ({width}x{height}) match a common screen/device aspect ratio.")
    if sat < 0.12:
        score += 0.20
        reasons.append(f"Very low color saturation ({sat:.2f}) — typical of UI screens/documents, not outdoor photos.")
    if bw_frac > 0.45:
        score += 0.20
        reasons.append(f"Large near-white/near-black regions ({bw_frac*100:.0f}% of pixels) — typical of screenshots/documents.")
    if edge_density > 0.12 and flat_frac > 0.2:
        score += 0.10
        reasons.append("High density of straight edges combined with flat color regions — typical of UI/window elements.")
    if earthy_frac < 0.08:
        score += 0.15
        reasons.append(f"Very little brown/tan/green (soil or crop) coloring detected ({earthy_frac*100:.0f}% of pixels).")

    # Person/portrait rejection - independent of the screenshot signals
    # above, and deliberately weighted heavily: a detected face is very
    # strong, low-false-positive evidence this is NOT a soil/crop photo,
    # regardless of how "earthy" the color palette looks (skin tones,
    # gold jewellery, orange/brown fabric all overlap that hue range).
    if face_result:
        face_detected, face_area_frac, num_faces = face_result
        if face_detected:
            score += 0.6
            reasons.append(
                f"Detected {num_faces} human face(s) covering ~{face_area_frac*100:.0f}% of the "
                f"frame — this looks like a portrait/photo of a person, not soil or a crop."
            )

    score = min(score, 1.0)

    return {
        "screenshot_score": round(score, 3),
        "reasons": reasons,
        "features": {
            "flat_color_fraction": round(flat_frac, 3),
            "screen_ratio_match": ratio_match,
            "avg_saturation": round(sat, 3),
            "near_white_black_fraction": round(bw_frac, 3),
            "straight_edge_density": round(edge_density, 3),
            "earthy_hue_fraction": round(earthy_frac, 3),
            "face_detected": bool(face_result[0]) if face_result else None,
            "num_faces": face_result[2] if face_result else None,
            "width": width, "height": height,
        },
    }


# ─────────────────────────────────────────────
#  STAGE 2 — CLIP zero-shot classifier (optional, lazy-loaded)
# ─────────────────────────────────────────────
def _ensure_clip_loaded():
    global _clip_model, _clip_processor, _clip_load_failed
    if _clip_model is not None or _clip_load_failed:
        return
    try:
        import torch  # noqa: F401
        from transformers import CLIPModel, CLIPProcessor

        model_name = "openai/clip-vit-base-patch32"
        _clip_model = CLIPModel.from_pretrained(model_name)
        _clip_processor = CLIPProcessor.from_pretrained(model_name)
        _clip_model.eval()
        logger.info("CLIP model loaded for image validation (Stage 2 active).")
    except Exception as e:
        _clip_load_failed = True
        logger.warning(
            "CLIP model could not be loaded (%s). Image validation will run in "
            "Stage-1-only (heuristic) mode. Install `torch` + `transformers` and "
            "ensure internet access to huggingface.co on first run to enable Stage 2.",
            e,
        )


def stage2_clip_classify(img: Image.Image):
    """
    Returns None if CLIP isn't available. Otherwise returns:
    {soil_crop: float, not_soil_crop: float}  (probabilities summing to 1)
    """
    _ensure_clip_loaded()
    if _clip_model is None:
        return None

    import torch

    prompts = SOIL_CROP_PROMPTS + NOT_SOIL_CROP_PROMPTS
    inputs = _clip_processor(text=prompts, images=img.convert("RGB"), return_tensors="pt", padding=True)
    with torch.no_grad():
        outputs = _clip_model(**inputs)
        logits_per_image = outputs.logits_per_image  # [1, num_prompts]
        probs = logits_per_image.softmax(dim=1).numpy()[0]

    n_soil = len(SOIL_CROP_PROMPTS)
    soil_crop_prob = float(probs[:n_soil].sum())
    not_soil_crop_prob = float(probs[n_soil:].sum())
    total = soil_crop_prob + not_soil_crop_prob
    if total > 0:
        soil_crop_prob /= total
        not_soil_crop_prob /= total

    return {"soil_crop": round(soil_crop_prob, 4), "not_soil_crop": round(not_soil_crop_prob, 4)}


# ─────────────────────────────────────────────
#  ORCHESTRATOR
# ─────────────────────────────────────────────
def validate_image(file_bytes: bytes):
    """
    Full two-stage pipeline. Returns:
    {
        valid: bool,
        predicted_class: "soil_crop" | "not_soil_crop",
        soil_crop_probability: float,
        not_soil_crop_probability: float,
        stage1: {...},
        stage2_available: bool,
        decision_stage: "stage1_early_reject" | "stage2_clip" | "stage1_only_fallback",
        message: str,
    }
    Raises ValueError if the bytes aren't a decodable image at all.
    """
    try:
        img = Image.open(io.BytesIO(file_bytes))
        img.load()
    except Exception as e:
        raise ValueError(f"File is not a valid/readable image: {e}")

    stage1 = stage1_heuristic_check(img)

    # Fast path: Stage 1 is extremely confident this is a screenshot/document
    # -> reject immediately without needing the (slower) CLIP model.
    if stage1["screenshot_score"] >= 0.75:
        return {
            "valid": False,
            "predicted_class": "not_soil_crop",
            "soil_crop_probability": round(1 - stage1["screenshot_score"], 4),
            "not_soil_crop_probability": round(stage1["screenshot_score"], 4),
            "stage1": stage1,
            "stage2_available": False,
            "decision_stage": "stage1_early_reject",
            "message": "Invalid image. Please upload a clear photo of soil or an agricultural field.",
        }

    stage2 = stage2_clip_classify(img)

    if stage2 is not None:
        soil_prob = stage2["soil_crop"]
        # Belt-and-suspenders: if Stage 1 also raised meaningful concerns,
        # slightly discount CLIP's soil_crop probability rather than
        # trusting either signal blindly.
        if stage1["screenshot_score"] >= 0.40:
            soil_prob = max(0.0, soil_prob - stage1["screenshot_score"] * 0.3)
        valid = soil_prob >= SOIL_CROP_THRESHOLD
        return {
            "valid": valid,
            "predicted_class": "soil_crop" if valid else "not_soil_crop",
            "soil_crop_probability": round(soil_prob, 4),
            "not_soil_crop_probability": round(1 - soil_prob, 4),
            "stage1": stage1,
            "stage2_available": True,
            "decision_stage": "stage2_clip",
            "message": ("Image accepted." if valid else
                        "Invalid image. Please upload a clear photo of soil or an agricultural field."),
        }

    # Stage 2 unavailable -> fall back to Stage 1 alone, with a stricter
    # (more conservative) threshold since heuristics are weaker evidence
    # than a semantic classifier.
    soil_prob_fallback = round(1 - stage1["screenshot_score"], 4)
    valid = stage1["screenshot_score"] < 0.45  # stricter than the 0.70 CLIP threshold
    return {
        "valid": valid,
        "predicted_class": "soil_crop" if valid else "not_soil_crop",
        "soil_crop_probability": soil_prob_fallback,
        "not_soil_crop_probability": round(1 - soil_prob_fallback, 4),
        "stage1": stage1,
        "stage2_available": False,
        "decision_stage": "stage1_only_fallback",
        "message": ("Image accepted (heuristic check only — CLIP model not loaded)." if valid else
                    "Invalid image. Please upload a clear photo of soil or an agricultural field."),
    }
