"""Look of the figures: colours, fonts, and a canvas measured in inches."""
import matplotlib

matplotlib.use("pdf")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.patches import FancyBboxPatch, Rectangle  # noqa: E402

CLAUDE, QWEN, QWEN_LIGHT, CREST, RAMP, OTHER = "#2f5bd0", "#d8690f", "#efb78a", "#5f6368", "#1a9a78", "#b7bdc9"
INK, INK_SOFT, HAIR, REFERENCE = "#25304a", "#5b6884", "#dfe4ef", "#b0305c"
COLOR = {"claude": CLAUDE, "qwen": QWEN, "qwen_one_plan": QWEN_LIGHT, "crest": CREST, "ramp": RAMP}
DASHED, DOTTED = (0, (3, 1.5)), (0, (1, 1))

# The paper uses Source Sans 3. The others are fallbacks, scaled because their letters are wider.
FONTS = {"Source Sans 3": 1.0, "Arial": .88, "Liberation Sans": .88, "DejaVu Sans": .8}
INSTALLED = {f.name for f in font_manager.fontManager.ttflist}
FONT = next(name for name in FONTS if name in INSTALLED or name == "DejaVu Sans")
SCALE = FONTS[FONT]
plt.rcParams.update({
    "font.family": FONT, "font.size": 7.4 * SCALE, "pdf.fonttype": 42, "axes.linewidth": .5, "text.color": INK,
    "axes.labelcolor": INK, "xtick.color": INK_SOFT, "ytick.color": INK, "xtick.major.width": .5, "ytick.major.width": .5,
    "xtick.major.size": 2, "ytick.major.size": 0, "axes.edgecolor": "#8a93a6", "axes.spines.top": False,
    "axes.spines.right": False})


class Canvas:
    """A figure drawn in inches, with y pointing down, so that sizes and gaps are exact."""

    def __init__(self, width, height):
        self.figure = plt.figure(figsize=(width, height))
        self.axes = self.figure.add_axes([0, 0, 1, 1])
        self.axes.set_xlim(0, width)
        self.axes.set_ylim(height, 0)
        self.axes.axis("off")

    def box(self, x, y, width, height, color, radius=.03, order=2, **style):
        if width < 0:
            x, width = x + width, -width
        radius = min(radius, width / 2.01, height / 2.01)
        if radius <= .002:
            patch = Rectangle((x, y), width, height, fc=color, lw=0, zorder=order, **style)
        else:
            patch = FancyBboxPatch((x, y), width, height, boxstyle=f"round,pad=0,rounding_size={radius}", fc=color, lw=0,
                                   zorder=order, **style)
        self.axes.add_patch(patch)

    def line(self, xs, ys, color=INK, width=.8, order=3, **style):
        self.axes.plot(xs, ys, color=color, lw=width, zorder=order, **{"solid_capstyle": "butt", **style})

    def dot(self, x, y, color, size=4, edge="white", edge_width=.5, order=5):
        self.axes.plot([x], [y], "o", color=color, ms=size, mec=edge, mew=edge_width, zorder=order)

    def text(self, x, y, text, size=7.2, color=INK, ha="left", bold=False, order=6, **style):
        self.axes.text(x, y, text, fontsize=size * SCALE, color=color, ha=ha, va="center",
                       fontweight="bold" if bold else "normal", zorder=order, **style)

    def title(self, x, y, letter, text):
        self.text(x, y, f"({letter}) {text}", 8.4, bold=True)

    def save(self, path):
        self.figure.savefig(path)
        plt.close(self.figure)
