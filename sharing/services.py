from __future__ import annotations

import hashlib
import io

from PIL import Image, ImageDraw, ImageFont

BACKGROUND = (12, 59, 46)
FOREGROUND = (255, 255, 255)
ACCENT = (250, 204, 21)
SIZE = (1200, 630)


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - older Pillow
        return ImageFont.load_default()


def _fit_text(draw, text: str, font, max_width: int) -> str:
    if draw.textlength(text, font=font) <= max_width:
        return text
    while text and draw.textlength(text + "…", font=font) > max_width:
        text = text[:-1]
    return (text + "…") if text else ""


def render_og_image(product, quality: dict | None = None) -> bytes:
    image = Image.new("RGB", SIZE, BACKGROUND)
    draw = ImageDraw.Draw(image)
    draw.rectangle([(0, SIZE[1] - 96), (SIZE[0], SIZE[1])], fill=(8, 40, 31))

    name_font = _font(58)
    brand_font = _font(34)
    label_font = _font(28)
    brand = _fit_text(draw, product.brand or "Kume", brand_font, SIZE[0] - 160)
    name = _fit_text(draw, product.name or "Produto", name_font, SIZE[0] - 160)
    draw.text((80, 80), "Kume", font=label_font, fill=ACCENT)
    draw.text((80, 140), brand, font=brand_font, fill=(210, 230, 220))
    draw.text((80, 220), name, font=name_font, fill=FOREGROUND)

    if quality is not None:
        score = quality.get("score")
        label = str(quality.get("label") or "unknown")
        score_text = f"{score}/100 · {label}" if score is not None else label
        draw.rounded_rectangle([(80, 360), (560, 470)], radius=24, fill=(22, 101, 79))
        draw.text((112, 388), score_text, font=_font(40), fill=FOREGROUND)

    draw.text((80, SIZE[1] - 68), "Escaneie e veja se combina com você", font=_font(28), fill=(210, 230, 220))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def og_etag(product, quality: dict | None = None) -> str:
    raw = f"{product.id}:{product.data_version}:{product.name}:{product.brand}:{quality}:{product.updated_at}"
    return '"' + hashlib.sha256(raw.encode()).hexdigest()[:32] + '"'
