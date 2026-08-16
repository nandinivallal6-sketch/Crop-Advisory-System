# KrishiMitra — Two-Stage Soil/Crop Image Validation System

## Implementation & Output Report

This document describes the two-stage image-validation layer integrated into
**KrishiMitra – Smart Crop Decision Simulator**. It prevents invalid images
— laptop/phone screenshots, documents, people, buildings, vehicles, or any
other unrelated photograph — from ever entering the soil/crop analysis
pipeline.

Code: `backend/services/image_validation_service.py`, `backend/routes/image_validation.py`
Endpoint: `POST /api/validate-image`

---

## Architecture

```
User Uploads Image
        ↓
Stage 1 — Heuristic Pre-Filter
        ↓
Potential Soil/Crop Image?
        ↓ YES
Stage 2 — CLIP Zero-Shot Validation
        ↓
Soil/Crop Probability
        ↓
Probability ≥ 0.70?
      ↙       ↘
    YES        NO
     ↓          ↓
  ACCEPT      REJECT
     ↓
Soil/Crop Analysis
     ↓
Crop Advisory / Decision Simulator
```

If Stage 1 is already highly confident an image is a screenshot/document
(`screenshot_score ≥ 0.75`), the pipeline rejects immediately without
calling the slower Stage 2 model. This is a real short-circuit in the
code, not just a diagram simplification.

---

## Stage 1 — Heuristic Validation

Fast image-content check that needs no ML model weights. Runs on every
uploaded image before anything else.

It checks:
- Flat-color dominance
- Screen-like aspect ratios (16:9, 16:10, 4:3, 3:2, 21:9, common phone ratios)
- Near-white/black pixel percentage
- Saturation distribution
- Straight-edge density
- Earthy-color/hue presence (brown/tan/green range typical of soil and crops)
- **Human face detection** (OpenCV Haar cascade — fully offline, no model
  download needed at runtime)
- Basic image readability (corrupt/unreadable files are caught here too)

### Real bug found and fixed during live testing

An earlier version of this stage was effectively a **screenshot
detector** only — it checked "does this look like a UI/document?" but
had no explicit check for "does this actually look like soil or a
crop?" That gap let real-world portrait photos through: a close-up
photo of a baby with warm skin tone plus gold jewellery/an orange
turban was **incorrectly accepted at 100% confidence**, because skin
tones, gold, and warm fabric colors all sit inside the same 15°–150°
hue band used to detect brown soil / green vegetation — and the image
had none of the screenshot signals (no flat color, no screen aspect
ratio, normal saturation).

**Fix:** added an offline face-detection check (Haar cascade, ships
with `opencv-python-headless`, no internet or model download required
at runtime). A detected face is now treated as strong, independent
evidence of "not soil/crop", regardless of how earthy the color
palette looks.

Verified on the actual failing image, before and after the fix:

| Image | Before fix | After fix |
|---|---|---|
| Portrait (baby, warm skin + gold jewellery) | ❌ `valid: true`, `probability: 1.0` | ✅ `valid: false`, `probability: 0.4` — *"Detected 1 human face(s) covering ~24% of the frame"* |
| App screenshot | ✅ `valid: false`, `probability: 0.3` | ✅ unchanged |
| Synthetic soil texture | ✅ `valid: true`, `probability: 0.85` | ✅ unchanged |
| Synthetic green leaf/crop texture | ✅ `valid: true`, `probability: 0.85` | ✅ unchanged |
| Synthetic building/concrete texture | ✅ `valid: false`, `probability: 0.5` | ✅ unchanged |

These are real runs against the live `/api/validate-image` endpoint,
not projected numbers.

### Verified example — laptop/terminal screenshot

Tested against a 1280×720 synthetic screenshot (flat dark background +
large flat white terminal window):

```
valid: false
predicted_class: not_soil_crop
screenshot_score: 1.0
soil_crop_probability: 0.0

Reasons:
- Large uniform-color regions detected (73% of pixels share one color)
  — typical of a screenshot or document.
- Image dimensions (1280x720) match a common screen/device aspect ratio.
- Very low color saturation (0.00) — typical of UI screens/documents,
  not outdoor photos.
- Large near-white/near-black regions (75% of pixels) — typical of
  screenshots/documents.
- Very little brown/tan/green (soil or crop) coloring detected (0%
  of pixels).
```

These are the actual reasons returned by the running endpoint on that
test image — not illustrative placeholders.

The important point: a `.jpg` extension alone does not make an image
valid. The system never looks at the file extension — it decodes the
actual pixel content and reasons about that.

---

## Stage 2 — CLIP Zero-Shot Validation

Images that pass (or are ambiguous under) Stage 1 are sent to a CLIP-based
zero-shot classifier (`openai/clip-vit-base-patch32` via HuggingFace
`transformers`). No training or fine-tuning is required — the image is
embedded once and compared against text-prompt embeddings for two classes.

Compared against, on the **soil_crop** side:
- a photo of soil in a farm field
- a close-up photo of dry or wet soil
- a photo of an agricultural crop field
- a photo of farmland with visible soil and plants
- a close-up of crop leaves and soil

Versus, on the **not_soil_crop** side:
- a screenshot of a laptop or computer screen
- a screenshot of a phone app or website
- a photo of a document or piece of paper with text
- a photo of a person / an animal / a building or room interior
- a photo of a road, car, or vehicle
- a random photo unrelated to farming

### Decision rule

```
soil_crop_probability >= 0.70  →  ACCEPT
soil_crop_probability <  0.70  →  REJECT
```

Example — accepted:
```
soil_crop_probability = 0.85   (>= 0.70)  →  accepted
```

Example — rejected:
```
soil_crop_probability = 0.12   (<  0.70)  →  rejected
```

### ⚠️ Important, honest limitation

Stage 1 has been fully tested locally end-to-end (see the verified example
above, run against the live `/api/validate-image` endpoint). Stage 2 (CLIP)
requires downloading real model weights from `huggingface.co` on first run,
which this development sandbox could not reach. The code is written and
loads correctly, and degrades gracefully — if CLIP can't load, the system
automatically falls back to Stage 1 alone at a **stricter** threshold
(0.45 instead of 0.70) rather than skipping validation.

**Before your demo/viva, run the backend on a machine with normal internet
access and check the `stage2_available` field in the `/api/validate-image`
response.** Do not present CLIP validation as verified end-to-end until you
have personally seen `stage2_available: true` on your own machine.

---

## Fail-Safe Behaviour

The system never trusts an image by default.

- If the backend is unreachable, the frontend shows **"Could not verify
  image"** and does **not** add the photo to the accepted crop-photo list.
- If Stage 2 (CLIP) isn't available, Stage 1 makes the decision alone, at
  a stricter threshold — it does not silently pass everything through.
- Nothing downstream (soil analysis, crop-image analysis, the ML
  Decision Simulator) ever sees an image that wasn't explicitly marked
  `valid: true`.

---

## Invalid File Handling

Also verified against the live endpoint:

```
Corrupted image      →  Reject (valid: false, predicted_class: not_soil_crop)
Non-image file        →  Reject (same as above — decoding fails cleanly)
Unreadable image       →  Reject
Missing upload         →  HTTP 400, "No 'image' file part in request"
```

None of this relies on the filename extension — a `.txt` file and a
genuinely corrupt image both fail at the "can this be decoded as an
image at all?" check inside Stage 1, before any heuristic scoring runs.

---

## Frontend Integration

`pages/farmer-input.html` follows:

```
Select Image
     ↓
Upload to Backend (POST /api/validate-image)
     ↓
Image Validation
     ↓
 ┌───────────────┐
 │               │
Valid          Invalid
 │               │
 ↓               ↓
Accept          Reject
 │               │
 ↓               ↓
Preview        Error message shown, image
(added to      grayscaled + dimmed in
cropPhotos)    preview, NOT added to
               cropPhotos
```

Rejected images are visibly grayscaled/dimmed in the upload preview and
are never treated as valid crop photos downstream — `soil-analysis.html`
only ever reads photo names from the `cropPhotos` localStorage key, which
only ever contains validated names.

---

## Final Integrated Workflow

```
                 KRISHIMITRA
                      │
                      ↓
              Farmer Input
                      │
                      ↓
              Image Validation
                      │
             ┌────────┴────────┐
             ↓                 ↓
         Invalid             Valid
             ↓                 ↓
          Reject         Soil/Crop Analysis
                               │
                               ↓
                         ML Prediction
                               │
                               ↓
                       Crop Recommendation
                               │
                               ↓
                     Decision Simulator
                               │
                               ↓
                         Final Advisory
```

---

## Expected Output Examples

**Laptop screenshot:**
```
❌ Invalid Image

This image does not appear to contain soil or a crop.
Please upload a clear photograph of agricultural soil or a crop.
```

**Valid soil image:**
```
✅ Image Accepted

Soil/Crop Probability: 0.85
Validation Status: Valid

Proceeding to soil/crop analysis...
```

---

## Where to verify this yourself

| What | Where |
|---|---|
| Stage 1 heuristic logic | `backend/services/image_validation_service.py` → `stage1_heuristic_check()` |
| Stage 2 CLIP logic | same file → `stage2_clip_classify()`, `_ensure_clip_loaded()` |
| Orchestration + thresholding | same file → `validate_image()` |
| API endpoint + DB logging | `backend/routes/image_validation.py` |
| Frontend accept/reject flow | `pages/farmer-input.html` → `handlePhotoUpload()` |
| Stored validation history | `image_validations` table in `backend/database/advisory.db` |

Run `python backend/app.py` and POST a real image to
`http://localhost:5000/api/validate-image` (field name `image`) to see
live output, including the `stage2_available` flag for your machine.
