"""Generate snap/gui/icon-256.png: simple original waveform glyph (no third-party artwork)."""
from PIL import Image, ImageDraw
S = 256
im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(im)
d.rounded_rectangle((8, 8, S - 8, S - 8), radius=48, fill=(1, 88, 113, 255))  # #015871
heights = [40, 90, 140, 100, 160, 100, 140, 90, 40]
w, gap = 12, 10
x0 = (S - (len(heights) * w + (len(heights) - 1) * gap)) // 2
for i, h in enumerate(heights):
    x = x0 + i * (w + gap)
    d.rounded_rectangle((x, S // 2 - h // 2, x + w, S // 2 + h // 2), radius=6, fill=(87, 187, 193, 255))  # #57BBC1
im.save("snap/gui/icon-256.png")
