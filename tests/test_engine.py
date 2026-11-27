import numpy as np

from vivid import engine
from vivid.pipeline import Options, grade_array, resolve_look

from conftest import make_card


def tile_mean(img, i, size=64):
    return img[:, i * size:(i + 1) * size].reshape(-1, 3).mean(0)


def sat(rgb):
    return (rgb.max() - rgb.min()) / max(rgb.max(), 1e-6)


def graded_card(swatches, strength=100, **kw):
    x = make_card(swatches)
    look = resolve_look(Options(strength=strength, clarity=False, vignette=False, **kw))
    return x, grade_array(x, look, strength)


def test_output_shape_and_range(swatches):
    x, y = graded_card(swatches)
    assert y.shape == x.shape and y.dtype == np.float32
    assert y.min() >= 0 and y.max() <= 1


def test_skin_is_protected(swatches):
    x, y = graded_card(swatches, auto_exposure=False, auto_wb=False)
    before, after = tile_mean(x, 0), tile_mean(y, 0)
    assert abs(sat(after) - sat(before)) < 0.04, "skin saturation should barely move"
    assert np.abs(after - before).max() < 0.06


def test_neutrals_stay_neutral(swatches):
    x, y = graded_card(swatches, auto_exposure=False, auto_wb=False)
    for i in (1, 2):  # grey, warm grey (+0.03 allows the 8-bit LUT fast path's rounding)
        assert sat(tile_mean(y, i)) <= sat(tile_mean(x, i)) + 0.03


def test_scenery_gets_more_vivid(swatches):
    x, y = graded_card(swatches, auto_exposure=False, auto_wb=False)
    for i in (3, 4):  # foliage, sky
        assert sat(tile_mean(y, i)) > sat(tile_mean(x, i)) + 0.05


def test_strength_zero_is_only_auto_correction(swatches):
    x = make_card(swatches)
    look = resolve_look(Options(strength=0, auto_exposure=False, auto_wb=False))
    assert np.allclose(grade_array(x, look, 0), x, atol=1e-6)


def test_auto_exposure_never_darkens_but_brightens_dark():
    bright = np.full((50, 50, 3), 0.8, np.float32)
    y, info = engine.auto_normalize(bright, exposure=0.5, wb=0)
    assert np.allclose(y, bright) and info["exposure"] <= 0.0 + 1e-9
    dark = np.full((50, 50, 3), 0.15, np.float32)
    y, info = engine.auto_normalize(dark, exposure=0.5, wb=0)
    assert info["exposure"] > 0.3 and y.mean() > dark.mean()


def test_lut_matches_pipeline(tmp_path, swatches):
    from vivid.pipeline import export_lut, load_look
    cube = export_lut(tmp_path / "t.cube")
    rows = [l.split() for l in cube.read_text().splitlines() if l[:1].isdigit()]
    lut = np.array(rows, np.float32).reshape(33, 33, 33, 3)  # [b, g, r]
    rng = np.random.default_rng(1)
    x = rng.random((40, 40, 3)).astype(np.float32)
    ref = engine.apply_color(x, load_look()["color"])
    p = x * 32
    i0 = np.floor(p).astype(int).clip(0, 31)
    f = p - i0
    out = np.zeros_like(x)
    for db in (0, 1):
        for dg in (0, 1):
            for dr in (0, 1):
                w = ((f[..., 2] if db else 1 - f[..., 2]) * (f[..., 1] if dg else 1 - f[..., 1])
                     * (f[..., 0] if dr else 1 - f[..., 0]))
                out += w[..., None] * lut[i0[..., 2] + db, i0[..., 1] + dg, i0[..., 0] + dr]
    assert np.abs(out - ref).mean() < 1 / 255


def test_fast_lut_path_matches_exact_math(swatches):
    rng = np.random.default_rng(3)
    x = np.concatenate([make_card(swatches), rng.random((64, 384, 3)).astype(np.float32)], axis=0)
    look = resolve_look(Options(strength=100))
    fast, exact = grade_array(x, look, 100), grade_array(x, look, 100, exact=True)
    d = np.abs(fast - exact) * 255
    assert d.mean() < 1.0 and d.max() < 8


def test_every_look_keeps_grey_ramp_monotone_and_shadows_clean():
    """Any shipped look: a grey ramp stays in order (no banding/solarizing) and dark greys get no strong cast.
    Styled looks may tint shadows on purpose (teal & orange), so the bound only catches broken looks."""
    from vivid import engine, pipeline
    g = np.linspace(0, 1, 65, dtype=np.float32)
    ramp = np.stack([g, g, g], -1)[:, None, :]
    for name in pipeline.available_looks():
        out = engine.apply_color(ramp, pipeline.load_look(name)["color"])[:, 0]
        assert np.all(np.diff(out, axis=0) > -1e-4), name
        chroma = out.max(-1) - out.min(-1)
        assert chroma[g < 0.35].max() < 0.1, name


def test_warm_editorial_warms_and_deepens(swatches):
    """The warm look should read warmer and contrastier than everyday_vivid on a neutral mid grey."""
    from vivid import engine, pipeline
    grey = np.full((1, 1, 3), 0.75, np.float32)
    dark = np.full((1, 1, 3), 0.2, np.float32)
    warm = pipeline.load_look("warm_editorial")["color"]
    hi = engine.apply_color(grey, warm)[0, 0]
    assert hi[0] > hi[2] and hi[1] > hi[2], "highlights lean warm (blue lowest)"
    assert engine.luma(engine.apply_color(dark, warm))[0, 0, 0] < 0.2, "shadows get deeper"


def test_halation_glows_red_around_highlights_only():
    from vivid import engine
    x = np.full((200, 200, 3), 0.2, np.float32)
    x[95:105, 95:105] = 1.0
    y = engine.fx_halation(x, radius=10, amount=0.6, scale_ref=200)  # 10 px glow at this size
    ring = y[90, 100]
    assert ring[0] > 0.25 and ring[0] > ring[2] + 0.05, "red-orange glow next to the bright spot"
    assert np.allclose(y[5, 5], x[5, 5], atol=1e-3), "far-away pixels untouched"


def test_mixer_identity_and_fade_lifts_black():
    from vivid import engine
    x = np.random.default_rng(1).random((8, 8, 3)).astype(np.float32)
    assert np.allclose(engine.op_mixer(x), x, atol=1e-5)
    black = engine.op_fade(np.zeros((1, 1, 3), np.float32), black=0.05)
    assert np.allclose(black, 0.05)


def test_grain_strength_is_resolution_consistent():
    """Previews must not look grainier than the full-res output."""
    from vivid import engine
    big = np.full((2400, 1800, 3), 0.5, np.float32)
    small = np.full((600, 450, 3), 0.5, np.float32)
    sb = engine.fx_grain(big, amount=0.03).std()
    ss = engine.fx_grain(small, amount=0.03).std()
    assert ss <= sb * 1.05
