"""Layouts that fill a figure of any size, for the pictures of a real site (``lorasim.site_figures``).

The window resizes a figure while it is shown. A :class:`CanvasLayout` therefore arranges it anew before every drawing:
it measures the title, the legend and the labels of the axes and gives the plots all the room that is left. Three
arrangements: one map with its legend and time bars beside or below it (:func:`arrange_map`), plots on top of each other
(:func:`arrange_plots`) and a map per station (:func:`arrange_panels`).

All sizes are in inches of the figure, the origin is its lower left corner. Texts have their full size on a figure as
large as the picture in the window at its usual size and shrink a little on a smaller one.
"""
import itertools
import math
from dataclasses import dataclass

import numpy as np
from matplotlib.layout_engine import LayoutEngine

FULL_TEXT_IN = (8.0, 5.0)  # a figure at least this large has texts of full size
MIN_TEXT_SCALE = 0.7
TEXT_PT, TITLE_PT, PANEL_TITLE_PT = 10.0, 12.0, 11.0
EDGE_IN = 0.08  # free at every side of the figure
GAP_IN = 0.12  # between the plots, the legend and the title

TIME_BAR_IN, TIME_BAR_GAP_IN = 0.17, 0.08  # height
COLOUR_BAR_IN = 0.18
PANEL_GAP_IN = 0.25  # between maps side by side: half a tick label of both
PANEL_ROW_GAP_IN = 0.06

# The labels of the axes depend on their size, so they are measured again on axes nearly in their place. The first
# rounds choose the arrangement; the others keep it, as the labels in another one may again speak for the former.
ROUNDS, CHOOSING_ROUNDS = 4, 2

LABEL_REACHES_PT = (4.0, 9.0, 15.0, 22.0)  # tried distances of a label from its place
CLEARLY_NEARER = 1.25  # a number is farther from every other place than from its own by at least this factor
_SIDES = np.array([(1, -1), (1, 1), (-1, -1), (-1, 1), (0, -1), (0, 1), (1, 0), (-1, 0)], dtype=float)
# And between those, for a number close to several places.
_MORE_SIDES = np.vstack([_SIDES, [(x, y) for x, y in itertools.product((-1, -0.5, 0.5, 1), repeat=2)
                                  if abs(x) != abs(y)]])


class CanvasLayout(LayoutEngine):
    """Calls ``arrange(fig)`` before every drawing, always with the axes where they were before the first one: the
    picture depends on the size of the figure, not on the size it had before."""

    _adjust_compatible = False
    _colorbar_gridspec = False

    def __init__(self, arrange):
        super().__init__()
        self._arrange = arrange
        self._start = None

    def execute(self, fig):
        if self._start is None:
            self._start = [(ax, ax.get_position(original=True)) for ax in fig.axes]
        for ax, place in self._start:
            ax.set_position(place)
        self._arrange(fig)


def text_scale(fig):
    """The size of the texts of ``fig`` as a share of the full one."""
    width, height = fig.get_size_inches()
    return max(MIN_TEXT_SCALE, min(1.0, width / FULL_TEXT_IN[0], height / FULL_TEXT_IN[1]))


def _size_texts(axes, scale):
    size = TEXT_PT * scale
    for ax in axes:
        for part in (ax, *ax.child_axes):
            if part.xaxis.label.get_fontsize() != size:
                part.tick_params(labelsize=size)
                part.xaxis.label.set_fontsize(size)
                part.yaxis.label.set_fontsize(size)


def _size_in(artist):
    """Width and height of a drawn text or legend."""
    fig = artist.get_figure(root=True)
    box = artist.get_window_extent(fig._get_renderer())
    return box.width / fig.dpi, box.height / fig.dpi


def _labels_in(ax):
    """How far the labels of ``ax`` reach beyond it: left, right, bottom, top."""
    fig = ax.figure
    renderer = fig._get_renderer()
    tight = ax.get_tightbbox(renderer, bbox_extra_artists=ax.child_axes)
    box = ax.get_window_extent(renderer)
    return np.maximum([box.x0 - tight.x0, tight.x1 - box.x1, box.y0 - tight.y0, tight.y1 - box.y1], 0) / fig.dpi


def _place(ax, left, bottom, width, height):
    figure_width, figure_height = ax.figure.get_size_inches()
    ax.set_position((left / figure_width, bottom / figure_height, width / figure_width, height / figure_height))


class Title:
    """The title of a figure: ``name`` and ``rest`` on one line that always fits. It gets smaller where it has to; then
    the name is cut, and at last the rest."""

    def __init__(self, fig, name, rest):
        self._text = fig.suptitle(name + rest)
        self._name, self._rest = name, rest

    def arrange(self, fig, scale):
        """Fit the title to the figure; returns the height left below it."""
        width, height = fig.get_size_inches()
        room, text = width - 2 * EDGE_IN, self._text
        name, rest = self._name, self._rest
        text.set(text=name + rest, fontsize=TITLE_PT * scale)
        needed = _size_in(text)[0]
        if needed > room:
            text.set_fontsize(max(TITLE_PT * scale * 0.99 * room / needed, TEXT_PT * MIN_TEXT_SCALE,
                                  TITLE_PT * scale * 0.8))
        while _size_in(text)[0] > room and rest:
            if len(name) > 8:
                name = name[:-1]
            else:
                rest = rest[:-1]
            text.set_text(name + ("..." if name != self._name else "") + rest
                          + ("..." if rest != self._rest else ""))
        return self._put(height)

    def _put(self, height):
        self._text.set(y=1 - EDGE_IN / height, verticalalignment="top")
        return height - EDGE_IN - _size_in(self._text)[1] - GAP_IN * 0.7


class WrappedTitle(Title):
    """A title of whole sentences on several lines, for a file; long lines are wrapped with a margin at the sides."""

    def __init__(self, fig, text):
        self._text = wrapped_title(fig, text)

    def arrange(self, fig, scale):
        return self._put(fig.get_figheight())


def wrapped_title(fig, text):
    """A title whose long lines are wrapped with a margin at the sides, which the ``wrap`` of matplotlib does not
    leave."""
    title = fig.suptitle(text, wrap=True)
    title._get_wrap_line_width = lambda: 0.96 * fig.bbox.width
    return title


class Legend:
    """A legend of the ``entries`` ``{text: handle}`` that gets as many columns as fit. It belongs to ``ax`` but stands
    anywhere in the figure. ``look``: more arguments of the legend."""

    def __init__(self, ax, entries, **look):
        self._ax, self._entries, self._look = ax, entries, look
        self._made, self._sizes = None, {}
        if entries:
            self._make(1, 1.0)

    def size(self, columns, scale):
        """Width and height with so many columns; none without entries."""
        if not self._entries:
            return 0.0, 0.0
        key = columns, scale, self._ax.figure.dpi
        if key not in self._sizes:
            self._make(columns, scale)
            self._sizes[key] = _size_in(self._ax.get_legend())
        return self._sizes[key]

    def widest(self, width, scale):
        """The most columns that need no more than ``width``, but no more than save a row."""
        count = len(self._entries)
        for rows in range(1, count):
            columns = math.ceil(count / rows)
            if self.size(columns, scale)[0] <= width:
                return columns
        return 1

    def put(self, columns, scale, left, top):
        if self._entries:
            if self._made != (columns, scale):
                self._make(columns, scale)
            width, height = self._ax.figure.get_size_inches()
            self._ax.get_legend().set_bbox_to_anchor((left / width, top / height), self._ax.figure.transFigure)

    def _make(self, columns, scale):
        self._ax.legend(self._entries.values(), self._entries.keys(), ncols=columns, fontsize=TEXT_PT * scale,
                        markerscale=scale, loc="upper left", borderaxespad=0.0, bbox_to_anchor=(0, 0),
                        bbox_transform=self._ax.figure.transFigure, **self._look)
        self._made = columns, scale


class _Bars:
    """The time bars of a map and the room they need. Below the map every bar has its name at its left; beside it above
    it, so that they are no wider than the legend and the map gets the room."""

    def __init__(self, axes, scale):
        self._axes, self._scale = axes, scale
        self._step = (TIME_BAR_IN + TIME_BAR_GAP_IN) * scale
        self._bottom = self.width = self.left = self.right = 0.0  # without bars
        if axes:
            _size_texts(axes, scale)
            for ax in axes:
                ax.yaxis.label.set_visible(True)  # the size of a hidden text is 0
            names = np.array([_size_in(ax.yaxis.label) for ax in axes])
            self._name_height = names[:, 1].max()
            self.left = names[:, 0].max() + 0.08  # below the map: the names, and the last number at the right
            self._bottom = _labels_in(axes[-1])[2]
            # Half a number may stand beyond either end of a bar.
            self.right = max(_size_in(number)[0] for number in axes[-1].get_xticklabels()) / 2
            self.width = max(_size_in(axes[-1].xaxis.label)[0], names[:, 0].max()) + 2 * self.right  # beside it

    def height(self, beside):
        """With all labels."""
        n = len(self._axes)
        if not n:
            return 0.0
        return self._bottom + n * self._step - (0.0 if beside else TIME_BAR_GAP_IN * self._scale) + (
            n * self._name_height if beside else 0.0)

    def put(self, left, bottom, width, beside):
        """Place them with their labels above ``bottom``."""
        step = self._step + (self._name_height if beside else 0.0)
        for i, ax in enumerate(reversed(self._axes)):
            _place(ax, left, bottom + self._bottom + i * step, width, TIME_BAR_IN * self._scale)
            name = ax.yaxis.label
            name.set_visible(not beside)
            ax.set_title(name.get_text() if beside else "", loc="left", fontsize=name.get_fontsize(), pad=2)


def arrange_map(fig, ax, title, legend, bars, on_map):
    """The map ``ax``, whose two axes have the same scale, with its ``legend`` and the time ``bars`` (axes, maybe none)
    beside it or below it, whichever leaves the largest map. At last ``on_map(inch_m)`` is called with the length of an
    inch of the map in metres, to fit to it what is drawn there."""
    scale = text_scale(fig)
    room_top = title.arrange(fig, scale)
    room_width, room_height = fig.get_figwidth() - 2 * EDGE_IN, room_top - EDGE_IN
    _size_texts([ax], scale)
    x, y = ax.get_xlim(), ax.get_ylim()
    aspect = (x[1] - x[0]) / (y[1] - y[0])
    gap = GAP_IN * scale
    columns = legend.widest(room_width, scale)
    sides = [(True, True), (False, False), *([(True, False)] if bars else [])]
    for step in range(ROUNDS):
        bar = _Bars(bars, scale)
        labels_left, labels_right, labels_below, _ = _labels_in(ax)
        plans = []
        for legend_beside, bars_beside in sides:
            legend_size = legend.size(1 if legend_beside else columns, scale)
            left, right, below, column = labels_left, labels_right, labels_below, 0.0
            column_height = 0.0
            if legend_beside:
                column, column_height = legend_size
            else:
                below += gap + legend_size[1]
            if bars and bars_beside:
                column = max(column, bar.width)
                column_height += gap + bar.height(True)
            elif bars:
                left, right = max(left, bar.left), max(right, bar.right)
                below += gap + bar.height(False)
            if column:
                right += gap
            width = min(room_width - left - right - column, aspect * (room_height - below))
            if column_height <= room_height or len(sides) == 1:
                plans.append((width, legend_beside, bars_beside, left, right, below, column, column_height))
        width, legend_beside, bars_beside, left, right, below, column, column_height = max(plans)
        if step == CHOOSING_ROUNDS - 1:
            sides = [(legend_beside, bars_beside)]
        height = width / aspect
        # All of it stands in the middle of its room.
        start = EDGE_IN + (room_width - left - width - right - column) / 2 + left
        top = room_top - (room_height - max(height + below, column_height)) / 2
        _place(ax, start, top - height, width, height)
        side, lowest = start + width + right, top - height - labels_below
        if bars and bars_beside:
            # Level with the map, or below a legend that reaches farther down.
            bar.put(side + bar.right, min(lowest, top - column_height), column - 2 * bar.right, True)
        elif bars:
            lowest -= gap + bar.height(False)
            bar.put(start, lowest, width, False)
        if legend_beside:
            legend.put(1, scale, side, top)
        else:
            legend.put(columns, scale, (fig.get_figwidth() - legend.size(columns, scale)[0]) / 2, lowest - gap)
    on_map((x[1] - x[0]) / width)


def arrange_plots(fig, axes, title, legend, on_width=None):
    """The ``axes``, plots on top of each other of the same height and width, with the ``legend`` below them.
    ``on_width(inches)`` is called with their width before their labels are measured, to fit the ticks to it."""
    scale = text_scale(fig)
    room_top = title.arrange(fig, scale)
    _size_texts(axes, scale)
    room_width, gap = fig.get_figwidth() - 2 * EDGE_IN, GAP_IN * scale
    columns = legend.widest(room_width, scale)
    row_width, row_height = legend.size(columns, scale)
    legend.put(columns, scale, (fig.get_figwidth() - row_width) / 2, EDGE_IN + row_height)
    lowest = EDGE_IN + row_height + gap
    for _ in range(ROUNDS):
        if on_width is not None:
            on_width(axes[0].get_position().width * fig.get_figwidth())
        labels = np.array([_labels_in(ax) for ax in axes])
        left, right = labels[:, :2].max(axis=0)
        height = (room_top - lowest - labels[:, 2:].sum() - gap * (len(axes) - 1)) / len(axes)
        top = room_top
        for ax, (_, _, below, above) in zip(axes, labels, strict=True):
            _place(ax, EDGE_IN + left, top - above - height, room_width - left - right, height)
            top -= above + height + below + gap


def arrange_panels(fig, panels, colour_bar, title, legend, on_panel):
    """Four maps, the ``panels``, that share their scales, in the arrangement that makes them largest, with one
    ``colour_bar`` beside them and the ``legend`` below. A panel is a pair: its axes and its titles, a long one and a
    short one for where that has no room. ``on_panel(inch_m, size)`` is called with the length of an inch on a panel in
    metres and the shorter side of a panel in inches."""
    scale = text_scale(fig)
    axes = [ax for ax, _ in panels]
    room_top = title.arrange(fig, scale)
    _size_texts([*axes, colour_bar], scale)
    x, y = axes[0].get_xlim(), axes[0].get_ylim()
    aspect = (x[1] - x[0]) / (y[1] - y[0])
    room_width, gap = fig.get_figwidth() - 2 * EDGE_IN, GAP_IN * scale
    columns = legend.widest(room_width, scale)
    row_width, row_height = legend.size(columns, scale)
    legend.put(columns, scale, (fig.get_figwidth() - row_width) / 2, EDGE_IN + row_height)
    lowest = EDGE_IN + row_height + (gap if row_height else 0.0)
    heading = PANEL_TITLE_PT * scale / 72 * 1.3 + 0.03  # room for the title of a panel
    across, down = PANEL_GAP_IN * scale, PANEL_ROW_GAP_IN * scale + heading
    shapes = [(2, 2), (4, 1), (1, 4)]  # rows, columns
    for step in range(ROUNDS):
        left, _, bottom, _ = _labels_in(axes[-1])  # the last one always has its labels below it
        left = _labels_in(axes[0])[0]  # and the first one those beside it
        bar_width = COLOUR_BAR_IN * scale
        bar_room = gap + bar_width + _labels_in(colour_bar)[1]
        sizes = {}
        for rows, cols in shapes:
            width = (room_width - left - bar_room - (cols - 1) * across) / cols
            height = (room_top - lowest - bottom - rows * down) / rows
            sizes[rows, cols] = min(width, aspect * height)
        rows, cols = max(sizes, key=sizes.get)
        if step == CHOOSING_ROUNDS - 1:
            shapes = [(rows, cols)]
        width, height = sizes[rows, cols], sizes[rows, cols] / aspect
        all_width = cols * width + (cols - 1) * across
        all_height = rows * height + (rows - 1) * down
        start = (fig.get_figwidth() - (left + all_width + bar_room)) / 2 + left
        top = room_top - (room_top - lowest - bottom - heading - all_height) / 2 - heading
        for i, ax in enumerate(axes):
            row, col = divmod(i, cols)
            _place(ax, start + col * (width + across), top - row * (height + down) - height, width, height)
            lowest_row, first_col = row == rows - 1, col == 0
            ax.tick_params(bottom=lowest_row, labelbottom=lowest_row, left=first_col, labelleft=first_col)
            ax.xaxis.label.set_visible(lowest_row)
            ax.yaxis.label.set_visible(first_col)
        _place(colour_bar, start + all_width + gap, top - all_height, bar_width, all_height)
    fits = True
    for ax, (long, _) in panels:
        ax.set_title(long, fontsize=PANEL_TITLE_PT * scale)
        fits = fits and _size_in(ax.title)[0] <= width + across / 2
    if not fits:
        for ax, (_, short) in panels:
            ax.set_title(short, fontsize=PANEL_TITLE_PT * scale)
    on_panel((x[1] - x[0]) / width, min(width, height))


@dataclass
class Label:
    """A small text near a place on a map, for :func:`place_labels`."""

    text: object  # the annotation, centred on its offset from the place in points
    size: float  # of the font at full scale
    away: tuple = ()  # unit vectors to what the label should rather not cover
    minor: bool = False  # left out where there is no room close to the place
    among: np.ndarray | None = None  # (n, 2) places in m that the label must not be taken for the one of
    space: tuple = (0.0, 0.0)  # kept free to the labels beside it and to those above and below, in font sizes
    needed: bool = False  # shown also where it can be taken for the label of another of the places ``among``
    instead: "Label | None" = None  # a shorter one, shown where this one has no free place


def add_label(ax, text, place, size, away=(), minor=False, among=None, space=(0.0, 0.0), needed=False,
              **look):
    """A :class:`Label` of ``text`` at the ``place`` (x, y) in m, on top of everything else on the map."""
    drawn = ax.annotate(text, place, xytext=(0, 0), textcoords="offset points", horizontalalignment="center",
                        verticalalignment="center", zorder=12, **look)
    drawn.set_in_layout(False)
    return Label(drawn, size, tuple(away), minor, among, space, needed)


def _belongs(centres, half, place, others):
    """(k,) whether a text around each of the ``centres``, reaching ``half`` its size from there, is clearly nearer to
    its ``place`` than to any of the ``others``, by its edge and by its middle. All in pixels."""
    def distances(places):
        ways = np.abs(places - centres[:, None])
        return np.hypot(*np.maximum(ways - half, 0).T).T, np.hypot(*ways.T).T

    return np.all([other.min(axis=1) > CLEARLY_NEARER * own[:, 0]
                   for own, other in zip(distances(place[None]), distances(others), strict=True)], axis=0)


def place_labels(ax, labels, marks):
    """Move every label close to its place, where it covers no other one and, if possible, none of the ``marks``,
    ``(x, y in m, radius in points)``, and stays on the map. The first labels have the first choice; one without a free
    place, or without one that shows what it belongs to, is not shown, but the one to show ``instead`` if it has one.
    Returns whether all that are ``needed`` have one that shows it."""
    fig, scale = ax.figure, text_scale(ax.figure)
    renderer, point = fig._get_renderer(), fig.dpi / 72
    frame = ax.get_window_extent(renderer)
    taken = np.empty((0, 4))
    if len(marks):
        marks = np.asarray(marks, dtype=float)
        centres, radii = ax.transData.transform(marks[:, :2]), marks[:, 2:] * point
        taken = np.hstack([centres - radii, centres + radii])
    all_clear = True
    waiting = list(reversed(labels))
    while waiting:
        label = waiting.pop()
        text = label.text
        if label.instead is not None:
            label.instead.text.set_visible(False)
        text.set(fontsize=label.size * scale, visible=True)
        box = text.get_window_extent(renderer)
        half = np.array([box.width, box.height]) / 2 + 1
        place = ax.transData.transform(text.xy)
        others = np.empty((0, 2)) if label.among is None else label.among[(label.among != text.xy).any(axis=1)]
        others = ax.transData.transform(others) if len(others) else others
        space = np.array(label.space) * text.get_fontsize() * point
        # First the sides that point away from what the label should not cover.
        sides = _SIDES if label.among is None else _MORE_SIDES
        units = sides / np.hypot(*sides.T)[:, None]
        towards = np.max(units @ np.transpose(label.away), axis=1) if label.away else np.zeros(len(units))
        order = np.argsort(np.round(towards, 3), kind="stable")
        # Better on a mark, where there is no other room, than not shown.
        tries = [(reach, 0, True) for reach in LABEL_REACHES_PT[:2 if label.minor else None]]
        tries += [] if label.minor else [(reach, len(marks), True) for reach in LABEL_REACHES_PT]
        tries += [(reach, len(marks), False) for reach in LABEL_REACHES_PT] if label.needed else []
        for reach, ignored, clear in tries:
            centres = place + units[order] * reach * scale * point + sides[order] * half
            low, high = centres - half, centres + half
            free = ((low >= (frame.x0, frame.y0)) & (high <= (frame.x1, frame.y1))).all(axis=1)
            for around, there in ((0, taken[ignored:len(marks)]), (space, taken[len(marks):])):
                overlaps = (low[:, None] - around < there[None, :, 2:]) & (high[:, None] + around > there[None, :, :2])
                free &= ~overlaps.all(axis=2).any(axis=1)
            if clear and len(others):
                free &= _belongs(centres, half - 1, place, others)
            if free.any():
                i = int(np.argmax(free))
                text.xyann = tuple((centres[i] - place) / point)
                taken = np.vstack([taken, [*low[i], *high[i]]])
                all_clear &= clear
                break
        else:
            text.set_visible(False)
            all_clear &= not label.needed
            if label.instead is not None:
                waiting.append(label.instead)
    return all_clear
