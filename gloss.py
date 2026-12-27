"""Gloss units (as a gloss meter reads them) to the roughness of LuxCore's glossy2 material.

A coated surface (melamine, laminate, lacquered wood, paint) is a coloured base under a
clear coat that reflects without colour. Datasheets give how glossy the coat is as a gloss
meter reads it: gloss units (GU) at 60 degrees, ISO 2813. The meter lights the surface from
60 degrees off its normal and measures the light reflected into a window around the mirror
direction, 4.4 degrees wide in the plane of the light and 11.7 degrees across it. Polished
black glass of refractive index 1.567 reads 100 GU; the reading is the light caught relative
to that glass. A rougher coat spreads its reflection wider, so less of it falls in the
window. The base also sends some of its light into the window, which the meter counts too.

gloss_units() works out what the meter would read on glossy2 with a roughness, from
glossy2's own formulas (LuxCore src/slg/materials/glossy2.cpp and material.cpp, the
Schlick microfacet coat over a matte base); roughness() solves it the other way.
tests/test_gloss.py renders a gloss meter in LuxCore to check that the two agree.
Only numpy is needed, so the FreeCAD export can check a Gloss value before rendering.
"""

import functools, math

import numpy as np

COAT_INDEX = 1.5  # refractive index of the clear coat: typical of clear lacquers and resins, not measured
KS = ((COAT_INDEX - 1) / (COAT_INDEX + 1)) ** 2  # the coat's reflectance head-on (glossy2's ks), 0.04
ANGLE = 60.0  # degrees off the normal, of the light and of the meter's window
WINDOW = (4.4, 11.7)  # the receptor window in degrees: in the plane of the light, across it
STANDARD_INDEX = 1.567  # refractive index of the black glass that reads 100 GU
MIN_ROUGHNESS = 1e-4  # glossy2's roughness (u * v); below this the whole reflection falls in the window
LUMINANCE = (0.2126, 0.7152, 0.0722)  # the meter's eye-like response, as weights of linear RGB


def fresnel(cos, n):
    """The share of unpolarized light a smooth surface of refractive index n reflects."""
    sin_t = math.sqrt(1 - cos * cos) / n
    cos_t = math.sqrt(1 - sin_t * sin_t)
    rs = ((cos - n * cos_t) / (cos + n * cos_t)) ** 2
    rp = ((n * cos - cos_t) / (n * cos + cos_t)) ** 2
    return (rs + rp) / 2


STANDARD = fresnel(math.cos(math.radians(ANGLE)), STANDARD_INDEX)  # what the black glass reflects, 0.0997


def window_half_size():
    """Half the window's width and height, as seen from the surface at a distance of 1: the
    window is a flat slit, square to the mirror direction."""
    return math.tan(math.radians(WINDOW[0] / 2)), math.tan(math.radians(WINDOW[1] / 2))


def _window(n=(220, 300)):
    """Directions to points of the meter's window (around the mirror direction), the surface
    at the origin with its normal along z and the lamp in the x-z plane, and the solid angle
    each stands for."""
    hx, hy = window_half_size()
    x = hx * ((np.arange(n[0]) + 0.5) / n[0] * 2 - 1)  # in the plane of the light
    y = hy * ((np.arange(n[1]) + 0.5) / n[1] * 2 - 1)  # across it
    x, y = (a.ravel() for a in np.meshgrid(x, y, indexing="ij"))
    t = math.radians(ANGLE)
    axis, side = np.array([-math.sin(t), 0, math.cos(t)]), np.array([math.cos(t), 0, math.sin(t)])
    points = axis + x[:, None] * side + y[:, None] * np.array([0, 1, 0])
    dist = np.linalg.norm(points, axis=1)
    d_omega = (2 * hx / n[0]) * (2 * hy / n[1]) / dist ** 3  # a patch of the slit, seen from the surface
    return points / dist[:, None], d_omega


_DIRS, _D_OMEGA = _window()
_LIGHT = np.array([math.sin(math.radians(ANGLE)), 0.0, math.cos(math.radians(ANGLE))])


def _caught(roughness):
    """(coat, base) light that falls in the window, per unit of light falling on the surface:
    the coat's, and the base's per unit of base reflectance. glossy2 is symmetric in the two
    directions, so this is also what the window, as a light, gives a viewer at the meter's lamp."""
    r = max(roughness, MIN_ROUGHNESS)
    h = _DIRS + _LIGHT
    h /= np.linalg.norm(h, axis=1, keepdims=True)
    cos_h, cos_i, cos_o = h[:, 2], _DIRS[:, 2], _LIGHT[2]
    s = KS + (1 - KS) * (1 - np.clip((_DIRS * h).sum(1), 0, 1)) ** 5  # Schlick's Fresnel
    d = r / (cos_h ** 2 * r + 1 - cos_h ** 2) ** 2 / math.pi  # Schlick's distribution, isotropic
    g = (cos_i / (cos_i * (1 - r) + r)) * (cos_o / (cos_o * (1 - r) + r))
    coat = d * g / (4 * cos_o) * s  # glossy2's coat times the cosine of the window's direction
    base = (1 - s) / math.pi * cos_i  # glossy2's base, per unit of its reflectance
    return float((coat * _D_OMEGA).sum()), float((base * _D_OMEGA).sum())


def luminance(linear_rgb):
    return sum(w * c for w, c in zip(LUMINANCE, linear_rgb))


def gloss_units(roughness, base):
    """What a 60 degree gloss meter reads on glossy2 with this roughness, over a base of this
    reflectance (luminance, linear)."""
    coat, diffuse = _caught(roughness)
    return 100 * (coat + base * diffuse) / STANDARD


def gloss_range(base):
    """(lowest, highest) gloss units glossy2 can give over this base."""
    return gloss_units(1.0, base), gloss_units(MIN_ROUGHNESS, base)


@functools.lru_cache(maxsize=None)  # about 0.5 s a solve; a model has many panels of one finish
def roughness(gloss, base):
    """glossy2's roughness (u * v) that reads `gloss` units over a base of this reflectance.
    ValueError if no roughness gives it."""
    low, high = gloss_range(base)
    if not low <= gloss <= high:
        raise ValueError(f"Gloss {gloss:g} is outside {low:.1f} to {high:.1f}, the range a coat "
                         f"(refractive index {COAT_INDEX}) over this colour can give")
    lo, hi = math.log(MIN_ROUGHNESS), 0.0  # gloss falls as roughness rises: bisect in log
    for _ in range(50):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if gloss_units(math.exp(mid), base) > gloss else (lo, mid)
    return math.exp((lo + hi) / 2)
