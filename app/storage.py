from io import BytesIO
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from app.gateway import MAX_IMAGE, GenerationError


def normalize_image(raw: bytes) -> bytes:
    if len(raw) > MAX_IMAGE:
        raise GenerationError("invalid_image")
    try:
        with Image.open(BytesIO(raw), formats=["PNG", "JPEG", "WEBP"]) as image:
            if image.width * image.height > 4096 * 4096 or getattr(image, "is_animated", False):
                raise GenerationError("invalid_image")
            image.thumbnail((1280, 1280))
            clean = Image.new("RGB", image.size)
            clean.paste(image.convert("RGB"))
            output = BytesIO()
            clean.save(output, "WEBP", quality=86)
            return output.getvalue()
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
        raise GenerationError("invalid_image") from None


def store_image(root: Path, job: str, data: bytes) -> None:
    with (root / f"{job}.webp").open("xb") as target:
        target.write(data)
