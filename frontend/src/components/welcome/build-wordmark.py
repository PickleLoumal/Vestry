"""Adapt recovered Wealthsimple outlines to Leviathanvestry; emit SVG to stdout.

Shared letters retain recovered paths. L/v/n/r/y are purpose-drawn companion
glyphs, not a claim that a complete proprietary logo font was recovered.
"""
import re
import sys
from pathlib import Path

source = Path(sys.argv[1]).read_text()
svg = source.split('N9 = `<svg', 1)[1].split('</svg>', 1)[0]
paths = dict(re.findall(r'<path id="([^"]+)" d="([^"]+)"', svg))
glyphs = {
    'l': (paths['Vector'], 186.691, 26),
    'a': (paths['Vector_2'], 139.036, 49),
    'e': (paths['Vector_4'], 93.2234, 44),
    't': (paths['Vector_9'], 210.604, 36),
    'h': (paths['Vector_10'], 244.771, 56),
    's': (paths['Vector_11'], 302.236, 38),
    'L': ('M0 20.1946H32V22.56C25 23.1 23 25 23 32V77C23 81 25 82 30 82H34C43 82 48 74 52 62H55L52 85.804H0V82.69C6 82.69 8.5 80.7 8.5 76.34V30C8.5 25 6 23.1 0 22.56Z', 0, 55),
    'i': ('M20.44 76.34V37.748L.122 42.603V45.093C3.343 44.844 5.947 45.965 5.947 54.055V76.34C5.947 80.698 3.716 82.69 0 82.69V85.804H26V82.69C22.689 82.665 20.44 80.672 20.44 76.34Z ' + paths['Vector_3'], 0, 27),
    'n': ('M50.06 76.34V54.80C50.06 44.84 45.846 37.377 35.81 37.377C28.62 37.377 24.236 41.74 20.196 47.347V37.748L0 42.603V45.093C3.221 44.844 5.699 45.965 5.699 54.055V76.34C5.699 80.698 3.716 82.69 1.61 82.69V85.804H25.896V82.69C22.549 82.69 20.196 80.698 20.196 76.34V50.968C22.263 48.739 24.42 47.208 27.754 47.208C32.463 47.208 35.436 50.819 35.436 55.8V76.34C35.436 80.698 33.453 82.69 29.737 82.69V85.804H55.633V82.69C52.287 82.69 50.06 80.698 50.06 76.34Z', 0, 56),
    'v': ('M0 39H27V41.4C22 42 21 44.6 23 49.5L32 70.5L40 50C42 44.5 40 42 35 41.4V39H52V41.4C48 43 46 46 43 53L29 86H25L8 50C5 44 3 42 0 41.4Z', 0, 50),
    'r': ('M20 76.34C20 80.698 22.5 82.69 28 82.69V85.804H0V82.69C3.716 82.69 5.7 80.698 5.7 76.34V54.05C5.7 45.96 3.22 44.84 0 45.09V42.6L20 37.75V48C24 40.6 28 37.37 33 37.37C39 37.37 42 41 42 45.8C42 50.4 39 53.4 35 53.4C29 53.4 29 47 25 47C23 47 21 49 20 53Z', 0, 43),
    'y': ('M0 39H27V41.4C22 42 21 44.6 23 49.5L32 70.5L40 50C42 44.5 40 42 35 41.4V39H52V41.4C48 43 46 46 43 53L25 95C21 104 17 108 10 108C4 108 1 105 1 101C1 97 4 94 8 94C13 94 14 99 17 99C19 99 21 94 24 87L8 50C5 44 3 42 0 41.4Z', 0, 51),
}
# Dot and stem are separate contours in the recovered source.
glyphs['i'] = (glyphs['i'][0].split(' M354')[0], 0, 27)
cursor = 2
out = []
for letter in 'Leviathanvestry':
    path, origin, width = glyphs[letter]
    out.append(f'<path d="{path}" transform="translate({cursor-origin} 0)"/>')
    if letter == 'i':
        out.append(f'<path d="{paths["Vector_3"]}" transform="translate({cursor-341.122} 0)"/>')
    cursor += width + 0.5
out.append(f'<path d="{paths["1"]}" transform="translate({cursor+8-583.149} 0)" fill-opacity="0.24"/>')
print(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {cursor+24} 109" role="img" aria-label="Leviathanvestry 1"><title>Leviathanvestry 1</title><g fill="white">' + ''.join(out) + '</g></svg>')
