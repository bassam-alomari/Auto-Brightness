"""Qt view over the existing serialized control engine."""

import base64
import ctypes
import math
import sys
import time
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QEventLoop,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import (
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QIcon,
    QRegion,
)
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QTabWidget,
    QHBoxLayout,
    QBoxLayout,
    QFrame,
    QLabel,
    QListView,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSizePolicy,
    QSystemTrayIcon,
    QStyle,
    QStyleOptionButton,
    QStyleOptionSlider,
    QStyleOptionComboBox,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from .adaptive import image_target, CURVES
from .comfort_ui import CurveDialog, History, DIAGNOSTICS
from .comfort import target as custom_target
from .extras_ui import ExtrasMixin
from .easy_ui import EasyMixin
from .tuning_ui import TuningMixin
from .session_ui import SessionMixin, accessible_widgets
from .experience_ui import ExperienceMixin
from .review_ui import ReviewUiMixin, HelpDialog, GlassTabBar
from .camera import sample
from . import __version__
from .i18n import LANGUAGES, literal
from .themes import THEME_NAMES
from .glass_pixels import sample_desktop


class ToggleSwitch(QCheckBox):
    """Accessible checkbox semantics with an animated, pill-shaped switch."""

    def __init__(self, text=""):
        super().__init__(text)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.show_focus_ring = False
        self.position = 0.0
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(160)
        self.animation.valueChanged.connect(self.animate)
        self.toggled.connect(self.transition)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(50)

    def focusInEvent(self, event):
        self.show_focus_ring = event.reason() in (
            Qt.FocusReason.TabFocusReason,
            Qt.FocusReason.BacktabFocusReason,
            Qt.FocusReason.ShortcutFocusReason,
        )
        super().focusInEvent(event)
        self.update()

    def mousePressEvent(self, event):
        self.show_focus_ring = False
        super().mousePressEvent(event)
        self.update()

    def hitButton(self, position):
        return self.rect().contains(position)

    def animate(self, value):
        self.position = float(value)
        self.update()

    def transition(self, checked):
        self.animation.stop()
        owner = getattr(self.window(), "engine", None)
        if (
            not self.isVisible()
            or owner is not None
            and owner.preferences.get("reduce_motion", False)
        ):
            self.position = float(checked)
            self.update()
            return
        self.animation.setStartValue(self.position)
        self.animation.setEndValue(float(checked))
        self.animation.start()

    def paintEvent(self, event):
        option = QStyleOptionButton()
        self.initStyleOption(option)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        owner = getattr(self.window(), "engine", None)
        rtl = (
            owner.language == "ar"
            if owner is not None
            else self.layoutDirection() == Qt.LayoutDirection.RightToLeft
        )
        track = QRectF(4, (self.height() - 28) / 2, 60, 28)
        text_rect = QRectF(76, 2, max(0, self.width() - 80), self.height() - 4)
        painter.setPen(option.palette.color(option.palette.ColorRole.WindowText))
        if not self.isEnabled():
            painter.setOpacity(0.45)
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignVCenter
            | Qt.AlignmentFlag.AlignAbsolute
            | (Qt.AlignmentFlag.AlignRight if rtl else Qt.AlignmentFlag.AlignLeft)
            | Qt.TextFlag.TextWordWrap
            | (Qt.TextFlag.TextForceRightToLeft if rtl else Qt.TextFlag.TextForceLeftToRight),
            self.text(),
        )
        painter.setOpacity(1.0)
        enabled = self.isEnabled()
        owner = getattr(self.window(), "engine", None)
        glass = owner is not None and owner.theme == "glass"
        color = (
            QColor(65, 151, 237, 35 if glass else 190)
            if self.isChecked()
            else QColor(130, 145, 160, 8 if glass else 65)
        )
        if not enabled:
            color.setAlpha(45)
        painter.setPen(QPen(QColor(255, 255, 255, 95 if enabled else 35), 1))
        painter.setBrush(color)
        painter.drawRoundedRect(track, track.height() / 2, track.height() / 2)
        progress = self.position
        if self.layoutDirection() == Qt.LayoutDirection.RightToLeft:
            progress = 1 - progress
        flex = (
            math.sin(math.pi * progress)
            if glass and self.animation.state() == QVariantAnimation.State.Running
            else 0
        )
        thumb_width, thumb_height = 40 + 4 * flex, 24 - 2 * flex
        anchor = track.left() + 22 + progress * (track.width() - 44)
        knob = QRectF(
            anchor - thumb_width / 2,
            track.center().y() - thumb_height / 2,
            thumb_width,
            thumb_height,
        )
        painter.setPen(Qt.PenStyle.NoPen)
        if glass:
            painter.setBrush(QColor(0, 0, 0, 45))
            painter.drawRoundedRect(knob.translated(0, 2), 12, 12)
            wash = QLinearGradient(knob.topLeft(), knob.bottomLeft())
            wash.setColorAt(0, QColor(255, 255, 255, 65))
            wash.setColorAt(0.45, QColor(160, 180, 200, 20))
            wash.setColorAt(1, QColor(255, 255, 255, 35))
            painter.setBrush(wash)
        else:
            painter.setBrush(QColor("#ffffff"))
        painter.setPen(QPen(QColor(215, 235, 255, 100 if glass else 170), 1))
        painter.drawRoundedRect(knob, 12, 12)
        if self.hasFocus() and self.show_focus_ring:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#64b5ff"), 2))
            painter.drawRoundedRect(track.adjusted(-2, -2, 2, 2), 14, 14)


class NoWheelSpinBox(QSpinBox):
    def wheelEvent(self, event):
        event.ignore()


class GlassSlider(QSlider):
    """Native slider input with explicit rounded painting independent of QSS."""

    def wheelEvent(self, event):
        event.ignore()

    def __init__(self, orientation):
        super().__init__(orientation)
        self.setMinimumHeight(44)
        self.keyboard_focus = False
        self.stretch = 0.0
        self.stretch_animation = QVariantAnimation(self)
        self.stretch_animation.setDuration(140)
        self.stretch_animation.valueChanged.connect(self.update_stretch)
        self.sliderPressed.connect(lambda: self.animate_stretch(1.0))
        self.sliderReleased.connect(lambda: self.animate_stretch(0.0))

    def focusInEvent(self, event):
        self.keyboard_focus = event.reason() in (
            Qt.FocusReason.TabFocusReason,
            Qt.FocusReason.BacktabFocusReason,
            Qt.FocusReason.ShortcutFocusReason,
        )
        super().focusInEvent(event)
        self.update()

    def mousePressEvent(self, event):
        self.keyboard_focus = False
        super().mousePressEvent(event)
        self.update()

    def update_stretch(self, value):
        self.stretch = float(value)
        self.update()

    def animate_stretch(self, target):
        self.stretch_animation.stop()
        engine = getattr(self.window(), "engine", None)
        if engine is None or engine.theme != "glass":
            self.update_stretch(0.0)
        elif engine.preferences.get("reduce_motion", False) or not self.isVisible():
            self.update_stretch(target)
        else:
            self.stretch_animation.setStartValue(self.stretch)
            self.stretch_animation.setEndValue(target)
            self.stretch_animation.start()

    def paintEvent(self, event):
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        handle = self.style().subControlRect(
            QStyle.ComplexControl.CC_Slider, option, QStyle.SubControl.SC_SliderHandle, self
        )
        center = handle.center().x()
        y = self.height() / 2
        glass = getattr(self.window(), "engine", None)
        glass = glass is not None and glass.theme == "glass"
        half = 28 if glass else 13
        inset = half + 3
        center = max(inset, min(center, self.width() - inset))
        track = QRectF(inset, y - 2.5, max(0, self.width() - 2 * inset), 5)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(160, 173, 189, 100))
        painter.drawRoundedRect(track, 2.5, 2.5)
        start, end = (center, track.right()) if option.upsideDown else (track.left(), center)
        painter.setBrush(QColor(65, 151, 250, 220))
        painter.drawRoundedRect(QRectF(start, y - 2.5, max(0, end - start), 5), 2.5, 2.5)
        stretch = self.stretch if glass else 0
        knob_width = min(self.width() - 4, half * 2 + 14 * stretch)
        knob_height = 34 - 3 * stretch if glass else 26
        left = max(2, min(center - knob_width / 2, self.width() - knob_width - 2))
        knob = QRectF(left, y - knob_height / 2, knob_width, knob_height)
        radius = knob.height() / 2
        if glass:
            painter.setBrush(QColor(0, 0, 0, 45))
            painter.drawRoundedRect(knob.translated(0, 2), radius, radius)
        wash = QLinearGradient(knob.topLeft(), knob.bottomLeft())
        wash.setColorAt(0, QColor(255, 255, 255, 65 if glass else 255))
        wash.setColorAt(0.45, QColor(160, 180, 200, 20 if glass else 255))
        wash.setColorAt(1, QColor(255, 255, 255, 35 if glass else 255))
        painter.setBrush(wash if glass else QColor("#ffffff"))
        painter.setPen(QPen(QColor(215, 235, 255, 100) if glass else QColor("#b9c7d6"), 1))
        painter.drawRoundedRect(knob, radius, radius)
        if self.hasFocus() and self.keyboard_focus and not self.isSliderDown():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#d8eafa") if glass else QColor("#64b5ff"), 1))
            painter.drawRoundedRect(knob.adjusted(-2, -2, 2, 2), radius + 2, radius + 2)


class GlassMenu(QMenu):
    def __init__(self, parent):
        super().__init__(parent)
        if parent.engine.theme == "glass":
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)

    def showEvent(self, event):
        super().showEvent(event)
        if self.parent().engine.theme == "glass":
            from .backdrop import apply_backdrop

            apply_backdrop(int(self.winId()), True)
            path = QPainterPath()
            path.addRoundedRect(QRectF(self.rect()), 14, 14)
            self.setMask(QRegion(path.toFillPolygon().toPolygon()))


class RoundedItemDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        active = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        committed = index.row() == self.parent().currentIndex()
        rect = QRectF(option.rect).adjusted(3, 1, -3, -1)
        owner = getattr(self.parent().window(), "engine", None)
        glass = owner is not None and owner.theme == "glass"
        if active or hovered or committed:
            painter.setPen(Qt.PenStyle.NoPen)
            if glass:
                fill = QColor("#515258" if active else "#3b3c41")
            else:
                fill = option.palette.highlight().color()
                if not active:
                    fill.setAlpha(100)
            painter.setBrush(fill)
            painter.drawRoundedRect(rect, 7, 7)
        if active:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(
                QPen(QColor("#d1d2d6") if glass else option.palette.highlightedText().color(), 1)
            )
            painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 7, 7)
        painter.setPen(
            option.palette.highlightedText().color() if active else option.palette.text().color()
        )
        if committed:
            dot_x = (
                rect.left() + 8
                if option.direction == Qt.LayoutDirection.RightToLeft
                else rect.right() - 8
            )
            painter.setBrush(painter.pen().color())
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(dot_x, rect.center().y()), 2, 2)
            painter.setPen(
                option.palette.highlightedText().color()
                if active
                else option.palette.text().color()
            )
        painter.drawText(
            rect.adjusted(12, 0, -12, 0),
            Qt.AlignmentFlag.AlignVCenter
            | (
                Qt.AlignmentFlag.AlignRight
                if option.direction == Qt.LayoutDirection.RightToLeft
                else Qt.AlignmentFlag.AlignLeft
            ),
            str(index.data() or ""),
        )
        painter.restore()

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setHeight(max(40, size.height()))
        return size


class RoundedCombo(QComboBox):
    def paintEvent(self, event):
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        owner = getattr(self.window(), "engine", None)
        rtl = owner is not None and owner.language == "ar"
        option.direction = Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight
        text = option.currentText
        option.currentText = ""
        painter = QPainter(self)
        self.style().drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option, painter, self)
        rect = (
            self.style()
            .subControlRect(
                QStyle.ComplexControl.CC_ComboBox,
                option,
                QStyle.SubControl.SC_ComboBoxEditField,
                self,
            )
            .adjusted(4, 0, -4, 0)
        )
        painter.setPen(option.palette.color(option.palette.ColorRole.Text))
        flags = Qt.AlignmentFlag.AlignVCenter | (
            Qt.AlignmentFlag.AlignRight if rtl else Qt.AlignmentFlag.AlignLeft
        )
        painter.drawText(
            rect,
            flags,
            self.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, rect.width()),
        )

    def wheelEvent(self, event):
        event.ignore()

    def __init__(self):
        super().__init__()
        self.popup = None
        self.popup_list = None
        self.popup_anchors = []
        self.view().setMouseTracking(True)

    def popup_rect(self):
        area = self.window().rect().translated(self.window().mapToGlobal(QPoint()))
        area = area.intersected(self.screen().availableGeometry()).adjusted(5, 5, -5, -5)
        if area.isEmpty():
            return QRect()
        origin = self.mapToGlobal(QPoint())
        below = origin.y() + self.height() + 3
        above = origin.y() - 3
        down_room = area.bottom() - below + 1
        up_room = above - area.top()
        rows = 40 * self.count()
        wanted = rows + 10
        down = wanted <= down_room or down_room >= up_room
        height = min(wanted, down_room if down else up_room)
        if height < 18:
            return QRect()
        font = self.fontMetrics()
        widest = max(font.horizontalAdvance(self.itemText(row)) for row in range(self.count()))
        width = min(max(self.width(), widest + 44), area.width())
        x = origin.x() + self.width() - width if self.isRightToLeft() else origin.x()
        x = max(area.left(), min(x, area.right() - width + 1))
        y = below if down else above - height
        return QRect(x, y, width, height)

    def showPopup(self):
        if not self.count():
            return
        geometry = self.popup_rect()
        if geometry.isEmpty():
            return
        owner = getattr(self.window(), "engine", None)
        glass = owner is not None and owner.theme == "glass"
        palette = owner.palette if owner is not None else {}
        fill = "#292a2e" if glass else palette.get("card", self.palette().base().color().name())
        ink = "#f5f5f7" if glass else palette.get("ink", self.palette().text().color().name())
        line = "#55565c" if glass else palette.get("line", self.palette().mid().color().name())
        if self.popup is not None:
            self.popup.close()
        popup = QFrame(self, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        popup.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.popup = popup
        popup.setObjectName("boundedComboPopup")
        popup.setStyleSheet(
            f"#boundedComboPopup {{background:{fill};border:1px solid {line};border-radius:10px;}}"
            f"#boundedComboPopup QListView {{background:{fill};color:{ink};"
            f"selection-color:{ink};border:0;outline:0;}}"
            "#boundedComboPopup QScrollBar:vertical {width:10px;}"
            "#boundedComboPopup QScrollBar::handle:vertical {background:#777980;min-height:24px;}"
        )
        layout = QVBoxLayout(popup)
        layout.setContentsMargins(5, 5, 5, 5)
        view = QListView(popup)
        self.popup_list = view
        view.setModel(self.model())
        view.setRootIndex(self.rootModelIndex())
        view.setModelColumn(self.modelColumn())
        view.setFont(self.font())
        view.setLayoutDirection(self.layoutDirection())
        view.setAccessibleName(self.accessibleName() or self.currentText())
        view.setMouseTracking(True)
        view.setItemDelegate(RoundedItemDelegate(self))
        view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        view.clicked.connect(self.commit_popup_index)
        view.installEventFilter(self)
        layout.addWidget(view)

        popup.setGeometry(geometry)
        path = QPainterPath()
        path.addRoundedRect(QRectF(popup.rect()), 10, 10)
        popup.setMask(QRegion(path.toFillPolygon().toPolygon()))
        popup.installEventFilter(self)
        popup.show()
        view.setFocus(Qt.FocusReason.PopupFocusReason)
        current = self.model().index(self.currentIndex(), self.modelColumn(), self.rootModelIndex())
        view.setCurrentIndex(current)
        view.scrollTo(current, QAbstractItemView.ScrollHint.EnsureVisible)
        anchor = self
        while anchor is not None and popup.isVisible():
            anchor.installEventFilter(self)
            self.popup_anchors.append(anchor)
            if anchor.isWindow():
                break
            anchor = anchor.parentWidget()

    def commit_popup_index(self, index):
        if not index.isValid() or not index.flags() & Qt.ItemFlag.ItemIsEnabled:
            return
        self.hidePopup()
        self.setFocus(Qt.FocusReason.PopupFocusReason)
        self.setCurrentIndex(index.row())
        self.activated.emit(index.row())

    def clear_popup_anchors(self):
        for anchor in self.popup_anchors:
            anchor.removeEventFilter(self)
        self.popup_anchors.clear()

    def eventFilter(self, watched, event):
        if watched is self.popup and event.type() == QEvent.Type.MouseButtonPress:
            if not watched.rect().contains(event.position().toPoint()):
                watched.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
                self.hidePopup()
                return True
        if watched is self.popup and event.type() == QEvent.Type.Hide:
            popup = self.popup
            popup.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
            self.popup = self.popup_list = None
            self.clear_popup_anchors()
            popup.deleteLater()
        elif watched is self.popup_list and event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                self.hidePopup()
                self.setFocus(Qt.FocusReason.PopupFocusReason)
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.commit_popup_index(watched.currentIndex())
                return True
        elif watched in self.popup_anchors and event.type() in (
            QEvent.Type.Move,
            QEvent.Type.Resize,
            QEvent.Type.Hide,
        ):
            self.hidePopup()
        return super().eventFilter(watched, event)

    def hidePopup(self):
        self.clear_popup_anchors()
        if self.popup is not None:
            self.popup.close()
        super().hidePopup()


class TitleButton(QPushButton):
    def __init__(self, kind, owner):
        super().__init__("")
        self.kind = kind
        self.owner = owner

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        engine = self.owner.engine
        pen = QPen(QColor("white" if engine.theme == "glass" else engine.palette["ink"]), 1.3)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        x, y = self.width() // 2, self.height() // 2
        if self.kind == "−":
            painter.drawLine(x - 5, y, x + 5, y)
        elif self.kind == "□":
            painter.drawRect(QRectF(x - 5, y - 5, 10, 10))
        else:
            painter.drawLine(x - 5, y - 5, x + 5, y + 5)
            painter.drawLine(x - 5, y + 5, x + 5, y - 5)


class TitleHeader(QWidget):
    def __init__(self, window):
        super().__init__()
        self.owner = window

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.owner.windowHandle():
            self.owner.windowHandle().startSystemMove()
        else:
            super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.owner.toggle_maximize()


class Surface(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(26, 24, 26, 26)
        self.layout_box.setSpacing(14)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bounds = QRectF(2, 3, self.width() - 4, self.height() - 6)
        path = QPainterPath()
        path.addRoundedRect(bounds, 16, 16)
        glass = self.window.engine.theme == "glass"
        if glass:
            painter.fillPath(path, QColor(29, 30, 33, 221))
            painter.strokePath(path, QPen(QColor(255, 255, 255, 29), 1))
        else:
            palette = self.window.engine.palette
            painter.fillPath(path, QColor(palette["card"]))
            painter.setPen(QPen(QColor(palette["line"]), 1))
            painter.drawPath(path)


class Curve(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.setMinimumHeight(160)

    def paintEvent(self, event):
        e = self.window.engine
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(
            QPen(QColor(255, 255, 255, 55) if e.theme == "glass" else QColor(e.palette["line"]), 1)
        )
        for y in (25, 60, 95, 130):
            painter.drawLine(15, y, self.width() - 15, y)
        path = QPainterPath()
        span = max(80, e.preferences["custom_points"][-1][0])
        for i in range(101):
            value = image_target(
                i * span / 100, e.low.get(), e.high.get(), e.preferences["brightness_curve"]
            )
            if e.preferences["brightness_curve"] == "custom":
                value = custom_target(
                    i * span / 100, e.low.get(), e.high.get(), e.preferences["custom_points"]
                )
            x, y = 15 + (self.width() - 30) * i / 100, 135 - value
            if i:
                path.lineTo(x, y)
            else:
                path.moveTo(x, y)
        painter.setPen(QPen(QColor("#d1f9ff" if e.theme == "glass" else e.palette["accent"]), 3))
        painter.drawPath(path)
        painter.setPen(QColor("white" if e.theme == "glass" else e.palette["muted"]))
        flags = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute
        for key, arabic, value, right in (
            ("Dim", "خافت", e.low.get(), False),
            ("Bright", "ساطع", e.high.get(), True),
        ):
            label = self.window.tr(key, arabic)
            number = f"{value}%"
            if e.language == "ar":
                caption = "\u200f" + label + ": \u2066" + number + "\u2069"
                direction = Qt.TextFlag.TextForceRightToLeft
            else:
                caption = label + ": " + number
                direction = Qt.TextFlag.TextForceLeftToRight
            width = (self.width() - 30) / 2
            rect = QRectF(15 + (width if right else 0), 138, width, 22)
            align = Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft
            painter.drawText(rect, flags | align | direction, caption)


class Window(
    ReviewUiMixin, ExperienceMixin, SessionMixin, TuningMixin, EasyMixin, ExtrasMixin, QWidget
):
    def __init__(self, root, engine):
        super().__init__()
        self.root, self.engine = root, engine
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self.backdrop_available = False
        self.glass_frame = QImage()
        self.glass_refresh = QTimer(self)
        self.glass_refresh.setInterval(110)
        self.glass_moving = False
        self.glass_still_frames = 0
        self.glass_refresh.timeout.connect(self.refresh_glass_frame)
        self.expanded = False
        self.restore_geometry = None
        self.page = "home"
        self.advanced_visible = False
        self.settings_query = ""
        self.signature = None
        self.closing = False
        self.update_pending = False
        self.pending_update = None
        self.update_message = ""
        self.shortcut_keys = []
        self.shortcut_status = ""
        self._pumping = False
        self.tray = QSystemTrayIcon(self)
        icon = self.make_icon()
        self.setWindowIcon(icon)
        QApplication.instance().setWindowIcon(icon)
        self.tray.setIcon(icon)
        self.tray.activated.connect(self.tray_activate)
        self.resize(1000, 830)
        self.setMinimumSize(540, 480)
        self.build()
        self.session_registered = False
        try:
            api = ctypes.windll.wtsapi32.WTSRegisterSessionNotification
            api.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            api.restype = ctypes.c_int
            self.session_registered = bool(api(ctypes.c_void_p(int(self.winId())), 0))
        except (AttributeError, OSError):
            pass
        self.pump = QTimer(self)
        self.pump.timeout.connect(self.sync)
        self.glass_save = QTimer(self)
        self.glass_save.setSingleShot(True)
        self.glass_save.timeout.connect(self.engine.persist)
        self.pump.start(100)
        self.configure_shortcuts()

    def tr(self, english, arabic):
        return literal(
            self.engine.language, english, arabic, self.engine.preferences["arabic_dialect"]
        )

    def make_icon(self):
        return QIcon(str(Path(__file__).with_name("app.ico")))

    def label(self, text, heading=False):
        label = QLabel(text)
        label.setWordWrap(True)
        if heading:
            label.setObjectName("heading")
        return label

    def button(self, key, action, primary=False):
        button = QPushButton(self.engine.t(key))
        if primary:
            button.setObjectName("primary")
        button.clicked.connect(action)
        return button

    def combo(self, labels, index, action):
        combo = RoundedCombo()
        combo.addItems(labels)
        combo.setCurrentIndex(index)
        combo.currentIndexChanged.connect(action)
        return combo

    def card(self, parent_layout):
        card = Surface(self)
        parent_layout.addWidget(card, 1)
        return card.layout_box

    def checkbox(self, key, value, action):
        check = ToggleSwitch(self.engine.t(key))
        check.setChecked(value)
        check.toggled.connect(action)
        return check

    def build(self):
        e = self.engine
        if self.layout():
            old = self.layout()
            while old.count():
                item = old.takeAt(0)
                if item.widget():
                    item.widget().hide()
                    item.widget().deleteLater()
            old_holder = QWidget()
            old_holder.setLayout(old)
            old_holder.deleteLater()
        glass = e.theme == "glass"
        dark_theme = e.theme == "dark" or e.palette.get("dark", False)
        ink = "#ffffff" if glass else e.palette["ink"]
        muted = "#d0d1d4" if glass else e.palette["muted"]
        fill = "rgba(255,255,255,17)" if glass else e.palette["tint"]
        border = "rgba(255,255,255,37)" if glass else e.palette["line"]
        popup_bg = "rgba(26,27,31,75)" if glass else e.palette["card"]
        popup_ink = "#f5f5f7" if glass else e.palette["ink"]
        popup_selection = "rgba(242,245,250,51)" if glass else e.palette["tint"]
        icons = "dark" if glass or dark_theme else "light"
        down = (Path(__file__).parent / f"down-{icons}.svg").as_posix()
        up = (Path(__file__).parent / f"up-{icons}.svg").as_posix()
        self.setStyleSheet(f"""
            QWidget {{ font-family: 'Segoe UI'; font-size: 14px; color: {ink}; background: transparent; }}
            QLabel#heading {{ font-size: 20px; font-weight: 600; }}
            QLabel#metric {{ font-size: 64px; font-weight: 600; }}
            QLabel#muted {{ color: {muted}; }}
            QPushButton, QComboBox, QSpinBox, QLineEdit#settingsSearch {{ background: {fill}; border: 1px solid {border}; border-radius: 11px; padding: 7px 12px; min-height: 20px; }}
            QComboBox {{ padding-left: 16px; padding-right: 42px; }}
            QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: top right; width: 30px; border: none; background: transparent; }}
            QComboBox::down-arrow {{ image: url("{down}"); width: 14px; height: 12px; }}
            QSpinBox {{ padding-right: 42px; }}
            QSpinBox::up-button {{ subcontrol-origin: padding; subcontrol-position: top right; width: 30px; border: none; background: transparent; }}
            QSpinBox::down-button {{ subcontrol-origin: padding; subcontrol-position: bottom right; width: 30px; border: none; background: transparent; }}
            QSpinBox::up-arrow {{ image: url("{up}"); width: 12px; height: 10px; }}
            QSpinBox::down-arrow {{ image: url("{down}"); width: 12px; height: 10px; }}
            QPushButton#quiet {{ background:transparent; border-color:transparent; padding:4px 8px; }}
            QPushButton#quiet:hover, QPushButton:pressed {{ background:rgba(130,130,130,45); }}
            QPushButton:focus, QComboBox:focus {{ border-color: {"#b8b8bb" if glass else e.palette["accent"]}; }}
            QPushButton:hover {{ background: {"rgba(255,255,255,60)" if glass else e.palette["line"]}; }}
            QPushButton#primary {{ background: {"rgba(246,248,252,54)" if glass else e.palette["accent"]}; color: white; border-color: {border}; }}
            QPushButton:disabled {{ color: {"#a8a8ad" if glass else e.palette["muted"]}; }}
            QComboBox QAbstractItemView {{ background: {popup_bg}; color: {popup_ink}; selection-background-color: {popup_selection}; selection-color: {popup_ink}; border: {"none" if glass else "1px solid " + border}; padding: 8px; border-radius: 22px; outline: 0; }}
            QMenu {{ background: {popup_bg}; color: {popup_ink}; border-radius: 14px; padding: 8px; }}
            QMenu::item {{ padding: 10px 18px; margin: 2px 4px; border-radius: 9px; border: none; }}
            QMenu::item:selected {{ background: {popup_selection}; border-radius: 9px; }}
            QScrollArea {{ border: none; }}
            QScrollBar:vertical {{ background: transparent; width: 8px; }}
            QScrollBar::handle:vertical {{ background: {"rgba(255,255,255,25)" if glass else border}; border-radius: 4px; min-height: 30px; }}
            QScrollBar::handle:vertical:hover {{ background: {"rgba(255,255,255,65)" if glass else border}; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
            QCheckBox {{ spacing: 10px; padding: 4px; }}
            QCheckBox::indicator {{ width: 60px; height: 28px; border: 1px solid {border}; border-radius: 6px; background: {fill}; }}
            QCheckBox::indicator:checked {{ background: #4b9fe5; border: 2px solid white; }}
            QSlider {{ padding: 3px; }}
            QSlider::groove:horizontal {{ background: {border}; height: 5px; border-radius: 2px; }}
            QSlider::handle:horizontal {{ background: {"rgba(255,255,255,25)" if glass else "white"}; border: 1px solid {"rgba(255,255,255,130)" if glass else "#aac9e9"}; width: {56 if glass else 26}px; margin: -10px 0; border-radius: 13px; }}
            QSlider::handle:horizontal:hover {{ background: {"rgba(255,255,255,55)" if glass else "#e4f1ff"}; }}
            QSlider::handle:horizontal:pressed {{ background: {"rgba(255,255,255,75)" if glass else "#c6e3ff"}; }}
        """)
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if e.language == "ar" else Qt.LayoutDirection.LeftToRight
        )
        self.setWindowTitle(e.t("app") + " · " + __version__)
        if glass:
            self.clearMask()
        else:
            self.update_window_mask()
        self.refresh_glass_frame()
        try:
            dark = ctypes.c_int(glass or dark_theme)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(int(self.winId())), 20, ctypes.byref(dark), 4
            )
        except (AttributeError, OSError):
            pass
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 22)
        outer.setSpacing(20)
        header = TitleHeader(self)
        row = QHBoxLayout(header)
        row.setContentsMargins(2, 0, 2, 0)
        titles = QVBoxLayout()
        titles.addWidget(self.label(e.t("app"), True))
        titles.addWidget(self.label(e.t("simple_subtitle")))
        row.addLayout(titles, 1)
        self.language_button = self.button("language", self.language_menu)
        navigation = self.button(
            "home" if self.page == "settings" else "settings", self.toggle_page
        )
        for button in (self.language_button, navigation):
            button.setObjectName("quiet")
            row.addWidget(button)
        controls = QHBoxLayout()
        for text, tip, action in [
            ("−", self.tr("Minimize", "تصغير"), self.showMinimized),
            ("□", self.tr("Maximize / restore", "تكبير / استعادة"), self.toggle_maximize),
            ("×", self.tr("Close", "إغلاق"), self.close),
        ]:
            control = TitleButton(text, self)
            control.setToolTip(tip)
            control.setAccessibleName(tip)
            control.setFixedSize(38, 34)
            control.setStyleSheet(
                "QPushButton { padding: 0; border: none; background: transparent; font-size: 14px; }"
                "QToolTip { font-family: 'Segoe UI'; font-size: 14px; font-weight: normal; "
                "padding: 4px 8px; color: #f5f5f7; background: #24262b; "
                "border: 1px solid #454850; border-radius: 4px; }"
            )
            control.clicked.connect(action)
            controls.addWidget(control)
        row.addLayout(controls)
        outer.addWidget(header)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.viewport().setAutoFillBackground(False)
        content = QWidget()
        content.setAutoFillBackground(False)
        self.content_layout = QVBoxLayout(content)
        self.content_layout.setContentsMargins(
            8 if e.language == "ar" else 0, 0, 0 if e.language == "ar" else 8, 10
        )
        self.content_layout.setSpacing(12)

        panels = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.panels = panels
        panels.setDirection(
            QBoxLayout.Direction.TopToBottom
            if self.width() < 900
            else QBoxLayout.Direction.LeftToRight
        )
        panels.setSpacing(12)
        self.content_layout.addLayout(panels)
        if self.page == "home":
            self.home(panels)
        else:
            self.settings(panels)
        about = self.label(e.t("about_short"))
        about.setObjectName("muted")
        if glass:
            about.setStyleSheet(
                "background: rgba(26,28,31,125); border-radius: 12px; padding: 8px; color: white;"
            )
        self.content_layout.addWidget(about)
        self.content_layout.addStretch()
        self.main_scroll = scroll
        scroll.setWidget(content)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.verticalScrollBar().valueChanged.connect(self.repaint_surfaces)
        outer.addWidget(scroll, 1)
        status_card = Surface(self)
        status_card.layout_box.setContentsMargins(14, 10, 14, 10)
        status_card.layout_box.setSpacing(2)
        self.status_title = self.label("")
        self.status_title.setStyleSheet("font-weight: 600;")
        self.status_text = self.label("")
        self.reason_text = self.label("")
        self.status_text.setObjectName("muted")
        self.reason_text.setObjectName("muted")
        status_card.layout_box.addWidget(self.status_title)
        status_card.layout_box.addWidget(self.status_text)
        status_card.layout_box.addWidget(self.reason_text)
        outer.addWidget(status_card)
        self.signature = (e.language, e.theme, self.page)
        self.update_values()
        self.update()
        self.update_tray_menu()
        self.configure_shortcuts()
        accessible_widgets(self)

    def home(self, panels):
        e = self.engine
        left, right = self.card(panels), self.card(panels)
        left.addWidget(self.label(e.t("automatic"), True))
        self.mode_label = self.label("")
        left.addWidget(self.mode_label, 0, Qt.AlignmentFlag.AlignLeading)
        self.trial_label = self.label("")
        left.addWidget(self.trial_label)
        self.trial_keep = QPushButton(self.tr("Keep trial settings", "الاحتفاظ بإعدادات التجربة"))
        self.trial_keep.clicked.connect(lambda: self.engine.end_trial(True))
        left.addWidget(self.trial_keep)
        self.trial_revert = QPushButton(self.tr("Revert trial now", "إنهاء التجربة والرجوع الآن"))
        self.trial_revert.clicked.connect(lambda: self.engine.end_trial(False))
        left.addWidget(self.trial_revert)
        self.review_alert = self.label("")
        left.addWidget(self.review_alert)
        help_button = QPushButton(self.tr("Control status and help", "حالة التحكم والمساعدة"))
        help_button.clicked.connect(lambda: self.open_review(HelpDialog))
        help_button.setObjectName("quiet")
        left.addWidget(help_button)
        self.decision_label = self.label("")
        left.addWidget(self.decision_label)
        self.dim_resume_button = QPushButton(
            self.tr("Review interrupted brightness trial", "مراجعة تجربة السطوع المنقطعة")
        )
        self.dim_resume_button.clicked.connect(self.offer_dim_recovery)
        left.addWidget(self.dim_resume_button)
        session_button = QPushButton(self.tr("Session and updates", "الجلسة والتحديثات"))
        self.session_home_button = session_button
        session_button.clicked.connect(self.session_dialog)
        session_button.setObjectName("quiet")
        left.addWidget(session_button)
        left.addWidget(self.label(e.t("screen_level")))
        self.metric_label = QLabel("—")
        self.metric_label.setObjectName("metric")
        self.metric_label.setAlignment(
            Qt.AlignmentFlag.AlignVCenter
            | (Qt.AlignmentFlag.AlignRight if e.language == "ar" else Qt.AlignmentFlag.AlignLeft)
        )
        left.addWidget(self.metric_label)
        left.addWidget(self.label(e.t("one_click")))
        buttons = QHBoxLayout()
        self.start_button = self.button("start_simple", e.start, True)
        self.stop_button = self.button("stop", e.stop)
        buttons.addWidget(self.start_button)
        buttons.addWidget(self.stop_button)
        left.addLayout(buttons)
        self.pause_combo = self.combo(
            [
                self.tr("Pause temporarily…", "إيقاف مؤقت…"),
                self.tr("15 minutes", "15 دقيقة"),
                self.tr("30 minutes", "30 دقيقة"),
                self.tr("60 minutes", "60 دقيقة"),
            ],
            0,
            self.pause_for,
        )
        left.addWidget(self.pause_combo)
        self.pause_countdown = self.label("")
        left.addWidget(self.pause_countdown)
        self.resume_button = QPushButton(self.tr("Resume now", "استئناف الآن"))
        self.resume_button.clicked.connect(e.resume_now)
        left.addWidget(self.resume_button)
        manual_row = QHBoxLayout()
        self.manual_slider = GlassSlider(Qt.Orientation.Horizontal)
        self.manual_slider.setRange(0, 100)
        self.manual_slider.setValue(50)
        self.manual_slider.setToolTip(
            self.tr(
                "Scale: 0–100%. Brightness range: 0–100%.",
                "المقياس من ٠ إلى ١٠٠٪. تطبيق السطوع بطلب ١٠٪ على الأقل.",
            )
        )
        self.manual_text = QLabel("50%")
        self.manual_text.setFixedWidth(
            self.manual_text.fontMetrics().horizontalAdvance("100%") + 16
        )
        self.manual_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.manual_slider.valueChanged.connect(lambda v: self.manual_text.setText(f"{v}%"))
        manual_row.addWidget(self.manual_slider, 1)
        left.addLayout(manual_row)
        left.addWidget(self.manual_text, 0, Qt.AlignmentFlag.AlignHCenter)
        self.manual_button = self.button("manual_set", self.manual)
        left.addWidget(self.manual_button)
        self.save_manual_button = QPushButton(
            self.tr("Save this brightness to my curve", "حفظ هذا السطوع في منحناي")
        )
        self.save_manual_button.clicked.connect(self.save_manual_preference)
        left.addWidget(self.save_manual_button)
        left.addWidget(self.label(e.t("manual_tip")))
        left.addStretch()
        self.device_tabs = QTabWidget()
        self.device_tabs.setTabBar(GlassTabBar(e, self.device_tabs))
        self.device_tabs.setStyleSheet(
            "QTabWidget::pane {border:0;background:transparent;}"
            "QTabBar::tab {margin:0 2px 3px;padding:7px 12px;border:1px solid transparent;}"
        )
        self.device_tabs.tabBar().setExpanding(False)
        for title in (self.tr("Screens", "الشاشات"), self.tr("Camera", "الكاميرا")):
            page = QWidget()
            layout = QVBoxLayout(page)
            layout.setContentsMargins(0, 8, 0, 0)
            layout.setSpacing(8)
            self.device_tabs.addTab(page, title)
        screens = self.device_tabs.widget(0).layout()
        camera = self.device_tabs.widget(1).layout()
        self.device_tabs.setCurrentIndex(getattr(self, "device_tab_index", 0))
        self.device_tabs.currentChanged.connect(self.update_device_tab)
        self.update_device_tab(self.device_tabs.currentIndex())
        right.addWidget(self.device_tabs)
        self.camera_required = self.label("")
        self.camera_required.setObjectName("muted")
        self.camera_required.setWordWrap(True)
        left.insertWidget(2, self.camera_required)
        screens.addWidget(self.label(self.tr("Display", "الشاشة"), True))
        self.displays_combo = RoundedCombo()
        self.displays_combo.currentIndexChanged.connect(self.choose_display)
        screens.addWidget(self.displays_combo)
        self.displays_refresh = QPushButton(self.tr("Refresh displays", "تحديث الشاشات"))
        self.displays_refresh.clicked.connect(e.refresh_displays)
        screens.addWidget(self.displays_refresh)
        screens.addWidget(
            self.label(
                self.tr(
                    "External displays require DDC/CI support. Each display keeps its own settings.",
                    "تحتاج الشاشات الخارجية إلى دعم DDC/CI. تُحفظ إعدادات مستقلة لكل شاشة.",
                )
            )
        )
        screens.addStretch()
        camera.addWidget(self.label(e.t("camera"), True))
        self.cameras = RoundedCombo()
        self.cameras.setPlaceholderText(self.tr("Choose a camera", "اختر كاميرا"))
        self.cameras.currentIndexChanged.connect(self.choose_camera)
        camera.addWidget(self.cameras)
        self.refresh_button = self.button("refresh", e.refresh_cameras)
        camera.addWidget(self.refresh_button)
        camera.addWidget(self.label(e.t("live_meter"), True))
        self.reading = self.label("—")
        camera.addWidget(self.reading)
        self.exposure = self.label("")
        self.exposure.setObjectName("muted")
        camera.addWidget(self.exposure)
        self.check_button = QPushButton(self.tr("Check now", "افحص هسا"))
        self.check_button.clicked.connect(self.check_now)
        camera.addWidget(self.check_button)
        preview = ToggleSwitch(
            self.tr(
                "Show latest camera frame (memory only)", "عرض آخر صورة للكاميرا (بالذاكرة فقط)"
            )
        )
        preview.setChecked(e.preview_enabled)
        preview.toggled.connect(self.toggle_preview)
        camera.addWidget(preview)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setVisible(e.preview_enabled)
        camera.addWidget(self.preview)
        note = self.label(
            self.tr(
                "Image luminance is not room illuminance. Stability means repeatable readings, not accuracy.",
                "شدة الصورة مش قياس إضاءة الغرفة. الثبات معناه القراءة متكررة، مش إنها دقيقة.",
            )
        )
        note.setObjectName("muted")
        camera.addWidget(note)
        camera.addWidget(self.label(e.t("privacy_help")))
        camera.addWidget(self.label(self.tr("Last minute", "آخر دقيقة"), True))
        self.history_chart = History(self)
        camera.addWidget(self.history_chart)
        self.diagnostics_label = self.label("")
        camera.addWidget(self.diagnostics_label)
        learn = QPushButton(
            self.tr("Save this brightness for this light", "حفظ هذا السطوع للإضاءة الحالية")
        )
        learn.clicked.connect(self.learn_preference)
        camera.addWidget(learn)
        camera.addStretch()

    def update_device_tab(self, index):
        self.device_tab_index = index
        for page_index in range(self.device_tabs.count()):
            page = self.device_tabs.widget(page_index)
            page.setSizePolicy(
                QSizePolicy.Policy.Preferred,
                QSizePolicy.Policy.Preferred if index == page_index else QSizePolicy.Policy.Ignored,
            )
        self.device_tabs.updateGeometry()

    def settings(self, panels):
        e = self.engine
        left, right = self.card(panels), self.card(panels)
        self.locked = []
        left.addWidget(self.label(e.t("personalize"), True))
        left.addWidget(self.label(e.t("language")))
        left.addWidget(
            self.combo(
                [e.t("system") if key == "auto" else value for key, value in LANGUAGES.items()],
                list(LANGUAGES).index(e.preferences["language"]),
                lambda i: self.change_language(list(LANGUAGES)[i]),
            )
        )
        if e.language == "ar":
            left.addWidget(self.label("أسلوب العربية"))
            left.addWidget(
                self.combo(
                    ["الفصحى", "الأردنية", "المصرية", "الخليجية"],
                    ("msa", "jo", "eg", "gulf").index(e.preferences["arabic_dialect"]),
                    self.change_arabic_dialect,
                )
            )
        left.addWidget(self.label(e.t("appearance")))
        preview = QPushButton(self.tr("Preview appearance…", "معاينة المظهر…"))
        preview.clicked.connect(self.preview_appearance)
        left.addWidget(preview)
        left.addWidget(
            self.combo(
                [e.t("system"), e.t("light_mode"), e.t("dark_mode"), e.t("glass_mode")]
                + [self.tr(*name) for name in THEME_NAMES.values()],
                ("auto", "light", "dark", "glass", *THEME_NAMES).index(e.preferences["theme"]),
                lambda i: self.change_theme(("auto", "light", "dark", "glass", *THEME_NAMES)[i]),
            )
        )
        if e.theme == "glass":
            left.addWidget(self.label(self.tr("Glass transparency", "شفافية الزجاج"), True))
            glass_row = QHBoxLayout()
            glass_row.addWidget(self.label(self.tr("Clear", "صافي")))
            self.glass_slider = GlassSlider(Qt.Orientation.Horizontal)
            self.glass_slider.setRange(0, 100)
            self.glass_slider.setValue(e.preferences["glass_tint"])
            self.glass_slider.setAccessibleName(self.tr("Glass tint strength", "شدة تلوين الزجاج"))
            self.glass_slider.valueChanged.connect(self.change_glass_tint)
            glass_row.addWidget(self.glass_slider, 1)
            glass_row.addWidget(self.label(self.tr("Tinted", "ملوّن")))
            left.addLayout(glass_row)
            self.glass_value = self.label("")
            left.addWidget(self.glass_value)
            self.update_glass_label()
            left.addWidget(
                self.label(
                    self.tr(
                        "Clear reveals more of what's behind the window. Tinted adds contrast for easier reading.",
                        "الصافي ببيّن أكثر اللي ورا النافذة. الملوّن بزيد التباين وبيسهّل القراءة.",
                    )
                )
            )
        left.addWidget(self.checkbox("startup", e.startup_choice.get(), self.startup_change))
        left.addWidget(self.label(e.t("startup_help")))
        for key in ("minimize_tray", "close_tray"):
            left.addWidget(
                self.checkbox(
                    key, e.preferences[key], lambda value, k=key: e.set_tray_option(k, value)
                )
            )
        left.addWidget(self.label(e.t("check_interval"), True))
        left.addWidget(self.label(e.t("interval_help")))
        for key, var in (("on_ac", e.interval_ac), ("on_battery", e.interval_battery)):
            left.addWidget(self.label(e.t(key)))
            spin = NoWheelSpinBox()
            spin.setAlignment(
                Qt.AlignmentFlag.AlignAbsolute
                | (
                    Qt.AlignmentFlag.AlignRight
                    if e.language == "ar"
                    else Qt.AlignmentFlag.AlignLeft
                )
            )
            spin.setRange(5, 600)
            spin.setValue(var.get())
            spin.setSuffix(self.tr(" s", " ثانية"))
            spin.valueChanged.connect(
                lambda value, variable=var: self.interval_change(variable, value)
            )
            left.addWidget(spin)
        right.addWidget(self.label(e.t("limits"), True))
        for key, var, minimum, maximum in (
            ("minimum", e.low, 0, 95),
            ("maximum", e.high, 15, 100),
        ):
            right.addWidget(self.label(e.t(key)))
            spin = NoWheelSpinBox()
            spin.setAlignment(
                Qt.AlignmentFlag.AlignAbsolute
                | (
                    Qt.AlignmentFlag.AlignRight
                    if e.language == "ar"
                    else Qt.AlignmentFlag.AlignLeft
                )
            )
            spin.setRange(minimum, maximum)
            spin.setValue(var.get())
            spin.setSuffix("%")
            spin.valueChanged.connect(lambda value, k=key: self.change_limit(k, value))
            right.addWidget(spin)
            self.locked.append(spin)
            if key == "minimum":
                self.low_spin = spin
            else:
                self.high_spin = spin
        restore = self.checkbox("restore_new", e.restore.get(), self.restore_change)
        right.addWidget(restore)
        self.locked.append(restore)
        protect = self.checkbox("protect_dim", e.preferences["protect_dim"], self.protection_change)
        right.addWidget(protect)
        self.locked.append(protect)
        right.addWidget(self.label(e.t("curve"), True))
        response = self.combo(
            [self.tr(v[0], v[1]) for v in CURVES.values()],
            list(CURVES).index(e.preferences["brightness_curve"]),
            self.change_curve,
        )
        right.addWidget(response)
        self.curve = Curve(self)
        right.addWidget(self.curve)
        preview = QPushButton(self.tr("Preview curve", "معاينة المنحنى"))
        preview.clicked.connect(self.preview_curve)
        right.addWidget(preview)
        right.addWidget(
            self.label(
                self.tr(
                    "Selected curve maps the image average to brightness within your limits.",
                    "المنحنى المحدد يربط متوسط الصورة بالسطوع ضمن الحدود التي تختارها.",
                )
            )
        )
        session_button = QPushButton(self.tr("Session and updates", "الجلسة والتحديثات"))
        session_button.clicked.connect(self.session_dialog)
        left.addWidget(session_button)
        self.review_settings(left)
        self.experience_settings(left)
        self.tuning_settings(left)
        self.extras_settings(left)
        left.addStretch()
        self.comfort_settings(right)
        for spin in self.findChildren(QSpinBox):
            spin.setAlignment(
                Qt.AlignmentFlag.AlignAbsolute
                | (
                    Qt.AlignmentFlag.AlignRight
                    if e.language == "ar"
                    else Qt.AlignmentFlag.AlignLeft
                )
            )
        right.addStretch()
        self.organize_settings(left, right)

    def option_change(self, key, value):
        old = self.engine.preferences[key]
        self.engine.preferences[key] = value
        if not self.engine.persist():
            self.engine.preferences[key] = old
            self.build()

    def comfort_settings(self, layout):
        e = self.engine
        layout.addWidget(self.label(self.tr("Comfort and stability", "الراحة والثبات"), True))
        guard = ToggleSwitch(
            self.tr(
                "Ignore brief changes and prevent flicker", "تجاهل التغيّرات العابرة ومنع التذبذب"
            )
        )
        guard.setChecked(e.preferences["stability_guard"])
        guard.toggled.connect(lambda value: self.option_change("stability_guard", value))
        layout.addWidget(guard)
        layout.addWidget(self.label(self.tr("Minimum change (%)", "أصغر تغيير (%)")))
        band = NoWheelSpinBox()
        band.setAlignment(
            Qt.AlignmentFlag.AlignAbsolute
            | (Qt.AlignmentFlag.AlignRight if e.language == "ar" else Qt.AlignmentFlag.AlignLeft)
        )
        band.setRange(1, 10)
        band.setValue(e.preferences["deadband"])
        band.valueChanged.connect(lambda value: self.option_change("deadband", value))
        layout.addWidget(band)
        layout.addWidget(self.label(self.tr("Transition speed", "سرعة الانتقال")))
        layout.addWidget(
            self.combo(
                [
                    self.tr("Calm (8 s)", "هادئ (8 ثوانٍ)"),
                    self.tr("Balanced (4 s)", "متوازن (4 ثوانٍ)"),
                    self.tr("Fast (1 s)", "سريع (ثانية)"),
                ],
                ("calm", "balanced", "fast").index(e.preferences["transition_speed"]),
                lambda i: self.option_change("transition_speed", ("calm", "balanced", "fast")[i]),
            )
        )
        edit = QPushButton(self.tr("Edit your curve", "تعديل منحناك"))
        edit.clicked.connect(self.edit_curve)
        layout.addWidget(edit)
        self.locked.append(edit)
        profile = ToggleSwitch(
            self.tr("Separate AC and battery limits", "حدود منفصلة للشاحن والبطارية")
        )
        profile.setChecked(e.preferences["power_profiles"])
        profile.toggled.connect(lambda value: self.option_change("power_profiles", value))
        layout.addWidget(profile)
        for mode, en, ar in (
            ("ac", "On AC power", "عند توصيل الشاحن"),
            ("battery", "On battery", "على البطارية"),
        ):
            layout.addWidget(self.label(self.tr(en, ar)))
            for index, label in (
                (0, self.tr("Minimum", "الحد الأدنى")),
                (1, self.tr("Maximum", "الحد الأعلى")),
            ):
                layout.addWidget(self.label(label))
                spin = NoWheelSpinBox()
                spin.setAlignment(
                    Qt.AlignmentFlag.AlignAbsolute
                    | (
                        Qt.AlignmentFlag.AlignRight
                        if e.language == "ar"
                        else Qt.AlignmentFlag.AlignLeft
                    )
                )
                spin.setRange(0, 100)
                spin.setSuffix("%")
                spin.setValue(e.preferences[mode + "_limits"][index])
                spin.valueChanged.connect(
                    lambda value, m=mode, i=index: self.profile_change(m, i, value)
                )
                layout.addWidget(spin)

    def profile_change(self, mode, index, value):
        limits = self.engine.preferences[mode + "_limits"][:]
        limits[index] = value
        if limits[0] >= limits[1]:
            QMessageBox.information(
                self,
                self.tr("Limits", "الحدود"),
                self.tr(
                    "Minimum must be below maximum.", "يجب أن يكون الحد الأدنى أقل من الحد الأعلى."
                ),
            )
            self.build()
            return
        self.option_change(mode + "_limits", limits)

    def edit_curve(self):
        if not self.engine.running and not self.engine.busy:
            self.curve_dialog = CurveDialog(self)
            self.curve_dialog.open()

    def learn_preference(self):
        try:
            self.engine.learn_current()
            QMessageBox.information(
                self,
                self.tr("Saved", "تم الحفظ"),
                self.tr("Preference saved to your curve.", "تم حفظ التفضيل في منحناك."),
            )
        except ValueError as exc:
            QMessageBox.information(
                self,
                self.tr("Preference", "التفضيل"),
                self.tr(
                    str(exc),
                    {
                        "Take a fresh light reading first.": "خذ قراءة جديدة للضوء أولًا.",
                        "Wait for the current operation to finish.": "انتظر انتهاء العملية الحالية.",
                        "Choose a reading between the curve endpoints.": "اختر قراءة بين طرفي المنحنى.",
                        "This preference would reverse the curve. Adjust neighboring points first.": "هذا التفضيل يعكس اتجاه المنحنى. عدّل النقاط المجاورة أولًا.",
                    }.get(str(exc), str(exc)),
                ),
            )

    def notify_expiring_holds(self):
        e = self.engine
        if not e.preferences["notify_hold_expiry"] or not e.running or not self.tray.isVisible():
            return
        now = time.monotonic()
        notices = getattr(self, "hold_notices", {})
        self.hold_notices = {identity: end for identity, end in notices.items() if end > now}
        for display in e.displays:
            identity = display["id"]
            controller = e.display_hold_controller(identity)
            end = controller.hold_until if controller else 0
            if 0 < end - now <= 20 and self.hold_notices.get(identity) != end:
                self.hold_notices[identity] = end
                self.tray.showMessage(
                    self.tr("Brightness hold ending", "تثبيت السطوع على وشك الانتهاء"),
                    self.tr(
                        "{display} resumes soon. Extend the hold in Quick controls.",
                        "ستُستأنف {display} قريبًا. مدّد التثبيت من التحكم السريع.",
                    ).format(display=display["name"]),
                )

    def update_values(self):
        e = self.engine
        self.notify_expiring_holds()
        self.status_title.setText(e.status_title.get())
        self.status_text.setText(e.status.get())
        reason = self.brightness_reason()
        self.reason_text.setText(reason)
        self.reason_text.setVisible(bool(reason) and (e.busy or e.running or bool(e.pause_reasons)))
        self.status_text.setVisible(bool(e.status.get()))
        if self.page == "home":
            self.dim_resume_button.setVisible((e.directory / "pending-dim.json").is_file())
            self.dim_resume_button.setEnabled(
                not (e.busy or e.running or e.resume_pending or e.pause_reasons)
            )
            trial = e.trial_original is not None
            for widget in (self.trial_label, self.trial_keep, self.trial_revert):
                widget.setVisible(trial)
            if trial:
                self.trial_label.setText(
                    self.tr(
                        "Trial: {seconds}s left; Keep stops and saves.",
                        "التجربة: تبقّى {seconds} ثانية؛ الاحتفاظ يوقفها ويحفظها.",
                    ).format(seconds=e.trial_remaining())
                )
            for widget in (self.trial_keep, self.trial_revert):
                widget.setEnabled(not e.trial_ending)
            from .recovery import DECISION_REASONS, decision_reason

            decision = e.decision_values()
            reason = DECISION_REASONS.get(decision_reason(e.last_meter))
            status = self.tr(*reason) if reason else ""
            if e.running or e.pause_reasons:
                current_reason = self.brightness_reason()
                if current_reason != status:
                    status = "\n".join(part for part in (status, current_reason) if part)
            if e.last_reliable_level is not None:
                reliable = self.tr(
                    "Last reliable camera reading: {level}/255 · {seconds}s ago",
                    "آخر قراءة موثوقة للكاميرا: {level}/255 · قبل {seconds} ثانية",
                ).format(
                    level=e.last_reliable_level,
                    seconds=max(0, int(time.monotonic() - e.last_reliable_at)),
                )
                if e.reliable_reading_stale:
                    reliable += " · " + self.tr("Needs a fresh reading", "بحاجة إلى قراءة جديدة")
                status = "\n".join(part for part in (status, reliable) if part)
            self.decision_label.setText(
                self.tr(
                    "Last image: {image}/255 · Curve: {raw}% · After guards: {target}% · Screen: {current}%",
                    "آخر صورة: {image}/255 · المنحنى: {raw}% · بعد الحماية: {target}% · الشاشة: {current}%",
                ).format(**decision)
                + ("\n" + status if status else "")
                if decision
                else status
            )
            release = e.update_client.release
            self.session_home_button.setText(
                self.tr("Update available: ", "يتوفر تحديث: ") + release["version"]
                if release
                else self.tr("Session and updates", "الجلسة والتحديثات")
            )
            self.save_manual_button.setVisible(e.manual_offer_available())
            value = e.display_value.get()
            self.metric_label.setText(f"{value}%" if str(value).isdigit() else "—")
            self.decision_label.setVisible(bool(decision))
            self.camera_required.setText(
                self.tr(
                    "Choose a camera in the Camera tab to start.",
                    "اختر كاميرا من تبويب الكاميرا للتشغيل.",
                )
            )
            self.camera_required.setVisible(not bool(e.selected_device()))
            mode = (
                self.tr("AUTOMATIC ON", "التلقائي شغّال")
                if e.running
                else self.tr("CHECKING / WORKING", "جاري الفحص")
                if e.busy
                else self.tr("Automatic off", "التلقائي متوقف")
            )
            self.mode_label.setText(mode)
            self.mode_label.setStyleSheet(
                "padding: 4px 9px; border-radius: 9px; font-weight: 600; background: "
                + ("rgba(71,147,114,90)" if e.running else "rgba(125,125,125,42)")
                + ";"
            )
            self.check_button.setText(
                self.tr("Check now", "افحص هسا")
                if e.running
                else self.tr("Measure only (brightness unchanged)", "قياس فقط (بدون تغيير السطوع)")
            )
            self.start_button.setEnabled(
                not e.running and not e.busy and not e.pause_reasons and bool(e.selected_device())
            )
            timed = "timed" in e.pause_reasons
            self.pause_combo.setEnabled(e.running or timed)
            self.resume_button.setVisible(timed)
            self.pause_countdown.setVisible(timed)
            if timed:
                remaining = e.pause_remaining()
                minutes, seconds = divmod(remaining, 60)
                self.pause_countdown.setText(
                    self.tr("Resumes in ", "يُستأنف خلال ") + f"{minutes:02d}:{seconds:02d}"
                )
                self.mode_label.setText(self.tr("AUTOMATIC PAUSED", "السطوع التلقائي متوقف مؤقتًا"))
            self.stop_button.setEnabled(e.running or e.busy or e.resume_pending)
            if e.pause_until_ac:
                self.pause_countdown.setText(
                    self.tr("Resumes when charger connects", "يُستأنف عند توصيل الشاحن")
                )
            self.manual_button.setEnabled(not e.running and not e.busy)
            self.manual_slider.setEnabled(not e.running and not e.busy)
            self.refresh_button.setEnabled(not e.running and not e.busy)
            self.check_button.setEnabled(not e.busy and not e.pause_reasons and bool(e.devices))
            self.cameras.setEnabled(
                not e.running and not e.busy and not e.resume_pending and e.trial_original is None
            )
            names = e.device_labels()
            if [self.cameras.itemText(i) for i in range(self.cameras.count())] != names:
                self.cameras.blockSignals(True)
                self.cameras.clear()
                self.cameras.addItems(names)
                device = e.selected_device()
                if device:
                    self.cameras.setCurrentIndex(e.devices.index(device))
                else:
                    self.cameras.setCurrentIndex(-1)
                self.cameras.blockSignals(False)
            m = e.last_meter
            if m:
                self.reading.setText(
                    self.tr(
                        "Image: {level}/255 · Stability: {quality}%\nTarget: {target}%",
                        "الصورة: {level}/٢٥٥ · الثبات: {quality}%\nالهدف: {target}٪",
                    ).format(
                        level=round(m["level"]),
                        quality=round(m["quality"] * 100),
                        target=m["target"],
                    )
                )
                exposure = m.get("exposure")
                if exposure is not None:
                    self.exposure.setText(
                        self.tr(
                            "Exposure: {value} ms",
                            "التعريض: {value} مللي ثانية",
                        ).format(value=f"{1000 * 2**exposure:.1f}")
                    )
                else:
                    self.exposure.setText(
                        self.tr(
                            "Exposure metadata unavailable. Auto-exposure may mask strong lighting.",
                            "بيانات التعريض مش متاحة. التعريض التلقائي ممكن يخفي الضوء القوي.",
                        )
                    )
                self.preview.setVisible(e.preview_enabled)
                png = m.get("preview")
                if e.preview_enabled and png and self.preview.property("source") != png:
                    data = base64.b64decode(png, validate=True)
                    image = QPixmap()
                    if image.loadFromData(data, "PNG"):
                        self.preview.setPixmap(image)
                        self.preview.setProperty("source", png)
        else:
            if getattr(self, "settings_tabs", None):
                self.settings_tabs.setEnabled(e.trial_original is None)
            for index in range(self.panels.count()):
                card = self.panels.itemAt(index).widget()
                if card:
                    card.setEnabled(e.trial_original is None)
            for widget in self.locked:
                widget.setEnabled(
                    not e.running
                    and not e.busy
                    and not e.resume_pending
                    and not e.pause_reasons
                    and e.trial_original is None
                )

    def sync(self):
        if not self.root.winfo_exists():
            self.pump.stop()
            self.tray.hide()
            QApplication.instance().quit()
            return
        if (self.engine.language, self.engine.theme, self.page) != self.signature:
            self.build()
        self.update_values()
        self.update_review_ui()
        self.maybe_wizard()
        if self.page == "settings":
            client = self.engine.update_client
            self.pending_update = client.release
            self.update_message = (
                self.tr("New release: ", "إصدار جديد: ") + client.release["version"]
                if client.release
                else self.tr("Current version: ", "الإصدار الحالي: ") + __version__
            )
            if self.update_label.text() != self.update_message:
                self.update_label.setText(self.update_message)
            self.update_link.setEnabled(bool(self.pending_update))
        if self.page == "home":
            labels = [
                self.tr("Built-in display", "الشاشة الداخلية")
                if d["id"] == "internal"
                else d["name"]
                for d in self.engine.displays
            ]
            target = self.engine.preferences["display_target"]
            if target not in [d["id"] for d in self.engine.displays]:
                labels.append(
                    self.tr(
                        "Saved display unavailable — refresh",
                        "الشاشة المحفوظة غير متاحة — حدّث القائمة",
                    )
                )
            if labels != [
                self.displays_combo.itemText(i) for i in range(self.displays_combo.count())
            ]:
                self.displays_combo.blockSignals(True)
                self.displays_combo.clear()
                self.displays_combo.addItems(labels)
                self.displays_combo.setCurrentIndex(
                    next(
                        (i for i, d in enumerate(self.engine.displays) if d["id"] == target),
                        len(labels) - 1,
                    )
                )
                self.displays_combo.blockSignals(False)
            self.displays_combo.setEnabled(
                not self.engine.running
                and not self.engine.busy
                and not self.engine.resume_pending
                and self.engine.trial_original is None
            )
            self.displays_refresh.setEnabled(not self.engine.running and not self.engine.busy)
            last_row = self.engine.history[-1] if self.engine.history else None
            now = time.monotonic()
            chart_key = (last_row, int(now) if last_row and now - last_row[0] <= 60 else None)
            if chart_key != getattr(self.history_chart, "rendered_history_key", None):
                self.history_chart.rendered_history_key = chart_key
                self.history_chart.update()
            reason = self.engine.diagnostic
            if "timed" in self.engine.pause_reasons:
                message = self.tr(
                    "Automatic mode paused; brightness held and camera stopped.",
                    "الوضع التلقائي متوقف مؤقتًا؛ السطوع محفوظ والكاميرا متوقفة.",
                )
            elif self.engine.controller and time.monotonic() < self.engine.controller.hold_until:
                message = self.tr(
                    "Manual brightness takes priority for three minutes",
                    "السطوع اليدوي له الأولوية لمدة ثلاث دقائق",
                )
            else:
                message = self.tr(
                    *DIAGNOSTICS.get(reason, ("Ready for a light reading", "جاهز لقراءة الضوء"))
                )
            if self.diagnostics_label.text() != message:
                self.diagnostics_label.setText(message)

    def glass_alpha(self, clear, tinted):
        return round(clear + (tinted - clear) * self.engine.preferences["glass_tint"] / 100)

    def update_glass_label(self):
        value = 100 - self.engine.preferences["glass_tint"]
        self.glass_value.setText(
            self.tr("Transparency: {value}%", "الشفافية: {value}%").format(value=value)
        )

    def change_glass_tint(self, value):
        self.engine.preferences["glass_tint"] = value
        self.glass_save.start(180)
        self.update_glass_label()
        self.repaint_surfaces()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # Clear alpha pixels too when changing themes, so old glass rims cannot remain.
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 18, 18)
        if self.engine.theme == "glass":
            self.paint_glass_backdrop(painter, path)
        else:
            painter.fillPath(path, QColor(self.engine.palette["bg"]))

    def paint_glass_backdrop(self, painter, outline):
        width, height = self.width(), self.height()
        if not self.glass_frame.isNull():
            painter.save()
            painter.setClipPath(outline)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(QRectF(self.rect()), self.glass_frame)
            painter.restore()
        tint = self.glass_alpha(45, 145) if self.backdrop_available else self.glass_alpha(35, 105)
        painter.fillPath(outline, QColor(18, 19, 22, tint))

        rim = QLinearGradient(0, 0, width, height)
        rim.setColorAt(0, QColor(250, 253, 255, 220))
        rim.setColorAt(0.48, QColor(209, 217, 228, 87))
        rim.setColorAt(1, QColor(235, 240, 248, 170))
        edge = QPainterPath()
        edge.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 17, 17)
        painter.strokePath(edge, QPen(rim, 1.5))

    def repaint_surfaces(self):
        for surface in self.findChildren(Surface):
            surface.update()

    def refresh_glass_frame(self):
        if self.glass_moving:
            return
        active = (
            self.engine.theme == "glass"
            and QApplication.platformName() == "windows"
            and self.isVisible()
            and not self.isMinimized()
        )
        if active:
            frame = sample_desktop(int(self.winId()))
            changed = frame != self.glass_frame
            self.glass_still_frames = 0 if changed else min(3, self.glass_still_frames + 1)
            interval = 220 if self.glass_still_frames >= 3 else 110
            if self.glass_refresh.interval() != interval:
                self.glass_refresh.setInterval(interval)
            if not self.glass_refresh.isActive():
                self.glass_refresh.start()
            if not changed:
                return
            self.glass_frame = frame
        else:
            self.glass_refresh.stop()
            self.glass_still_frames = 0
            self.glass_frame = QImage()
        self.backdrop_available = not self.glass_frame.isNull()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_glass_frame()

    def hideEvent(self, event):
        self.glass_refresh.stop()
        self.glass_frame = QImage()
        self.backdrop_available = False
        super().hideEvent(event)

    def update_window_mask(self):
        if self.engine.theme != "glass":
            outline = QPainterPath()
            outline.addRoundedRect(QRectF(self.rect()), 18, 18)
            self.setMask(QRegion(outline.toFillPolygon().toPolygon()))

    def resizeEvent(self, event):
        if not hasattr(self, "engine"):
            super().resizeEvent(event)
            return
        if hasattr(self, "panels"):
            self.panels.setDirection(
                QBoxLayout.Direction.TopToBottom
                if self.width() < 900
                else QBoxLayout.Direction.LeftToRight
            )
        self.update_window_mask()
        self.repaint_surfaces()
        super().resizeEvent(event)

    def toggle_maximize(self):
        if self.expanded or self.isMaximized() or self.isFullScreen():
            self.showNormal()
            if self.restore_geometry is not None:
                self.setGeometry(self.restore_geometry)
            self.expanded = False
        else:
            self.restore_geometry = self.geometry()
            self.showNormal()
            self.setGeometry(self.screen().availableGeometry())
            self.expanded = True

    def resize_edges(self, position):
        edges = Qt.Edge(0)
        if position.x() < 8:
            edges |= Qt.Edge.LeftEdge
        if position.x() > self.width() - 8:
            edges |= Qt.Edge.RightEdge
        if position.y() < 8:
            edges |= Qt.Edge.TopEdge
        if position.y() > self.height() - 8:
            edges |= Qt.Edge.BottomEdge
        return edges

    def mousePressEvent(self, event):
        edges = self.resize_edges(event.position())
        if event.button() == Qt.MouseButton.LeftButton and edges and self.windowHandle():
            self.windowHandle().startSystemResize(edges)
        else:
            super().mousePressEvent(event)

    def toggle_page(self):
        self.page = "settings" if self.page == "home" else "home"
        self.build()

    def change_arabic_dialect(self, index):
        self.engine.preferences["arabic_dialect"] = ("msa", "jo", "eg", "gulf")[index]
        self.engine.persist()
        self.engine.render_status()
        self.build()

    def change_language(self, mode):
        self.engine.change_language(mode)
        self.build()

    def change_theme(self, mode):
        self.engine.change_theme(mode)
        self.build()

    def language_menu(self):
        if hasattr(self, "language_popup"):
            self.language_popup.deleteLater()
        menu = GlassMenu(self)
        self.language_popup = menu
        menu.setLayoutDirection(self.layoutDirection())
        for mode, key in LANGUAGES.items():
            action = menu.addAction(self.engine.t("system") if mode == "auto" else key)
            action.setCheckable(True)
            action.setChecked(self.engine.preferences["language"] == mode)
            action.triggered.connect(lambda checked, m=mode: self.change_language(m))
        anchor = self.language_button.mapToGlobal(QPoint(0, self.language_button.height() + 6))
        size = menu.sizeHint()
        if self.layoutDirection() == Qt.LayoutDirection.RightToLeft:
            anchor.setX(anchor.x() + self.language_button.width() - size.width())
        area = self.language_button.screen().availableGeometry()
        anchor.setX(max(area.left(), min(anchor.x(), area.right() - size.width() + 1)))
        anchor.setY(max(area.top(), min(anchor.y(), area.bottom() - size.height() + 1)))
        menu.popup(anchor)

    def choose_camera(self, index):
        if 0 <= index < len(self.engine.devices):
            self.engine.choose_device(self.engine.devices[index])

    def change_limit(self, key, value):
        e = self.engine
        previous = (e.low.get(), e.high.get())
        if key == "minimum":
            e.low.set(min(value, e.high.get() - 1))
            self.low_spin.blockSignals(True)
            self.low_spin.setValue(e.low.get())
            self.low_spin.blockSignals(False)
        else:
            e.high.set(max(value, e.low.get() + 1))
            self.high_spin.blockSignals(True)
            self.high_spin.setValue(e.high.get())
            self.high_spin.blockSignals(False)
        if not e.persist():
            e.low.set(previous[0])
            e.high.set(previous[1])
            e.preferences.update(low=previous[0], high=previous[1])
            self.build()
            return
        self.curve.update()

    def change_curve(self, index):
        key = list(CURVES)[index]
        previous = self.engine.preferences["brightness_curve"]
        self.engine.preferences["brightness_curve"] = key
        if not self.engine.persist():
            self.engine.preferences["brightness_curve"] = previous
            self.build()
            return
        if self.engine.controller:
            self.engine.controller.image_curve = key
        self.curve.update()

    def interval_change(self, var, value):
        var.set(value)
        self.engine.interval_changed()

    def startup_change(self, value):
        self.engine.startup_choice.set(value)
        self.engine.toggle_startup()

    def protection_change(self, value):
        self.engine.preferences["protect_dim"] = value
        self.engine.persist()

    def restore_change(self, value):
        self.engine.restore.set(value)
        self.engine.persist()

    def manual(self):
        self.engine.manual_value.set(self.manual_slider.value())
        self.engine.apply_manual()

    def toggle_preview(self, value):
        self.engine.preview_enabled = value
        self.preview.setVisible(value)
        if not value:
            self.preview.clear()
            self.preview.setProperty("source", None)
            if self.engine.last_meter:
                self.engine.last_meter.pop("preview", None)

    def check_now(self):
        e = self.engine
        if e.pause_reasons or e.busy or not e.selected_device():
            return
        if e.running:
            if e.timer is not None:
                e.root.after_cancel(e.timer)
            e.timer = None
            e.tick()
        else:
            e.cancel.clear()
            index = e.selected_device()["index"]

            def done(result):
                m, current = result
                e.performance.capture(m)
                e.display_value.set(str(current))
                e.last_meter = dict(
                    level=m["level"],
                    quality=m["confidence"],
                    target=e.target_for_level(m["level"]),
                    current=current,
                    exposure=m.get("exposure"),
                    exposure_corrected=m.get("exposure_corrected"),
                    preview=m.get("preview") if e.preview_enabled else None,
                )

                e.update_meter()

            from .brightness import brightness

            e.work(
                lambda: (
                    sample(
                        index,
                        e.cancel,
                        preview=e.preview_enabled,
                        region=e.preferences["meter_region"],
                        **({"protection": True} if e.preferences.get("spatial_protection") else {}),
                    ),
                    brightness(),
                ),
                done,
                "measure",
            )

    def update_tray_menu(self):
        if hasattr(self, "tray_menu"):
            self.tray_menu.deleteLater()
        menu = GlassMenu(self)
        self.tray_menu = menu
        for key, callback in (
            ("show", self.restore_window),
            ("stop", self.engine.stop),
            ("exit", self.exit_app),
        ):
            action = menu.addAction(self.engine.t(key))
            action.triggered.connect(callback)
        action = menu.addAction(self.tr("Quick controls", "التحكم السريع"))
        action.triggered.connect(self.quick_panel)
        menu.addSeparator()
        pause_actions = []
        for minutes in (15, 30, 60):
            action = menu.addAction(
                self.tr("Pause for {minutes} minutes", "إيقاف مؤقت لمدة {minutes} دقيقة").format(
                    minutes=minutes
                )
            )
            action.triggered.connect(lambda checked=False, m=minutes: self.engine.pause_for(m))
            pause_actions.append(action)
        action = menu.addAction(self.tr("Resume now", "استئناف الآن"))
        action.triggered.connect(self.engine.resume_now)
        resume_action = action

        def refresh_pause_actions():
            for item in pause_actions:
                item.setEnabled(self.engine.running or "timed" in self.engine.pause_reasons)
            resume_action.setEnabled("timed" in self.engine.pause_reasons)

        menu.aboutToShow.connect(refresh_pause_actions)
        refresh_pause_actions()
        self.tray.setContextMenu(menu)
        self.tray.setToolTip(self.engine.t("app"))

    def restore_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.tray.hide()

    def tray_activate(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.quick_panel()
        elif reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            if hasattr(self, "quick_window"):
                self.quick_window.reject()
            self.restore_window()

    def hide_to_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            QMessageBox.information(self, self.engine.t("app"), self.engine.t("tray_missing"))
            return
        self.tray.show()
        self.hide()

    def changeEvent(self, event):
        if self.isMinimized() and self.engine.preferences["minimize_tray"]:
            self.hide_to_tray()
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "glass_refresh"):
            self.refresh_glass_frame()

    def choose_display(self, index):
        if not 0 <= index < len(self.engine.displays):
            return
        try:
            self.engine.select_display(self.engine.displays[index]["id"])
            self.build()
        except ValueError as error:
            self.message_error(error)

    def shortcut_toggle(self):
        if self.engine.running or self.engine.resume_pending:
            self.engine.stop()
        elif not self.engine.busy and not self.engine.pause_reasons:
            self.engine.start()

    def shortcuts_change(self, value):
        self.option_change("shortcuts_enabled", value)
        self.configure_shortcuts()

    def configure_shortcuts(self):
        desired = self.engine.preferences["shortcuts_enabled"]
        if (desired and len(self.shortcut_keys) == 2) or (not desired and not self.shortcut_keys):
            return
        try:
            user = ctypes.windll.user32
            user.RegisterHotKey.argtypes = [
                ctypes.c_void_p,
                ctypes.c_int,
                ctypes.c_uint,
                ctypes.c_uint,
            ]
            user.RegisterHotKey.restype = ctypes.c_int
            user.UnregisterHotKey.argtypes = [ctypes.c_void_p, ctypes.c_int]
            for key in self.shortcut_keys:
                user.UnregisterHotKey(ctypes.c_void_p(int(self.winId())), key)
            self.shortcut_keys = []
            if not self.engine.preferences["shortcuts_enabled"]:
                return
            for key, vk in ((0xAB01, 0x42), (0xAB02, 0x4F)):
                if not user.RegisterHotKey(ctypes.c_void_p(int(self.winId())), key, 0x4003, vk):
                    for active in self.shortcut_keys:
                        user.UnregisterHotKey(ctypes.c_void_p(int(self.winId())), active)
                    self.shortcut_keys = []
                    self.shortcut_status = self.tr(
                        "Shortcut already used by another app.", "الاختصار مستخدم في تطبيق آخر."
                    )
                    self.engine.preferences["shortcuts_enabled"] = False
                    self.engine.persist()
                    QMessageBox.information(
                        self,
                        self.tr("Keyboard shortcuts", "اختصارات لوحة المفاتيح"),
                        self.shortcut_status,
                    )
                    return
                self.shortcut_keys.append(key)
        except (AttributeError, OSError):
            self.shortcut_keys = []

    def nativeEvent(self, event_type, message):
        from ctypes import wintypes

        try:
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0231 and hasattr(self, "glass_refresh"):  # WM_ENTERSIZEMOVE
                self.glass_moving = True
                self.glass_refresh.stop()
            elif msg.message == 0x0232 and hasattr(self, "glass_refresh"):  # WM_EXITSIZEMOVE
                self.glass_moving = False
                QTimer.singleShot(0, self.refresh_glass_frame)
            if msg.message == 0x312:
                if msg.wParam == 0xAB01:
                    self.shortcut_toggle()
                elif msg.wParam == 0xAB02:
                    self.restore_window()
            if msg.message == 0x2B1 and msg.wParam in (7, 8):
                self.engine.session_pause("lock", msg.wParam == 7)
            elif msg.message == 0x218:
                if msg.wParam == 4:
                    self.engine.session_pause("sleep", True)
                elif msg.wParam in (6, 7, 18):
                    self.engine.session_pause("sleep", False)
        except (TypeError, ValueError):
            pass
        return super().nativeEvent(event_type, message)

    def exit_app(self):
        if not self.closing:
            self.closing = True
            self.engine.exit_running_intent = self.engine.running or self.engine.resume_pending
            self.engine.resume_pending = False
            for key in self.shortcut_keys:
                ctypes.windll.user32.UnregisterHotKey(ctypes.c_void_p(int(self.winId())), key)
            self.shortcut_keys = []
            if self.session_registered:
                api = ctypes.windll.wtsapi32.WTSUnRegisterSessionNotification
                api.argtypes = [ctypes.c_void_p]
                api(ctypes.c_void_p(int(self.winId())))
                self.session_registered = False
            self.setEnabled(False)
            if self.glass_save.isActive():
                self.glass_save.stop()
                self.engine.persist()
            self.engine.close()

    def closeEvent(self, event):
        event.ignore()
        if self.engine.preferences["close_tray"] and not self.closing:
            self.hide_to_tray()
        else:
            self.exit_app()


def run_desktop(root):
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    window = Window(root, root._brightness_backend)
    window.show()
    # Keep the bounded dispatcher needed by this Windows runtime, but wake on
    # input/timers instead of imposing a fixed 35 ms frame delay.
    waiter = None
    if sys.platform == "win32":
        waiter = ctypes.WinDLL("user32").MsgWaitForMultipleObjectsEx
        waiter.argtypes = [
            ctypes.c_uint,
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.c_uint,
        ]
        waiter.restype = ctypes.c_uint
    while root.winfo_exists():
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 4)
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        if waiter:
            # QS_ALLINPUT / MWMO_INPUTAVAILABLE: native messages wake immediately.
            waiter(0, None, 4 if window.isVisible() else 30, 0x04FF, 0x0004)
        else:
            time.sleep(0.004 if window.isVisible() else 0.03)
    window.pump.stop()
    window.tray.hide()
    window.hide()
