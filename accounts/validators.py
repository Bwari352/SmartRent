import hashlib
import hmac
from pathlib import Path
import re

from django.conf import settings
from django.core.exceptions import ValidationError


MAX_VERIFICATION_DOCUMENT_SIZE = 10 * 1024 * 1024
ALLOWED_DOCUMENT_SIGNATURES = {
    ".pdf": (b"%PDF-",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
}


def validate_verification_document(uploaded_file):
    extension = Path(uploaded_file.name).suffix.lower()
    signatures = ALLOWED_DOCUMENT_SIGNATURES.get(extension)
    if signatures is None:
        raise ValidationError(
            "Upload a PDF, JPG, JPEG or PNG verification document."
        )
    if uploaded_file.size > MAX_VERIFICATION_DOCUMENT_SIZE:
        raise ValidationError(
            "Verification documents must be 10 MB or smaller."
        )

    original_position = uploaded_file.tell()
    try:
        header = uploaded_file.read(16)
    finally:
        uploaded_file.seek(original_position)
    if not any(header.startswith(signature) for signature in signatures):
        raise ValidationError(
            "The uploaded file does not match its PDF, JPG or PNG extension."
        )


def normalize_identity_number(value):
    return re.sub(r"[\s/-]", "", value).upper()


def hash_identity_number(value):
    normalized = normalize_identity_number(value)
    key = settings.LANDLORD_IDENTITY_HASH_KEY.encode("utf-8")
    return hmac.new(
        key,
        normalized.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
