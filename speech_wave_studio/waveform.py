import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QTransform

from .core import Audio
from .editing import FeedIn
from .time_range import TimeRangeSlider


class RangeCursor(pg.InfiniteLine):
    def __init__(self, color, hover_color, handle_fraction):
        super().__init__(pos=0, angle=90, movable=False, pen=pg.mkPen(color, width=2),
                         hoverPen=pg.mkPen(hover_color, width=3),
                         markers=[("o", handle_fraction, 9)])
        self.handle_fraction = handle_fraction
        self.partners = ()
        self.setZValue(10)

    def on_partner_handle(self, scene_pos):
        for partner in self.partners:
            if not partner.movable or not partner.isVisible():
                continue
            rect = partner.boundingRect()
            along = rect.left() + partner.handle_fraction * rect.width()
            center = partner.mapToScene(QPointF(along, 0))
            if abs(scene_pos.x() - center.x()) <= 7 and abs(scene_pos.y() - center.y()) <= 9:
                return True
        return False

    def hoverEvent(self, event):
        if not event.isExit() and self.on_partner_handle(event.scenePos()):
            self.setMouseHover(False)
            return
        super().hoverEvent(event)

    def mouseDragEvent(self, event):
        if event.isStart() and self.on_partner_handle(event.buttonDownScenePos()):
            return
        super().mouseDragEvent(event)


class Waveform(pg.PlotWidget):
    def __init__(self):
        super().__init__(background="#111923")
        self.setLabel("bottom", "Time[s]", color="#abbfcd")
        self.getAxis("bottom").enableAutoSIPrefix(False)
        self.setLabel("left", "Amplitude", color="#abbfcd")
        for axis in ("bottom", "left"):
            self.getAxis(axis).setTextPen("#abbfcd")
            self.getAxis(axis).setPen("#465463")
        self.setMenuEnabled(False)
        self.hideButtons()
        self.setMouseEnabled(x=True, y=False)
        self.showGrid(x=True, y=True, alpha=0.13)
        self.curve = self.plot(pen=pg.mkPen("#7ddac4", width=1), clipToView=True,
                               autoDownsample=True, downsampleMethod="peak")
        self.start_cursor = RangeCursor("#ffda44", "#ffe775", 0.96)
        self.end_cursor = RangeCursor("#ff5968", "#ff8b96", 0.04)
        self.playhead = RangeCursor("#f2f5f7", "#ffffff", 0.5)
        cursors = (self.start_cursor, self.end_cursor, self.playhead)
        for cursor in cursors:
            cursor.partners = tuple(line for line in cursors if line is not cursor)
            self.addItem(cursor, ignoreBounds=True)
        self.end_cursor.hide()
        self.playhead.hide()
        self.gain = pg.PlotCurveItem(pen=pg.mkPen("#b9ed67", width=2), antialias=True)
        self.gain.setZValue(4)
        self.addItem(self.gain, ignoreBounds=True)
        self.gain.hide()
        self.showAxis("right")
        self.gain_axis = self.getAxis("right")
        self.gain_axis.setLabel("Gain", color="#b9ed67")
        self.gain_axis.setTextPen("#b9ed67")
        self.gain_axis.setWidth(48)
        self.gain_axis.setOpacity(0)
        self.getViewBox().sigYRangeChanged.connect(self.scale_gain)
        self.overlays = []
        self.label_y = 1.0
        self.setYRange(-1, 1.25, padding=0)
        self.time_slider = TimeRangeSlider(self.getViewBox())

    def set_audio(self, audio: Audio, *, keep_view=False):
        self.clear_segments()
        times = self.curve.xData if keep_view else np.arange(len(audio.samples)) / audio.rate
        self.curve.setData(times, audio.samples)
        if keep_view:
            return
        amplitude = max(float(np.max(np.abs(audio.samples))), 0.001)
        self.label_y = amplitude * 1.08
        self.setYRange(-amplitude * 1.1, amplitude * 1.48, padding=0)
        self.time_slider.reset(audio.duration)

    def scale_gain(self):
        low, high = self.getViewBox().viewRange()[1]
        span = (high - low) * 0.88
        bottom = low + (high - low) * 0.06
        self.gain.setTransform(QTransform(1, 0, 0, span, 0, bottom))
        self.gain_axis.setTicks([[(bottom + span * value, label)
                                  for value, label in ((0, "0"), (0.5, "0.5"), (1, "1"))]])

    def preview(self, first: int, end: int, rate: int, effect: FeedIn | None):
        count = end - first
        visible = effect is not None and count >= 2
        self.gain.setVisible(visible)
        self.gain_axis.setOpacity(1 if visible else 0)
        if visible:
            t = np.linspace(0, 1, min(count, 1024))
            self.gain.setData((first + t * (count - 1)) / rate, effect.gain(t))
            self.scale_gain()

    def clear_segments(self):
        for item in self.overlays:
            self.removeItem(item)
        self.overlays.clear()

    def set_segments(self, segments):
        self.clear_segments()
        for index, (start, end, label) in enumerate(segments):
            if index:
                line = pg.InfiniteLine(pos=start, angle=90, movable=False,
                                       pen=pg.mkPen("#f3b37c", width=1, style=Qt.PenStyle.DashLine))
                self.addItem(line, ignoreBounds=True)
                self.overlays.append(line)
            if label != "pau":
                tag = pg.TextItem(label, color="#ffcc97", fill="#17212b", anchor=(0.5, 0.5))
                tag.setPos((start + end) / 2, self.label_y)
                self.addItem(tag, ignoreBounds=True)
                self.overlays.append(tag)
