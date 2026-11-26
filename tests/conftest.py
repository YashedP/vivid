import numpy as np
import pytest
from PIL import Image


def hsv_pixel(h_deg, s, v):
    import colorsys
    return np.array(colorsys.hsv_to_rgb(h_deg / 360, s, v), np.float32)


@pytest.fixture
def swatches():
    """A synthetic test card: skin, grey, foliage, sky, dark and bright patches (64x64 each)."""
    tiles = {
        "skin": hsv_pixel(18, 0.35, 0.65),
        "grey": np.array([0.5, 0.5, 0.5], np.float32),
        "warm_grey": np.array([0.52, 0.5, 0.47], np.float32),
        "foliage": hsv_pixel(70, 0.3, 0.45),
        "sky": hsv_pixel(212, 0.4, 0.85),
        "red_rock": hsv_pixel(18, 0.7, 0.6),
    }
    return tiles


def make_card(tiles, size=64):
    cols = list(tiles.values())
    img = np.concatenate([np.tile(c, (size, size, 1)) for c in cols], axis=1)
    return img.astype(np.float32)


@pytest.fixture
def photo_dir(tmp_path):
    """A folder with two small 'photos' with EXIF dates, plus a name clash (same stem, different ext)."""
    rng = np.random.default_rng(0)
    d = tmp_path / "trip"
    d.mkdir()
    for name, fmt in [("IMG_0001.jpg", "JPEG"), ("IMG_0002.jpg", "JPEG"), ("IMG_0002.png", "PNG")]:
        arr = (rng.random((120, 160, 3)) * 0.6 * 255 + 40).astype(np.uint8)
        im = Image.fromarray(arr)
        exif = Image.Exif()
        exif[0x0132] = "2026:07:18 11:30:00"  # DateTime
        exif[0x0112] = 1
        if fmt == "JPEG":
            im.save(d / name, fmt, exif=exif.tobytes())
        else:
            im.save(d / name, fmt)
    return d
