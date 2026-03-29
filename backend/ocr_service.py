import re
import pytesseract
from PIL import Image


def extract_text_from_receipt(image_path: str):
    try:
        image = Image.open(image_path)
        text = pytesseract.image_to_string(image)
        return text.strip()
    except Exception:
        return ""


def parse_receipt_data(text: str):
    result = {
        "amount": None,
        "date": None,
        "merchant": None
    }

    if not text:
        return result

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if lines:
        result["merchant"] = lines[0]

    amount_match = re.search(r'(\d+[.,]\d{2})', text)
    if amount_match:
        result["amount"] = amount_match.group(1)

    date_match = re.search(r'(\d{2}[/-]\d{2}[/-]\d{2,4}|\d{4}[/-]\d{2}[/-]\d{2})', text)
    if date_match:
        result["date"] = date_match.group(1)

    return result