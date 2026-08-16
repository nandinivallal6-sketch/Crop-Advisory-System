"""
Image Validation API Blueprint
=================================
    POST /api/validate-image   (multipart/form-data, field name "image")

Runs the two-stage soil/crop image validator (services/image_validation_service.py)
BEFORE any soil/crop photo is accepted into the advisory flow. This is
deliberately a separate endpoint/blueprint from the crop-recommendation
simulator so it can be reused by any future crop-disease-detection module
without mixing concerns (see project README).
"""
import json
import logging
import os
import sqlite3
from datetime import datetime

from flask import Blueprint, jsonify, request

from services import image_validation_service as ivs

logger = logging.getLogger("krishimitra.image_validation")
image_validation_bp = Blueprint("image_validation", __name__)

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "database", "advisory.db")
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


@image_validation_bp.route("/api/validate-image", methods=["POST"])
def validate_image_route():
    if "image" not in request.files:
        return jsonify({"success": False, "error": "No 'image' file part in request"}), 400

    file = request.files["image"]
    if file.filename == "":
        return jsonify({"success": False, "error": "No file selected"}), 400

    file_bytes = file.read()
    if not file_bytes:
        return jsonify({"success": False, "error": "Uploaded file is empty"}), 400
    if len(file_bytes) > MAX_IMAGE_BYTES:
        return jsonify({"success": False, "error": f"File too large (max {MAX_IMAGE_BYTES // (1024*1024)} MB)"}), 400

    try:
        result = ivs.validate_image(file_bytes)
    except ValueError as e:
        # Not decodable as an image at all (corrupt file, non-image upload, etc.)
        return jsonify({
            "success": True,
            "valid": False,
            "predicted_class": "not_soil_crop",
            "soil_crop_probability": 0.0,
            "message": "Invalid image. Please upload a clear photo of soil or an agricultural field.",
            "error_detail": str(e),
        })
    except Exception as e:
        logger.exception("Image validation failed unexpectedly")
        return jsonify({"success": False, "error": "Image validation failed", "detail": str(e)}), 500

    try:
        conn = get_db()
        conn.execute(
            """INSERT INTO image_validations
               (session_id, filename, valid, predicted_class, soil_crop_probability,
                decision_stage, stage2_available, reasons_json, created_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (request.form.get("session_id", "guest"), file.filename, int(result["valid"]),
             result["predicted_class"], result["soil_crop_probability"], result["decision_stage"],
             int(result["stage2_available"]), json.dumps(result["stage1"]["reasons"]),
             datetime.now().isoformat())
        )
        conn.commit()
        conn.close()
    except Exception:
        logger.warning("Failed to log image_validations row", exc_info=True)

    return jsonify({"success": True, **result})
