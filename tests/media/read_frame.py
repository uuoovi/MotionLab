"""Read the 8-bit duplicate of the printed frame number on a Soft Forms still."""

from PIL import Image


def read_frame(image: Image.Image) -> int:
    if image.size != (640, 360):
        raise ValueError("Expected an unscaled 640 × 360 image")
    gray = image.convert("L")
    n = 0
    for i in range(8):
        x = 128 + i * 6 + 2
        gray_level = gray.getpixel((x, 329))
        if 80 < gray_level < 160:
            raise ValueError("Frame code ambiguous")
        n = (n << 1) + (gray_level < 120)
    return n if n < 244 else n - 256
