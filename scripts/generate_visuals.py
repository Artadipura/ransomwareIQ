"""Membuat ilustrasi virus dan tekstur bintik latar untuk frontend sebagai SVG.

Hasilnya deterministik karena memakai seed tetap:
  public/assets/virus.svg
  public/assets/speckle.svg
"""

import math
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "public" / "assets"

SIZE = 640
CX = CY = SIZE / 2
R = 168
LIGHT = (-0.55, -0.62, 0.56)


def _norm(v):
    n = math.sqrt(sum(x * x for x in v))
    return tuple(x / n for x in v)


L = _norm(LIGHT)


def shade(nx, ny, nz):
    return max(0.0, nx * L[0] + ny * L[1] + nz * L[2])


def gray(level: float) -> str:
    v = max(0, min(255, round(level)))
    return f"#{v:02x}{v:02x}{v:02x}"


def fibonacci_sphere(n: int, rng: random.Random):
    pts = []
    golden = math.pi * (3 - math.sqrt(5))
    for i in range(n):
        y = 1 - (i + 0.5) / n * 2
        r = math.sqrt(1 - y * y)
        theta = golden * i
        p = [math.cos(theta) * r, y, math.sin(theta) * r]
        pts.append([c + rng.uniform(-0.05, 0.05) for c in p])
    # Rotasi acak supaya susunan duri tidak tampak terlalu teratur.
    a, b = rng.uniform(0, math.tau), rng.uniform(0, math.tau)
    out = []
    for x, y, z in pts:
        x, z = x * math.cos(a) - z * math.sin(a), x * math.sin(a) + z * math.cos(a)
        y, z = y * math.cos(b) - z * math.sin(b), y * math.sin(b) + z * math.cos(b)
        out.append(_norm((x, y, z)))
    return out


def spike(p, front: bool) -> str:
    x, y, z = p
    base = (CX + x * R * 0.96, CY + y * R * 0.96)
    tip = (CX + x * R * 1.30, CY + y * R * 1.30)
    dx, dy = tip[0] - base[0], tip[1] - base[1]
    length = math.hypot(dx, dy)
    if length < 6:
        return ""
    ux, uy = -dy / length, dx / length
    w0, w1 = 5.5, 2.4
    light = shade(x, y, z)
    stalk = gray(70 + 120 * light) if front else gray(40 + 40 * light)
    bulb = gray(95 + 135 * light) if front else gray(55 + 45 * light)
    bulb_r = 10.5 if front else 8.5
    poly = (
        f"{base[0] + ux * w0:.1f},{base[1] + uy * w0:.1f} {tip[0] + ux * w1:.1f},{tip[1] + uy * w1:.1f} "
        f"{tip[0] - ux * w1:.1f},{tip[1] - uy * w1:.1f} {base[0] - ux * w0:.1f},{base[1] - uy * w0:.1f}"
    )
    hx, hy = tip[0] + L[0] * bulb_r * 0.35, tip[1] + L[1] * bulb_r * 0.35
    parts = [
        f'<polygon points="{poly}" fill="{stalk}"/>',
        f'<circle cx="{tip[0]:.1f}" cy="{tip[1]:.1f}" r="{bulb_r}" fill="{bulb}"/>',
    ]
    if front:
        parts.append(f'<circle cx="{hx:.1f}" cy="{hy:.1f}" r="{bulb_r * 0.38:.1f}" fill="#f4f4f2" opacity="{0.25 + 0.5 * light:.2f}"/>')
    return "".join(parts)


def virus_svg() -> str:
    rng = random.Random(8374)
    spikes = fibonacci_sphere(54, rng)
    back = [spike(p, False) for p in spikes if p[2] < 0]
    # Duri yang menghadap hampir lurus ke depan tampak seperti jarum pentul kalau digambar
    # sebagai tangkai, jadi digambar sebagai tonjolan kecil di permukaan.
    front = [spike(p, True) for p in sorted((p for p in spikes if 0 <= p[2] < 0.62), key=lambda p: p[2])]
    knobs = []
    for x, y, z in (p for p in spikes if p[2] >= 0.62):
        k = R * 1.0
        knobs.append(
            f'<circle cx="{CX + x * k:.1f}" cy="{CY + y * k:.1f}" r="{7 * z:.1f}" fill="{gray(60 + 90 * shade(x, y, z))}" '
            f'stroke="#0c0c0c" stroke-width="1.2" opacity="0.9"/>'
        )

    # Bintik terang di permukaan, lebih rapat di sisi yang terkena cahaya.
    dots = []
    while len(dots) < 2600:
        x, y = rng.uniform(-1, 1), rng.uniform(-1, 1)
        d2 = x * x + y * y
        if d2 >= 0.985:
            continue
        z = math.sqrt(1 - d2)
        b = shade(x, y, z)
        if rng.random() > 0.08 + 0.92 * b**2.2:
            continue
        r = rng.uniform(0.5, 1.5) * (0.7 + 0.5 * b)
        dots.append(f'<circle cx="{CX + x * R:.1f}" cy="{CY + y * R:.1f}" r="{r:.2f}" opacity="{0.18 + 0.6 * b:.2f}"/>')

    # Pori gelap di permukaan memberi kesan tekstur tanpa menambah warna.
    pores = []
    for _ in range(26):
        while True:
            x, y = rng.uniform(-0.85, 0.85), rng.uniform(-0.85, 0.85)
            if x * x + y * y < 0.72:
                break
        z = math.sqrt(1 - x * x - y * y)
        rr = rng.uniform(5, 12) * z
        pores.append(
            f'<ellipse cx="{CX + x * R:.1f}" cy="{CY + y * R:.1f}" rx="{rr:.1f}" ry="{rr * (0.55 + 0.45 * z):.1f}" '
            f'transform="rotate({math.degrees(math.atan2(y, x)) + 90:.0f} {CX + x * R:.1f} {CY + y * R:.1f})" '
            f'fill="#0b0b0b" opacity="{0.22 + 0.22 * z:.2f}"/>'
        )

    # Partikel kecil yang melayang di sekitar virus.
    specks = []
    for _ in range(70):
        ang = rng.uniform(0, math.tau)
        dist = rng.uniform(R * 1.45, SIZE * 0.49)
        x, y = CX + math.cos(ang) * dist, CY + math.sin(ang) * dist
        specks.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{rng.uniform(0.6, 2.2):.2f}" opacity="{rng.uniform(0.12, 0.45):.2f}"/>')

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {SIZE} {SIZE}" role="img" aria-labelledby="t">
<title id="t">Ilustrasi partikel virus berwarna hitam dan abu-abu</title>
<defs>
<radialGradient id="body" cx="0.36" cy="0.3" r="0.78">
<stop offset="0" stop-color="#5d5d5b"/><stop offset="0.45" stop-color="#2b2b2a"/><stop offset="1" stop-color="#080808"/>
</radialGradient>
<radialGradient id="rim" cx="0.5" cy="0.5" r="0.5">
<stop offset="0.86" stop-color="#ffffff" stop-opacity="0"/><stop offset="0.97" stop-color="#d9d9d6" stop-opacity="0.35"/><stop offset="1" stop-color="#ffffff" stop-opacity="0"/>
</radialGradient>
<radialGradient id="halo" cx="0.5" cy="0.5" r="0.5">
<stop offset="0.45" stop-color="#ffffff" stop-opacity="0.9"/><stop offset="1" stop-color="#ffffff" stop-opacity="0"/>
</radialGradient>
<radialGradient id="shadow" cx="0.5" cy="0.5" r="0.5">
<stop offset="0" stop-color="#1a1a1a" stop-opacity="0.22"/><stop offset="1" stop-color="#1a1a1a" stop-opacity="0"/>
</radialGradient>
</defs>
<circle cx="{CX}" cy="{CY}" r="{R * 1.75:.0f}" fill="url(#halo)"/>
<ellipse cx="{CX + 18}" cy="{CY + R * 1.48:.0f}" rx="{R * 1.05:.0f}" ry="{R * 0.16:.0f}" fill="url(#shadow)"/>
<g fill="#3a3a39">{''.join(specks)}</g>
<g>{''.join(back)}</g>
<circle cx="{CX}" cy="{CY}" r="{R}" fill="url(#body)"/>
<g>{''.join(pores)}</g>
<g fill="#f2f2ef">{''.join(dots)}</g>
<g>{''.join(knobs)}</g>
<circle cx="{CX}" cy="{CY}" r="{R}" fill="url(#rim)"/>
<g>{''.join(front)}</g>
</svg>
"""


def speckle_svg() -> str:
    rng = random.Random(61)
    size = 360
    marks = []
    for _ in range(140):
        marks.append(
            f'<circle cx="{rng.uniform(0, size):.1f}" cy="{rng.uniform(0, size):.1f}" r="{rng.uniform(0.35, 1.1):.2f}" '
            f'opacity="{rng.uniform(0.06, 0.2):.2f}"/>'
        )
    for _ in range(6):
        marks.append(
            f'<circle cx="{rng.uniform(0, size):.1f}" cy="{rng.uniform(0, size):.1f}" r="{rng.uniform(1.4, 2.4):.2f}" '
            f'opacity="{rng.uniform(0.04, 0.09):.2f}"/>'
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 {size} {size}">'
        f'<g fill="#1b1b1a">{"".join(marks)}</g></svg>\n'
    )


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    (ASSETS / "virus.svg").write_text(virus_svg(), encoding="utf-8")
    (ASSETS / "speckle.svg").write_text(speckle_svg(), encoding="utf-8")
    for name in ("virus.svg", "speckle.svg"):
        print(name, (ASSETS / name).stat().st_size, "byte")


if __name__ == "__main__":
    main()
