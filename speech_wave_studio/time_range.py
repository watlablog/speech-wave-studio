from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QFrame, QWidget


MIN_VIEW_SECONDS = 0.010


class _TimeHandle(QFrame):
    def __init__(self, slider, index, name):
        super().__init__(slider, objectName="timeHandle")
        self.slider = slider
        self.index = index
        self.setFixedSize(12, 20)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(name)
        self.setToolTip(name)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.press_x = event.globalPosition().x()
            self.press_time = self.slider.view.viewRange()[0][self.index]
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            pixels = event.globalPosition().x() - self.press_x
            seconds = pixels * self.slider.duration / self.slider.track_width()
            self.slider.move_limit(self.index, self.press_time + seconds)
            event.accept()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            step = -0.001 if event.key() == Qt.Key.Key_Left else 0.001
            current = self.slider.view.viewRange()[0][self.index]
            self.slider.move_limit(self.index, current + step)
            event.accept()
        else:
            super().keyPressEvent(event)


class TimeRangeSlider(QWidget):
    def __init__(self, view):
        super().__init__()
        self.view = view
        self.duration = 0.0
        self.setFixedHeight(24)
        self.setAccessibleName("Visible time range")
        self.left = _TimeHandle(self, 0, "Visible start time")
        self.right = _TimeHandle(self, 1, "Visible end time")
        self.setMinimumWidth(self.left.width() + self.right.width() + 1)
        self.setEnabled(False)
        view.sigXRangeChanged.connect(self.sync_handles)

    def reset(self, duration):
        self.duration = duration
        self.setEnabled(duration > MIN_VIEW_SECONDS)
        self.view.setLimits(xMin=0, xMax=duration, minXRange=min(duration, MIN_VIEW_SECONDS),
                            maxXRange=duration)
        self.view.setXRange(0, duration, padding=0)
        self.sync_handles()

    def track_width(self):
        return self.width() - self.left.width() - self.right.width()

    def move_limit(self, index, seconds):
        left, right = self.view.viewRange()[0]
        if index == 0:
            left = max(0.0, min(seconds, right - MIN_VIEW_SECONDS))
        else:
            right = min(self.duration, max(seconds, left + MIN_VIEW_SECONDS))
        self.view.setXRange(left, right, padding=0)

    def sync_handles(self):
        left, right = self.view.viewRange()[0]
        start, end = (left / self.duration, right / self.duration) if self.duration else (0, 1)
        y = (self.height() - self.left.height()) // 2
        # Place the grips outside the selected band so both remain usable at maximum zoom.
        self.left.move(round(start * self.track_width()), y)
        self.right.move(self.left.width() + round(end * self.track_width()), y)
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.sync_handles()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        y = (self.height() - 6) / 2
        painter.setBrush(QColor("#354452"))
        painter.drawRoundedRect(QRectF(self.left.width(), y, self.track_width(), 6), 3, 3)
        start = self.left.x() + self.left.width()
        painter.setBrush(QColor("#75c6b9" if self.isEnabled() else "#465560"))
        painter.drawRect(QRectF(start, y, self.right.x() - start, 6))
