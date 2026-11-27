"""vivid grading engine: pure NumPy color math, no UI.

Images are float32 arrays shaped (H, W, 3) with values in 0..1, in the photo's own
color space (iPhone photos are Display P3; the embedded ICC profile is carried through).

A *look* is a dict:
    {"auto":  {...kwargs for auto_normalize...},          # per-photo correction, runs first
     "color": [["op_name", {kwargs}], ...],               # per-pixel ops -> can be baked into a .cube LUT
     "fx":    [["fx_name", {kwargs}], ...]}               # spatial ops (clarity, vignette...) -> NOT in a LUT
Pipeline order is always: auto_normalize -> color ops -> fx ops.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageFilter, ImageOps

WORK_LONG_EDGE = 2400  # reference size: fx radii are defined at this long edge and scale with the image
LUMA = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


# ---------------------------------------------------------------- helpers
def luma(x):
    return (x @ LUMA)[..., None]


def set_luma(x, L, newL):
    """Move pixels to a new luminance. Uses a ratio (keeps saturation) in mids/highs, but an
    additive shift near black, where a ratio would blow tiny channel noise up into vivid color."""
    ratio = x * (newL / np.maximum(L, 1e-6))
    shift = x + (newL - L)
    w = smoothstep(0.0, 0.12, L)
    return w * ratio + (1 - w) * shift


def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def monotone_curve(points):
    """Fritsch-Carlson monotone cubic through (x, y) points in [0,1]. Returns f(x)."""
    pts = np.array(sorted(points), dtype=np.float64)
    xs, ys = pts[:, 0], pts[:, 1]
    h = np.diff(xs)
    d = np.diff(ys) / h
    m = np.empty_like(ys)
    m[0], m[-1] = d[0], d[-1]
    m[1:-1] = (d[:-1] + d[1:]) / 2
    for i in range(len(d)):
        if d[i] == 0:
            m[i] = m[i + 1] = 0
        else:
            a, b = m[i] / d[i], m[i + 1] / d[i]
            s = a * a + b * b
            if s > 9:
                t = 3 / np.sqrt(s)
                m[i], m[i + 1] = t * a * d[i], t * b * d[i]
    # sample into a dense table for speed
    grid = np.linspace(0, 1, 4096)
    idx = np.clip(np.searchsorted(xs, grid) - 1, 0, len(h) - 1)
    t = (grid - xs[idx]) / h[idx]
    t2, t3 = t * t, t * t * t
    table = ((2 * t3 - 3 * t2 + 1) * ys[idx] + (t3 - 2 * t2 + t) * h[idx] * m[idx]
             + (-2 * t3 + 3 * t2) * ys[idx + 1] + (t3 - t2) * h[idx] * m[idx + 1])
    table = np.clip(table, 0, 1).astype(np.float32)
    return lambda x: np.interp(np.clip(x, 0, 1), grid, table).astype(np.float32)


def rgb_to_hsv(x):
    r, g, b = x[..., 0], x[..., 1], x[..., 2]
    mx, mn = x.max(-1), x.min(-1)
    d = mx - mn
    h = np.zeros_like(mx)
    nz = d > 1e-6
    rc = np.where(nz, (mx - r) / np.where(nz, d, 1), 0)
    gc = np.where(nz, (mx - g) / np.where(nz, d, 1), 0)
    bc = np.where(nz, (mx - b) / np.where(nz, d, 1), 0)
    h = np.where(r == mx, bc - gc, np.where(g == mx, 2 + rc - bc, 4 + gc - rc))
    h = np.where(nz, (h / 6) % 1, 0)
    s = np.where(mx > 1e-6, d / np.where(mx > 1e-6, mx, 1), 0)
    return np.stack([h, s, mx], -1)


def hsv_to_rgb(x):
    h, s, v = x[..., 0], x[..., 1], x[..., 2]
    i = np.floor(h * 6).astype(int) % 6
    f = h * 6 - np.floor(h * 6)
    p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
    conds = [i == k for k in range(6)]
    r = np.select(conds, [v, q, p, p, t, v])
    g = np.select(conds, [t, v, v, q, p, p])
    b = np.select(conds, [p, p, t, v, v, q])
    return np.stack([r, g, b], -1)


# ---------------------------------------------------------------- color ops (LUT-able)
def op_white_balance(x, temp=0.0, tint=0.0):
    """temp > 0 warmer, < 0 cooler; tint > 0 magenta, < 0 green. ~0.1 is a strong shift."""
    gain = np.array([1 + temp, 1 - tint * 0.6, 1 - temp], dtype=np.float32)
    y = x * gain
    return y * (luma(x) / np.maximum(luma(y), 1e-6))  # keep brightness


def op_exposure(x, stops=0.0):
    return x * (2.0 ** stops)


def op_contrast(x, amount=0.0, pivot=0.45):
    """S-curve contrast on luminance (keeps hue). amount ~ -0.5..1."""
    a = amount
    f = monotone_curve([(0, 0), (pivot * 0.5, pivot * 0.5 * (1 - 0.35 * a)),
                        (pivot, pivot), (pivot + (1 - pivot) * 0.5,
                        pivot + (1 - pivot) * 0.5 * (1 + 0.35 * a)), (1, 1)])
    L = luma(x)
    return set_luma(x, L, f(L))


def op_curve(x, points, channel="rgb"):
    """Tone curve. channel: rgb | r | g | b | luma."""
    f = monotone_curve(points)
    if channel == "rgb":
        return f(x)
    if channel == "luma":
        L = luma(x)
        return set_luma(x, L, f(L))
    i = "rgb".index(channel)
    y = x.copy()
    y[..., i] = f(x[..., i])
    return y


def op_levels(x, black=0.0, white=1.0, out_black=0.0, out_white=1.0):
    """Input levels + output levels. out_black > 0 gives a faded/matte look."""
    y = np.clip((x - black) / (white - black), 0, None)
    return out_black + y * (out_white - out_black)


def skin_weight(x):
    """0..1 mask of skin-like colors (orange hues, moderate saturation). Per-pixel, so LUT-safe."""
    hsv = rgb_to_hsv(np.clip(x, 0, 1))
    hd = np.abs((hsv[..., 0] * 360 - 18 + 180) % 360 - 180)
    w = ((1 - smoothstep(12, 28, hd)) * smoothstep(0.12, 0.25, hsv[..., 1])
         * (1 - smoothstep(0.55, 0.75, hsv[..., 1])) * smoothstep(0.12, 0.3, hsv[..., 2]))
    return w[..., None].astype(np.float32)


def op_saturation(x, amount=1.0, protect_skin=0.0):
    """protect_skin 0..1: how much skin tones are exempt from the change."""
    L = luma(x)
    k = amount if not protect_skin else 1 + (amount - 1) * (1 - protect_skin * skin_weight(x))
    return L + (x - L) * k


def op_vibrance(x, amount=0.0, protect_skin=0.0, protect_neutrals=0.0):
    """Boost low-saturation colors more than already-saturated ones.
    protect_neutrals: keep near-grey pixels grey (stops faint casts in walls/concrete being amplified)."""
    L = luma(x)
    sat = (x.max(-1, keepdims=True) - x.min(-1, keepdims=True))
    a = amount if not protect_skin else amount * (1 - protect_skin * skin_weight(x))
    if protect_neutrals:
        a = a * (1 - protect_neutrals * (1 - smoothstep(0.03, 0.1, sat)))
    k = 1 + a * (1 - np.clip(sat * 1.5, 0, 1))
    return L + (x - L) * k


def op_skin(x, sat=1.0, light=0.0, hue_shift=0.0):
    """Adjust only skin tones: saturation scale, brightness lift, hue shift (degrees, + = yellower)."""
    w = skin_weight(x)
    hsv = rgb_to_hsv(np.clip(x, 0, None))
    hsv[..., 0] = (hsv[..., 0] + w[..., 0] * hue_shift / 360) % 1
    hsv[..., 1] = np.clip(hsv[..., 1] * (1 + w[..., 0] * (sat - 1)), 0, 1)
    hsv[..., 2] = hsv[..., 2] * (1 + w[..., 0] * light)
    return hsv_to_rgb(hsv)


def op_split_tone(x, shadows=(0, 0, 0), highlights=(0, 0, 0), strength=1.0, balance=0.0):
    """Tint shadows / highlights with RGB offsets (e.g. [-0.04, 0.02, 0.05])."""
    L = luma(x)
    hm = smoothstep(0.35 + balance * 0.3, 0.95, L)
    sm = 1 - smoothstep(0.05, 0.55 + balance * 0.3, L)
    y = x + strength * (sm * np.array(shadows, np.float32) + hm * np.array(highlights, np.float32))
    return y


def op_lgg(x, lift=(0, 0, 0), gamma=(1, 1, 1), gain=(1, 1, 1)):
    """ASC-CDL-ish lift/gamma/gain per channel."""
    lift, gamma, gain = (np.array(v, np.float32) for v in (lift, gamma, gain))
    y = np.clip(x * gain + lift * (1 - x), 0, None)
    return y ** (1 / gamma)


def op_hue_pull(x, center, width, target=None, amount=0.0, sat=1.0, light=0.0, protect_skin=0.0, min_sat=None):
    """Within a hue band (degrees), pull hue toward target, scale saturation, shift value.
    Useful for teal/orange, taming greens, etc."""
    hsv = rgb_to_hsv(np.clip(x, 0, None))
    h = hsv[..., 0] * 360
    dist = (h - center + 180) % 360 - 180
    ramp = np.clip(hsv[..., 1] * 4, 0, 1) if min_sat is None else smoothstep(min_sat * 0.5, min_sat * 1.5, hsv[..., 1])
    w = np.exp(-0.5 * (dist / (width / 2)) ** 2) * ramp
    if protect_skin:
        w = w * (1 - protect_skin * skin_weight(x)[..., 0])
    if target is not None:
        delta = (target - h + 180) % 360 - 180
        hsv[..., 0] = ((h + w * amount * delta) % 360) / 360
    hsv[..., 1] = np.clip(hsv[..., 1] * (1 + w * (sat - 1)), 0, 1)
    hsv[..., 2] = hsv[..., 2] * (1 + w * light)
    return hsv_to_rgb(hsv)


def op_mono(x, mix=(0.30, 0.59, 0.11), tone=(0, 0, 0)):
    """Black & white via channel mixer; optional tint offset for toning."""
    m = np.array(mix, np.float32)
    L = (x @ (m / m.sum()))[..., None]
    return np.repeat(L, 3, -1) + np.array(tone, np.float32) * (1 - np.abs(2 * L - 1))


def op_mixer(x, matrix=((1, 0, 0), (0, 1, 0), (0, 0, 1)), keep_luma=True):
    """Channel mixer (like Lightroom Calibration / Resolve RGB mixer): out = matrix @ rgb per pixel.
    Each row says how much of the input r, g, b feeds that output channel. keep_luma holds brightness."""
    m = np.array(matrix, np.float32)
    y = np.clip(x @ m.T, 0, None)
    return y * (luma(x) / np.maximum(luma(y), 1e-6)) if keep_luma else y


def op_fade(x, black=0.0, white=1.0, tint=(0, 0, 0)):
    """Matte/faded film ends: lift pure black to `black`, pull pure white to `white`, tint the lifted blacks."""
    t = np.array(tint, np.float32)
    return black + x * (white - black) + t * (1 - smoothstep(0.0, 0.5, luma(x)))


COLOR_OPS = {
    "white_balance": op_white_balance, "exposure": op_exposure, "contrast": op_contrast,
    "curve": op_curve, "levels": op_levels, "saturation": op_saturation,
    "vibrance": op_vibrance, "skin": op_skin, "split_tone": op_split_tone, "lgg": op_lgg,
    "hue_pull": op_hue_pull, "mono": op_mono, "mixer": op_mixer, "fade": op_fade,
}


# ---------------------------------------------------------------- fx ops (spatial, not LUT-able)
def fx_vignette(x, strength=0.3, radius=0.75, softness=0.5, seed=None):
    h, w = x.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    ar = w / h
    d = np.sqrt(((xx / w - 0.5) * 2 * ar / max(ar, 1)) ** 2 + ((yy / h - 0.5) * 2 / max(1 / ar, 1)) ** 2) / np.sqrt(2)
    mask = 1 - strength * smoothstep(radius - softness, radius + softness * 0.5, d)
    return x * mask[..., None]


def fx_grain(x, amount=0.04, size=1.0, seed=7, scale_ref=WORK_LONG_EDGE):
    """Film grain, strongest in midtones. size scales with resolution so full-res matches preview."""
    h, w = x.shape[:2]
    px = size * max(h, w) / scale_ref
    if px < 1:  # preview smaller than the reference size: grain averages out when a full-res image is shrunk
        amount, px = amount * px, 1.0
    rng = np.random.default_rng(seed)
    sh, sw = max(1, int(h / px)), max(1, int(w / px))
    n = rng.standard_normal((sh, sw)).astype(np.float32)
    if (sh, sw) != (h, w):
        n = np.asarray(Image.fromarray(n, mode="F").resize((w, h), Image.BICUBIC))
        n = n / (n.std() + 1e-6)
    L = luma(np.clip(x, 0, 1))
    weight = 0.4 + 0.6 * (1 - np.abs(2 * L - 1))
    return x + amount * n[..., None] * weight


def fx_glow(x, radius=20, amount=0.2, threshold=0.6, scale_ref=WORK_LONG_EDGE):
    """Soft highlight bloom (screen blend)."""
    h, w = x.shape[:2]
    r = radius * max(h, w) / scale_ref
    hi = np.clip((x - threshold) / (1 - threshold), 0, 1)
    img = Image.fromarray((hi * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(r))
    b = np.asarray(img, np.float32) / 255 * amount
    return 1 - (1 - np.clip(x, 0, 1)) * (1 - b)


def fx_halation(x, radius=10, amount=0.4, threshold=0.75, color=(1.0, 0.28, 0.12), scale_ref=WORK_LONG_EDGE):
    """Film halation: a red-orange glow bleeding out of bright highlights (light scattering back through
    film with no anti-halation layer). Strongest around small bright sources."""
    h, w = x.shape[:2]
    r = radius * max(h, w) / scale_ref
    hi = smoothstep(threshold, 1.0, luma(np.clip(x, 0, 1))[..., 0]).astype(np.float32)
    spread = gaussian_blur(hi, r)
    # Small sources (lamps, neon) spread thin, so the blurred mask is boosted; the source itself stays as is.
    glow = (np.clip(spread * 3.0, 0, 1) * (1 - hi))[..., None] * np.array(color, np.float32) * amount
    return 1 - (1 - np.clip(x, 0, 1)) * (1 - glow)


def _box_blur_1d(a, r, axis):
    r = max(1, int(r))
    pad = [(0, 0)] * a.ndim
    pad[axis] = (r + 1, r)
    c = np.cumsum(np.pad(a, pad, mode="edge"), axis=axis, dtype=np.float64)
    n = a.shape[axis]
    hi = np.take(c, np.arange(2 * r + 1, 2 * r + 1 + n), axis=axis)
    lo = np.take(c, np.arange(0, n), axis=axis)
    return ((hi - lo) / (2 * r + 1)).astype(np.float32)


def _resize_f(a, size):
    return np.asarray(Image.fromarray(np.ascontiguousarray(a, np.float32), mode="F").resize(size, Image.BILINEAR),
                      np.float32)


def gaussian_blur(a, sigma):
    """Float-precise Gaussian approximation (3 passes of a box blur).
    Big blurs run on a downsampled copy and are upsampled: same look, many times faster on 24-48MP photos."""
    k = int(sigma // 6)
    if k >= 2 and min(a.shape[:2]) // k >= 8:
        h, w = a.shape[:2]
        small = _resize_f(a, (max(1, w // k), max(1, h // k)))
        return _resize_f(gaussian_blur(small, sigma / k), (w, h))
    r = sigma * np.sqrt(12 / 3 + 1) / 2
    for _ in range(3):
        a = _box_blur_1d(_box_blur_1d(a, r, 0), r, 1)
    return a


def fx_clarity(x, amount=0.3, radius=40, protect_skin=True, scale_ref=WORK_LONG_EDGE):
    """Local (midtone) contrast, like Lightroom's Clarity. Works on luminance so colors don't shift."""
    h, w = x.shape[:2]
    r = radius * max(h, w) / scale_ref
    L = luma(np.clip(x, 0, 1))[..., 0]
    blur = gaussian_blur(L, r)
    detail = np.clip(L - blur, -0.06, 0.06)  # cap -> no halos at strong edges
    mid = 1 - np.abs(2 * L - 1) ** 2  # protect deep shadows / bright highlights
    if protect_skin:
        k = max(1, max(h, w) // 1200)  # mask is blurred anyway; compute it on a small copy
        xs = np.clip(x[::k, ::k], 0, 1)
        hsv = rgb_to_hsv(xs)
        hd = np.abs((hsv[..., 0] * 360 - 22 + 180) % 360 - 180)
        skin = (1 - smoothstep(12, 28, hd)) * smoothstep(0.15, 0.3, hsv[..., 1]) * smoothstep(0.2, 0.35, hsv[..., 2])
        skin = gaussian_blur(skin.astype(np.float32), 6 * max(h, w) / scale_ref / k)
        if k > 1:
            skin = _resize_f(skin, (w, h))
        mid = mid * (1 - 0.9 * np.clip(skin * 1.5, 0, 1))
    newL = np.clip(L + amount * detail * mid * 2, 0, 1)
    return set_luma(x, L[..., None], newL[..., None])


def fx_dodge(x, center=(0.29, 0.55), radius=0.22, stops=0.25, warmth=0.0):
    """Radial exposure lift on the subject (center = fraction of width/height)."""
    h, w = x.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    d = np.sqrt(((xx / w - center[0]) * w / h) ** 2 + (yy / h - center[1]) ** 2)
    m = (1 - smoothstep(radius * 0.3, radius, d))[..., None]
    y = x * (2.0 ** (stops * m))
    if warmth:
        y = y + m * warmth * np.array([1, 0.3, -1], np.float32) * y
    return y


FX_OPS = {"vignette": fx_vignette, "grain": fx_grain, "glow": fx_glow, "halation": fx_halation,
          "clarity": fx_clarity, "dodge": fx_dodge}


# ---------------------------------------------------------------- pipeline
def apply_color(x, ops):
    for name, kw in ops:
        x = COLOR_OPS[name](x, **kw)
    return np.clip(x, 0, 1)


def apply_fx(x, ops):
    for name, kw in ops:
        x = FX_OPS[name](x, **kw)
    return np.clip(x, 0, 1)


def grade(x, look):
    return apply_fx(apply_color(x, look.get("color", [])), look.get("fx", []))


def load(path, long_edge=None):
    import pillow_heif
    pillow_heif.register_heif_opener()
    im = Image.open(path)
    im = ImageOps.exif_transpose(im).convert("RGB")
    icc = im.info.get("icc_profile") or Image.open(path).info.get("icc_profile")
    if long_edge and max(im.size) > long_edge:
        s = long_edge / max(im.size)
        im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    return np.asarray(im, np.float32) / 255, icc


def to_image(x):
    return Image.fromarray((np.clip(x, 0, 1) * 255 + 0.5).astype(np.uint8))


def save_jpeg(img, path, icc=None, exif=None, quality=95):
    kw = dict(quality=quality, subsampling=0, optimize=True)
    if icc:
        kw["icc_profile"] = icc
    if exif:
        kw["exif"] = exif
    img.save(path, **kw)




def write_cube(path, look_color_ops, size=33, title="grade"):
    g = np.linspace(0, 1, size, dtype=np.float32)
    # .cube order: red changes fastest, then green, then blue
    b, gg, r = np.meshgrid(g, g, g, indexing="ij")
    grid = np.stack([r, gg, b], -1).reshape(-1, 1, 3)
    out = apply_color(grid, look_color_ops).reshape(-1, 3)
    with open(path, "w") as f:
        f.write(f'TITLE "{title}"\nLUT_3D_SIZE {size}\nDOMAIN_MIN 0.0 0.0 0.0\nDOMAIN_MAX 1.0 1.0 1.0\n')
        for v in out:
            f.write(f"{v[0]:.6f} {v[1]:.6f} {v[2]:.6f}\n")




def auto_normalize(x, exposure=0.7, wb=0.5, target=0.40, max_stops=1.0, max_down=0.0):
    """Per-photo correction BEFORE the look, so one look fits many photos.
    exposure: fraction of the way to pull average brightness to `target` (0 = off). Never darkens by
      default (max_down=0): bright skies/backdrops fool the meter, and dark moods are usually intended.
    wb: fraction of the way to neutralize a color cast (gray-world on non-vivid midtones; 0 = off).
    Partial strengths keep intentional moods (sunsets, candlelight) partly intact."""
    info = {}
    k = max(1, max(x.shape[:2]) // 1200)  # statistics only -> a small copy is plenty
    L = luma(x[::k, ::k])[..., 0]
    if exposure:
        m = (L > 0.02) & (L < 0.98)
        avg = float(np.exp(np.log(np.clip(L[m], 1e-3, 1)).mean())) if m.any() else 0.4
        stops = float(np.clip(np.log2(target / avg) * exposure, -max_down, max_stops))
        x = x * 2 ** stops
        info["exposure"] = round(stops, 2)
    if wb:
        xs = x[::k, ::k]
        hsv = rgb_to_hsv(np.clip(xs, 0, 1))
        L2 = luma(np.clip(xs, 0, 1))[..., 0]
        m = (hsv[..., 1] < 0.45) & (L2 > 0.12) & (L2 < 0.9)
        if m.mean() > 0.05:
            means = xs[m].mean(0)
            gains = np.clip(means.mean() / np.maximum(means, 1e-3), 0.75, 1.33)
            gains = 1 + wb * (gains - 1)
            y = x * gains.astype(np.float32)
            x = y * (luma(x) / np.maximum(luma(y), 1e-6))  # keep brightness
            info["wb_gains"] = [round(float(g), 3) for g in gains]
    return x, info




# ---------------------------------------------------------------- fast path: bake color ops into a 3D LUT
def bake_lut(color_ops, size=65):
    """Evaluate the per-pixel color ops once on a size^3 grid. Returns array [r, g, b, 3]."""
    g = np.linspace(0, 1, size, dtype=np.float32)
    r, gg, b = np.meshgrid(g, g, g, indexing="ij")
    grid = np.stack([r, gg, b], -1).reshape(-1, 1, 3)
    return apply_color(grid, color_ops).reshape(size, size, size, 3).astype(np.float32)


def apply_lut(x, lut):
    """3D-LUT lookup using Pillow's C trilinear implementation (input quantized to 8 bit)."""
    size = lut.shape[0]
    table = np.ascontiguousarray(lut.transpose(2, 1, 0, 3)).reshape(-1)  # Pillow wants r fastest
    img = Image.fromarray((np.clip(x, 0, 1) * 255 + 0.5).astype(np.uint8))
    out = img.filter(ImageFilter.Color3DLUT(size, table, channels=3))
    return np.asarray(out, np.float32) / 255
