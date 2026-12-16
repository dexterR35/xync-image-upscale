"""Build the Xync Finder and Dock icon with the Windows mark and macOS margins."""
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageOps


def icon():
    # Draw at double resolution so the diagonal strokes and round caps stay smooth.
    size = 2048
    bounds = (200, 200, 1847, 1847)
    mask = Image.new("L", (size, size))
    ImageDraw.Draw(mask).rounded_rectangle(bounds, radius=378, fill=255)
    shade = Image.new("L", mask.size)
    shade.paste(mask, (0, 30))
    canvas = Image.new("RGBA", mask.size)
    canvas.putalpha(shade.filter(ImageFilter.GaussianBlur(28)).point(lambda p: p * 0.25))
    y = Image.linear_gradient("L").resize(mask.size)
    gradient = Image.blend(y, y.transpose(Image.Transpose.TRANSPOSE), 0.43)
    tile = ImageOps.colorize(gradient, "#a782ff", "#5827c4", blackpoint=25, whitepoint=230)
    tile.putalpha(mask)
    canvas.alpha_composite(tile)

    pen = ImageDraw.Draw(canvas)
    for endpoints, color in [
        (((666, 666), (1382, 1382)), "#d2c0ff"),
        (((666, 1382), (1382, 666)), "#ffffff"),
    ]:
        pen.line(endpoints, fill=color, width=182)
        for x, y in endpoints:
            pen.ellipse((x - 91, y - 91, x + 91, y + 91), fill=color)
    return canvas.resize((1024, 1024), Image.Resampling.LANCZOS)


if __name__ == "__main__":
    icon().save(Path(sys.argv[1]), format="ICNS")
