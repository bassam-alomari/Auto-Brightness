"""Explicit calibration, curve comparison, compatibility and resource tools."""

import copy
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QPainterPath
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QPushButton,
    QLabel,
    QPlainTextEdit,
    QWidget,
    QMessageBox,
)
from .adaptive import image_target
from .comfort import target
from .tuning import calibrated_points, app_names


class ToolDialog(QDialog):
    def __init__(self, window, title):
        super().__init__(window)
        self.window = window
        self.engine = window.engine
        self.setWindowTitle(window.tr(*title))
        self.setLayoutDirection(window.layoutDirection())
        self.setStyleSheet(
            "QDialog {background:#20242b;} QLabel,QCheckBox {color:#f5f5f7; background:transparent; font-size:14px;} QPushButton {padding:10px; color:white; background:#19364d; border-radius:12px;} QPlainTextEdit {color:white; background:#19364d;}"
        )
        self.resize(590, 580)
        self.box = QVBoxLayout(self)

    def text(self, en, ar):
        label = QLabel(self.window.tr(en, ar))
        label.setWordWrap(True)
        label.setAlignment(
            Qt.AlignmentFlag.AlignAbsolute
            | (
                Qt.AlignmentFlag.AlignRight
                if self.engine.language == "ar"
                else Qt.AlignmentFlag.AlignLeft
            )
        )
        self.box.addWidget(label)
        return label

    def button(self, en, ar, callback):
        button = QPushButton(self.window.tr(en, ar))
        button.clicked.connect(callback)
        self.box.addWidget(button)
        return button

    def save_candidate(self, candidate):
        try:
            self.engine.apply_preferences(candidate)
        except ValueError:
            QMessageBox.information(
                self,
                self.windowTitle(),
                self.window.tr(
                    "Stop automatic mode and wait for current work; check folder permissions if saving fails.",
                    "أوقف الوضع التلقائي وانتظر انتهاء العملية الحالية. تحقق من أذونات المجلد إذا تعذّر الحفظ.",
                ),
            )
            return False
        self.accept()
        self.window.build()
        return True


class ComparePlot(QWidget):
    def __init__(self, dialog):
        super().__init__()
        self.dialog = dialog
        self.setMinimumHeight(160)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#142333"))
        end = self.dialog.domain()
        for proposed, color in ((False, "#e3bf65"), (True, "#68b9ff")):
            path = QPainterPath()
            for i in range(256):
                level = i / 255 * end
                value = self.dialog.mapped(level, proposed)
                x, y = (
                    10 + (self.width() - 20) * i / 255,
                    self.height() - 10 - (self.height() - 20) * value / 100,
                )
                path.moveTo(x, y) if i == 0 else path.lineTo(x, y)
            p.setPen(QPen(QColor(color), 2))
            p.drawPath(path)


class CompareDialog(ToolDialog):
    def __init__(self, window, proposed=None):
        super().__init__(window, ("Compare curves", "مقارنة المنحنيات"))
        from .qt_ui import GlassSlider

        self.original = copy.deepcopy(self.engine.preferences)
        self.engine.refresh_power()
        self.power_mode = self.engine.power_mode
        from .experience import effective_curve

        active = effective_curve(self.original, self.power_mode)
        self.original.update(
            brightness_curve=active["curve"], custom_points=copy.deepcopy(active["points"])
        )
        self.candidate = copy.deepcopy(self.original)
        self.text(
            "Current: yellow · Proposed: blue. Simulation only; no brightness or camera changes.",
            "الحالي: أصفر · المقترح: أزرق. محاكاة فقط؛ لا تتغير إضاءة الشاشة ولا تُشغّل الكاميرا.",
        )
        if proposed is not None:
            self.candidate.update(custom_points=copy.deepcopy(proposed), brightness_curve="custom")
        else:
            from .adaptive import CURVES

            self.keys = tuple(CURVES)
            self.choice = window.combo(
                [window.tr(v[0], v[1]) for v in CURVES.values()],
                self.keys.index(self.original["brightness_curve"]),
                self.choose,
            )
            self.box.addWidget(self.choice)
        if self.original["separate_power_curves"]:
            self.text(
                "Comparison/saving applies to the power source selected when opened: "
                + self.power_mode,
                "تنطبق المقارنة والحفظ على مصدر الطاقة عند فتح النافذة: "
                + ("الشاحن" if self.power_mode == "ac" else "البطارية"),
            )
        self.plot = ComparePlot(self)
        self.box.addWidget(self.plot)
        self.reading = GlassSlider(Qt.Orientation.Horizontal)
        self.reading.setRange(0, 255)
        self.reading.setValue(20)
        self.box.addWidget(self.reading)
        self.values = self.text("", "")
        self.reading.valueChanged.connect(self.refresh)
        self.text(
            "Both targets respect your configured comfort limits; automatic stability rules apply separately.",
            "يراعي الهدفان حدود السطوع المريح المحددة؛ وتُطبَّق قواعد الثبات بشكل منفصل عند التشغيل.",
        )
        self.button(
            "Save proposed curve",
            "حفظ المنحنى المقترح",
            self.save_comparison,
        )
        self.button("Cancel", "إلغاء", self.reject)
        self.refresh()

    def save_comparison(self):
        if not self.engine.preferences["separate_power_curves"]:
            return self.save_candidate(self.candidate)
        candidate = copy.deepcopy(self.engine.preferences)
        candidate["power_curves"][self.power_mode] = {
            "curve": self.candidate["brightness_curve"],
            "points": copy.deepcopy(self.candidate["custom_points"]),
        }
        return self.save_candidate(candidate)

    def choose(self, index):
        self.candidate["brightness_curve"] = self.keys[index]
        self.refresh()

    def mapped(self, level, proposed):
        pref = self.candidate if proposed else self.original
        low, high = pref["low"], pref["high"]
        return (
            target(level, low, high, pref["custom_points"])
            if pref["brightness_curve"] == "custom"
            else image_target(level, low, high, pref["brightness_curve"])
        )

    def domain(self):
        from .adaptive import CURVES

        return max(
            40,
            self.candidate["custom_points"][-1][0]
            if self.candidate["brightness_curve"] == "custom"
            else CURVES[self.candidate["brightness_curve"]][2][-1][0],
            self.original["custom_points"][-1][0]
            if self.original["brightness_curve"] == "custom"
            else 40,
        )

    def refresh(self):
        level = self.reading.value()
        self.values.setText(
            self.window.tr(
                "Image: {level}/255 · Current: {old}% · Proposed: {new}%",
                "قراءة الصورة: {level}/255 · الحالي: {old}% · المقترح: {new}%",
            ).format(level=level, old=self.mapped(level, False), new=self.mapped(level, True))
        )
        self.plot.update()


class CalibrationDialog(ToolDialog):
    stages = (("Dim", "خافتة"), ("Medium", "متوسطة"), ("Bright", "قوية"))
    title = ("Guided calibration", "المعايرة الموجّهة")

    def __init__(self, window):
        super().__init__(window, self.title)
        from .qt_ui import NoWheelSpinBox

        self.rows = []
        self.reading = None
        self.text(
            "Work through the lighting levels shown below. Capture each reading and choose a comfortable brightness. This tool does not adjust the screen; use Windows brightness to find your preference. Keep camera position and metering options unchanged.",
            "اتبع مستويات الإضاءة الظاهرة أدناه. التقط كل قراءة واختر السطوع المريح. لا تغيّر هذه الأداة سطوع الشاشة؛ استخدم سطوع ويندوز لتحديد تفضيلك. حافظ على موضع الكاميرا وخيارات القياس نفسها.",
        )
        self.step = self.text("", "")
        self.input = NoWheelSpinBox()
        self.input.setRange(0, 100)
        self.input.setSuffix("%")
        self.input.setValue(30)
        self.input.setAlignment(
            Qt.AlignmentFlag.AlignAbsolute
            | (
                Qt.AlignmentFlag.AlignRight
                if self.engine.language == "ar"
                else Qt.AlignmentFlag.AlignLeft
            )
        )
        self.box.addWidget(self.input)
        self.capture_button = self.button(
            "Capture this lighting", "التقاط قراءة هذه الإضاءة", self.capture
        )
        self.add_button = self.button(
            "Keep reading and continue", "اعتماد القراءة والمتابعة", self.keep
        )
        self.feedback = self.text("", "")
        self.button("Cancel", "إلغاء", self.reject)
        self.refresh()

    def refresh(self):
        self.step.setText(
            self.window.tr("Step {n}/{total}: {name}", "الخطوة {n}/{total}: إضاءة {name}").format(
                n=len(self.rows) + 1,
                total=len(self.stages),
                name=self.window.tr(*self.stages[len(self.rows)]),
            )
        )
        self.add_button.setEnabled(self.reading is not None)

    def capture(self):
        from .camera import sample

        e = self.engine
        if e.busy or e.running or e.resume_pending or e.pause_reasons or not e.selected_device():
            self.feedback.setText(
                self.window.tr(
                    "Stop automatic mode, wait for current work and select a camera.",
                    "أوقف الوضع التلقائي وانتظر انتهاء العملية واختر كاميرا.",
                )
            )
            return
        self.reading = None
        self.refresh()
        self.capture_button.setEnabled(False)
        e.cancel.clear()
        region = e.preferences["meter_region"][:]
        protection = e.preferences["spatial_protection"]
        feedback_check = getattr(self, "checking_reflection", False)

        def done(reading):
            self.checking_reflection = False
            if not self.isVisible():
                return
            self.capture_button.setEnabled(True)
            if reading is None:
                self.feedback.setText(
                    self.window.tr(
                        "Camera check failed. Close camera apps, check Windows permissions and retry.",
                        "تعذّرت قراءة الكاميرا. أغلق تطبيقات التصوير وتحقق من أذونات ويندوز ثم أعد المحاولة.",
                    )
                )
                return
            e.performance.capture(reading)
            if reading.get("confidence", 0) < 0.35:
                self.feedback.setText(
                    self.window.tr(
                        "Reading unstable; hold still and try again.",
                        "القراءة غير مستقرة؛ ثبّت الكاميرا وأعد المحاولة.",
                    )
                )
                return
            if feedback_check:
                self.record_reflection_reading(reading["level"])
                return
            self.reading = reading["level"]
            self.feedback.setText(
                self.window.tr("Image reading: {level}/255", "قراءة الصورة: {level}/255").format(
                    level=round(self.reading, 1)
                )
            )
            self.refresh()

        device = e.selected_device()

        def capture_reading():
            try:
                return sample(
                    device["index"],
                    e.cancel,
                    region=region,
                    protection=protection,
                    expected_identity=device["id"],
                )
            except Exception:
                return None

        e.work(capture_reading, done, "calibration")

    def reject(self):
        if self.engine.busy and self.engine.operation == "calibration":
            self.engine.cancel.set()
            return
        super().reject()

    def keep(self):
        if self.reading is None:
            return
        proposed = self.rows + [[self.reading, self.input.value()]]
        if not 12 < self.reading < 254 or (
            self.rows
            and (self.reading - self.rows[-1][0] < 1 or self.input.value() < self.rows[-1][1])
        ):
            self.feedback.setText(
                self.window.tr(
                    "Use a higher light reading and nondecreasing brightness; readings must be between 12 and 254.",
                    "زد إضاءة الغرفة واختر سطوعًا لا يقل عن السابق؛ يجب أن تكون القراءة بين 12 و254.",
                )
            )
            return
        self.rows = proposed
        self.reading = None
        if len(self.rows) == len(self.stages):
            points = calibrated_points(self.rows)
            self.comparison = CompareDialog(self.window, points)
            self.comparison.open()
            self.accept()
            return
        self.input.setValue(min(100, self.input.value() + 25))
        self.feedback.setText("")
        self.refresh()


class QuickCalibrationDialog(CalibrationDialog):
    stages = (("Dim", "خافتة"), ("Normal", "عادية"))
    title = ("Quick calibration", "معايرة سريعة")

    def __init__(self, window):
        super().__init__(window)
        self.reflection_reference = None
        self.checking_reflection = False
        self.text(
            "Optional: keep room lighting and screen brightness fixed. Take a reflection reading over a dark page, then repeat over a white page.",
            "اختياري: ثبّت إضاءة الغرفة وسطوع الشاشة. خذ قراءة انعكاس مع صفحة داكنة، ثم كرّرها مع صفحة بيضاء.",
        )
        self.button("Take reflection reading", "التقاط قراءة الانعكاس", self.check_reflection)

    def check_reflection(self):
        if self.engine.busy:
            return
        self.checking_reflection = True
        self.capture()
        self.checking_reflection = False

    def record_reflection_reading(self, level):
        if self.reflection_reference is None:
            self.reflection_reference = level
            message = self.window.tr(
                "Dark page recorded. Show a white page and repeat.",
                "تم تسجيل الصفحة الداكنة. اعرض صفحة بيضاء وأعد القراءة.",
            )
        else:
            difference = abs(level - self.reflection_reference)
            self.reflection_reference = None
            if difference >= 3:
                message = self.window.tr(
                    "Screen content shifted the reading by {delta}. Try changing the camera angle or metering region before saving.",
                    "غيّر محتوى الشاشة القراءة بمقدار {delta}. جرّب تغيير زاوية الكاميرا أو منطقة القياس قبل الحفظ.",
                ).format(delta=round(difference, 1))
            else:
                message = self.window.tr("The two readings were close.", "القراءتان متقاربتان.")
        self.feedback.setText(message)


class TuningDialog(ToolDialog):
    def __init__(self, window):
        super().__init__(window, ("Measurement and response", "القياس والاستجابة"))
        from .qt_ui import ToggleSwitch

        self.flags = {}
        for key, en, ar in [
            (
                "directional_response",
                "Brighten quickly (1s), dim slowly (8s)",
                "رفع السطوع سريعًا (ثانية) وخفضه ببطء (8 ثوانٍ)",
            ),
            (
                "spatial_protection",
                "Ignore centre and isolated extreme light patches",
                "تجاهل وسط الصورة وبقع الضوء المتطرفة المنفردة",
            ),
            (
                "pause_apps_enabled",
                "Pause while a listed app is in the foreground",
                "إيقاف مؤقت عندما يكون أحد التطبيقات التالية في المقدمة",
            ),
        ]:
            check = ToggleSwitch(window.tr(en, ar))
            check.setChecked(self.engine.preferences[key])
            self.flags[key] = check
            self.box.addWidget(check)
        self.text(
            "Spatial protection is a heuristic, not face recognition. It can also exclude real room light. Use the metering-region preview: darkened areas are ignored. Recalibrate if you change this option.",
            "الحماية المكانية تقدير تقريبي وليست تعرّفًا على الوجوه، وقد تستبعد ضوءًا حقيقيًا. استخدم معاينة منطقة القياس؛ المناطق المعتمة مستبعدة. أعد المعايرة عند تغيير الخيار.",
        )
        self.text(
            "Executable names only, one per line, e.g. vlc.exe. No window titles or app-use history are stored. Unknown foreground apps keep the current pause until a known foreground can be checked.",
            "أسماء ملفات التشغيل فقط، كل اسم في سطر، مثل vlc.exe. لا تُحفظ عناوين النوافذ أو سجلات استخدام التطبيقات. عند تعذّر تحديد التطبيق الأمامي يستمر الإيقاف الحالي حتى تنجح القراءة.",
        )
        self.apps = QPlainTextEdit("\n".join(self.engine.preferences["pause_apps"]))
        self.apps.setMaximumHeight(120)
        self.box.addWidget(self.apps)
        self.button("Save", "حفظ", self.save)
        self.button("Cancel", "إلغاء", self.reject)

    def save(self):
        names = [line.strip() for line in self.apps.toPlainText().splitlines() if line.strip()]
        clean = app_names(names)
        if len(clean) != len(set(v.lower() for v in names)):
            QMessageBox.information(
                self,
                self.windowTitle(),
                self.window.tr(
                    "Enter up to 30 executable basenames ending in .exe, without paths.",
                    "أدخل حتى 30 اسم ملف تشغيل ينتهي بـ .exe دون مسارات.",
                ),
            )
            return
        candidate = copy.deepcopy(self.engine.preferences)
        candidate.update({key: check.isChecked() for key, check in self.flags.items()})
        candidate["pause_apps"] = clean
        self.save_candidate(candidate)


class PerformanceDialog(ToolDialog):
    def __init__(self, window):
        super().__init__(window, ("Resource usage", "استهلاك الموارد"))
        self.text(
            "Live CPU and memory cover the app process only. Camera CPU and active time are totals reported by completed camera captures, including calibration and checks; failed captures are not counted. CPU is per logical core (may exceed 100%). Values stay in memory.",
            "المعالج والذاكرة المباشران يخصان عملية التطبيق فقط. وقت المعالج وتشغيل الكاميرا مجموع القراءات المكتملة بما فيها المعايرة والفحص؛ لا تُحسب المحاولات الفاشلة. نسبة المعالج محسوبة لكل نواة منطقية وقد تتجاوز 100%. تبقى القيم في الذاكرة.",
        )
        self.values = self.text("", "")
        self.text(
            "For fewer captures, enable Adaptive sampling in Power saving and compare camera time during equal sessions. Camera work is capped to low-resolution frames; no preview PNG is encoded unless requested.",
            "لتقليل القراءات، فعّل الفحص المتكيف من توفير الطاقة وقارن وقت الكاميرا خلال فترتين متساويتين. يُستخدم تصوير منخفض الدقة، ولا تُنشأ صورة معاينة إلا عند طلبها.",
        )
        self.button("Close", "إغلاق", self.accept)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(2000)
        self.finished.connect(self.timer.stop)
        self.refresh()

    def refresh(self):
        row = self.engine.performance.snapshot()
        per_display = self.engine.performance.display_timings()
        names = {display["id"]: display["name"] for display in self.engine.displays}
        memory = "—" if row["memory"] is None else f"{row['memory']:.1f}"
        timings = {
            stage: "—" if value is None else f"{value:.2f}"
            for stage, value in row["timing_ms"].items()
        }
        first = row["first_change_ms"]
        self.values.setText(
            self.window.tr(
                "App CPU: {cpu}%\nApp memory: {memory} MiB\nCompleted captures: {captures}\nCamera active: {camera_seconds}s\nCamera CPU total: {camera_cpu}s\nSession: {uptime}s",
                "معالج التطبيق: {cpu}%\nذاكرة التطبيق: {memory} MiB\nالقراءات المكتملة: {captures}\nوقت تشغيل الكاميرا: {camera_seconds} ثانية\nوقت معالج الكاميرا: {camera_cpu} ثانية\nالجلسة: {uptime} ثانية",
            ).format(memory=memory, **{k: v for k, v in row.items() if k != "memory"})
            + "\n\n"
            + self.window.tr(
                "Recent median time (ms)\nCamera request: {camera}\nWait between camera readings: {pair_gap}\nDisplay read: {display_read}\nDecision: {decision}\nBrightness transition, including pacing: {display_ramp}\nDDC/CI read: {ddc_read}\nDDC/CI write: {ddc_write}\nStop completion: {stop}",
                "الزمن الوسيط للعمليات الأخيرة (مللي ثانية)\nطلب الكاميرا: {camera}\nالانتظار بين القراءتين: {pair_gap}\nقراءة سطوع الشاشة: {display_read}\nقرار السطوع: {decision}\nانتقال السطوع مع مهلة التدرّج: {display_ramp}\nقراءة DDC/CI: {ddc_read}\nكتابة DDC/CI: {ddc_write}\nاكتمال الإيقاف: {stop}",
            ).format(**timings)
            + "\n"
            + self.window.tr(
                "Start to first confirmed automatic change: {value} ms",
                "من التشغيل إلى أول تغيير تلقائي مؤكّد: {value} مللي ثانية",
            ).format(value="—" if first is None else f"{first:.2f}")
            + "".join(
                "\n"
                + names.get(identity, self.window.tr("External display", "شاشة خارجية"))
                + ": "
                + " · ".join(
                    self.window.tr(
                        "{operation}: {ms} ms, {timeouts} timeouts",
                        "{operation}: {ms} مللي ثانية، {timeouts} مهلات",
                    ).format(
                        operation=self.window.tr("Read", "قراءة")
                        if stage == "ddc_read"
                        else self.window.tr("Write", "كتابة"),
                        ms=milliseconds,
                        timeouts=timeouts,
                    )
                    for stage, (milliseconds, timeouts) in stages.items()
                )
                for identity, stages in per_display.items()
            )
        )


class CompatibilityDialog(ToolDialog):
    def __init__(self, window):
        super().__init__(window, ("Compatibility check", "فحص التوافق"))
        self.text(
            "Read-only check opens the selected camera and reads display brightness. The separate control test briefly changes brightness by 5 points and attempts to restore it. Stop automatic mode first. Keep this window open until work ends.",
            "يفتح الفحص الأول الكاميرا المحددة ويقرأ سطوع الشاشة دون تغييره. اختبار التحكم المنفصل يغيّر السطوع مؤقتًا بمقدار 5 درجات ثم يحاول استعادته. أوقف الوضع التلقائي أولًا واترك النافذة مفتوحة حتى انتهاء الفحص.",
        )
        self.results = self.text("", "")
        self.button(
            "Check camera and brightness reading",
            "فحص الكاميرا وقراءة السطوع",
            lambda: self.run(False),
        )
        self.button(
            "Test display control and restore",
            "اختبار التحكم بالشاشة والاستعادة",
            lambda: self.run(True),
        )
        self.button("Close", "إغلاق", self.reject)

    def run(self, control):
        from .camera import sample
        from .brightness import brightness, verify_control

        e = self.engine
        if e.running or e.busy or e.resume_pending or e.pause_reasons:
            self.results.setText(
                self.window.tr(
                    "Stop automatic mode and wait for current work.",
                    "أوقف الوضع التلقائي وانتظر انتهاء العملية الحالية.",
                )
            )
            return
        self.results.setText(self.window.tr("Checking…", "جارٍ الفحص…"))
        e.cancel.clear()
        device = e.selected_device()

        def work():
            if control:
                try:
                    verify_control()
                    return [("control", True)]
                except Exception as error:
                    return [("restore" if "restor" in str(error).lower() else "control", False)]
            results = []
            try:
                brightness()
                results.append(("read", True))
            except Exception:
                results.append(("read", False))
            if device:
                try:
                    reading = sample(
                        device["index"],
                        e.cancel,
                        region=e.preferences["meter_region"],
                        protection=e.preferences["spatial_protection"],
                    )
                    e.performance.capture(reading)
                    results.append(("camera", True))
                except Exception:
                    results.append(("camera", False))
            else:
                results.append(("camera", False))
            return results

        def done(results):
            lines = []
            labels = {
                "camera": ("Camera", "الكاميرا"),
                "read": ("Brightness reading", "قراءة السطوع"),
                "control": ("Display control and restoration", "التحكم بالشاشة والاستعادة"),
                "restore": (
                    "Restoration failed: restore brightness manually now",
                    "فشلت الاستعادة: أعد السطوع يدويًا الآن",
                ),
            }
            for key, ok in results:
                lines.append(
                    self.window.tr(*labels[key])
                    + ": "
                    + self.window.tr("Passed" if ok else "Failed", "ناجح" if ok else "غير ناجح")
                )
                if not ok:
                    lines.append(
                        self.window.tr(
                            "For camera failures, close camera apps, select the camera and check Windows permissions. For display failures, update the driver; external displays need DDC/CI enabled.",
                            "عند فشل الكاميرا، أغلق تطبيقات التصوير وحدد الكاميرا وتحقق من أذونات ويندوز. عند فشل الشاشة، حدّث برنامج التشغيل؛ وتحتاج الشاشة الخارجية إلى تفعيل DDC/CI.",
                        )
                    )
            self.results.setText("\n".join(lines))

        e.work(work, done, "compatibility")

    def reject(self):
        if self.engine.busy and self.engine.operation == "compatibility":
            return  # Allow the independent control worker to restore brightness first.
        super().reject()


class AmbientSensorDialog(ToolDialog):
    def __init__(self, window):
        super().__init__(window, ("Windows light sensor", "حساس إضاءة ويندوز"))
        self.text(
            "Controls the built-in display while this tool is open. Stop camera mode and Windows automatic brightness first.",
            "يتحكم بالشاشة الداخلية ما دامت هذه الأداة مفتوحة. أوقف وضع الكاميرا والسطوع التلقائي في ويندوز أولًا.",
        )
        self.feedback = self.text("", "")
        self.check = self.button("Check sensor", "فحص الحساس", self.probe)
        self.start = self.button("Start sensor control", "تشغيل التحكم بالحساس", self.enable)
        self.start.setEnabled(False)
        self.button("Stop sensor control", "إيقاف التحكم بالحساس", self.disable)
        self.expected = None
        self.timer = QTimer(self)
        self.timer.setInterval(10000)
        self.timer.timeout.connect(self.refresh_sensor)
        self.finished.connect(self.disable)
        self.request = None

    def probe(self):
        self.disable()
        self.read_sensor(apply=False)

    def enable(self):
        if self.engine.busy:
            return
        self.expected = None
        self.timer.start()
        self.refresh_sensor()

    def disable(self):
        self.timer.stop()
        if self.request is not None:
            self.request.set()

    def refresh_sensor(self):
        self.read_sensor(apply=True)

    def read_sensor(self, apply):
        from threading import Event
        from .ambient_sensor import lux_target, read_lux
        from .brightness import brightness

        e = self.engine
        if e.running or e.resume_pending or e.pause_reasons or e.trial_original is not None:
            self.disable()
            self.feedback.setText(
                self.window.tr(
                    "Stop other brightness control first.", "أوقف التحكم الآخر بالسطوع أولًا."
                )
            )
            return
        if e.busy:
            return
        request = self.request = Event()
        expected = self.expected

        def read():
            try:
                lux = read_lux()
                if not apply or request.is_set() or e.pause_reasons:
                    return lux, None, False
                current = brightness(display="internal")
                if expected is not None and current != expected:
                    return lux, current, True
                target = lux_target(lux)
                if abs(target - current) >= 3 and not request.is_set() and not e.pause_reasons:
                    current = brightness(target, display="internal")
                    if current != target:
                        return lux, current, True
                return lux, current, False
            except (RuntimeError, OSError, ValueError, TimeoutError):
                return None

        def done(result):
            if request.is_set() or not self.isVisible():
                return
            if result is None:
                self.disable()
                self.start.setEnabled(False)
                self.feedback.setText(
                    self.window.tr("Sensor or display unavailable.", "الحساس أو الشاشة غير متاحين.")
                )
                return
            lux, self.expected, changed = result
            self.feedback.setText(f"{lux:.1f} lux")
            self.start.setEnabled(True)
            if changed:
                self.disable()
                self.feedback.setText(
                    self.window.tr(
                        "Brightness changed externally or could not be verified. Sensor control stopped.",
                        "تغيّر السطوع خارجيًا أو تعذّر التحقق منه. توقف التحكم بالحساس.",
                    )
                )

        e.work(read, done, "ambient_sensor")


class BackupCameraDialog(ToolDialog):
    def __init__(self, window):
        super().__init__(window, ("Backup camera", "الكاميرا الاحتياطية"))
        self.text(
            "For external displays, use this camera if the main camera stops responding.",
            "للشاشات الخارجية، تُستخدم هذه الكاميرا إذا توقفت الكاميرا الرئيسية عن الاستجابة.",
        )
        devices = [
            device for device in self.engine.devices if device["id"] != self.engine.camera_id
        ]
        self.identities = ["", *(device["id"] for device in devices)]
        stored = self.engine.preferences["fallback_camera_id"]
        names = [window.tr("Keep brightness and retry", "ثبّت السطوع وأعد المحاولة")]
        names.extend(device["name"] for device in devices)
        if stored and stored not in self.identities:
            self.identities.append(stored)
            names.append(window.tr("Saved camera unavailable", "الكاميرا المحفوظة غير متاحة"))
        self.choice = window.combo(names, self.identities.index(stored), lambda _: None)
        self.box.addWidget(self.choice)
        self.feedback = self.text("", "")
        self.button("Save", "حفظ", self.save)

    def save(self):
        candidate = copy.deepcopy(self.engine.preferences)
        candidate["fallback_camera_id"] = self.identities[self.choice.currentIndex()]
        try:
            self.engine.apply_preferences(candidate)
        except ValueError as error:
            self.feedback.setText(str(error))
            return
        self.accept()


class DisplayCameraDialog(ToolDialog):
    def __init__(self, window):
        super().__init__(window, ("Camera per additional display", "كاميرا لكل شاشة إضافية"))
        self.sources = copy.deepcopy(self.engine.preferences["display_camera_sources"])
        self.choices = []
        devices = self.engine.devices
        for display in self.engine.displays:
            identity = display["id"]
            if identity == self.engine.preferences["display_target"]:
                continue
            self.text(display["name"], display["name"])
            ids = ["", *(device["id"] for device in devices)]
            names = [window.tr("Use the main light reading", "استخدم قراءة الإضاءة الرئيسية")]
            names.extend(device["name"] for device in devices)
            camera = self.sources.get(identity, "")
            if camera not in ids:
                ids.append(camera)
                names.append(window.tr("Saved camera unavailable", "الكاميرا المحفوظة غير متاحة"))
            choice = window.combo(names, ids.index(camera), lambda _: None)
            self.box.addWidget(choice)
            self.choices.append((identity, ids, choice))
        self.feedback = self.text("", "")
        self.button("Save", "حفظ", self.save)

    def save(self):
        for identity, ids, choice in self.choices:
            camera = ids[choice.currentIndex()]
            if camera:
                self.sources[identity] = camera
            else:
                self.sources.pop(identity, None)
        candidate = copy.deepcopy(self.engine.preferences)
        candidate["display_camera_sources"] = self.sources
        try:
            self.engine.apply_preferences(candidate)
        except ValueError as error:
            self.feedback.setText(str(error))
            return
        self.accept()


DISPLAY_CURVE_KEYS = (
    "low",
    "high",
    "brightness_curve",
    "custom_points",
    "power_profiles",
    "ac_limits",
    "battery_limits",
    "power_curves",
    "separate_power_curves",
)


class ResetDisplayDialog(ToolDialog):
    def __init__(self, window):
        super().__init__(window, ("Reset one display", "إعادة ضبط شاشة واحدة"))
        self.displays = list(self.engine.displays)
        self.choice = window.combo(
            [display["name"] for display in self.displays], 0, lambda _: None
        )
        self.box.addWidget(self.choice)
        self.feedback = self.text("", "")
        self.saved = None
        self.button(
            "Reset selected display limits and curves", "إعادة حدود ومنحنيات الشاشة", self.reset
        )
        self.undo = self.button("Undo this reset", "التراجع عن الضبط", self.restore)
        self.undo.setEnabled(False)

    def reset(self):
        from .settings import DEFAULTS

        index = self.choice.currentIndex()
        if not 0 <= index < len(self.displays):
            return
        identity = self.displays[index]["id"]
        candidate = copy.deepcopy(self.engine.preferences)
        primary = identity == candidate["display_target"]
        profile = candidate if primary else candidate["display_profiles"].setdefault(identity, {})
        saved = {key: copy.deepcopy(profile[key]) for key in DISPLAY_CURVE_KEYS if key in profile}
        profile.update({key: copy.deepcopy(DEFAULTS[key]) for key in DISPLAY_CURVE_KEYS})
        if self.apply(candidate):
            self.saved = identity, primary, saved
            self.undo.setEnabled(True)
            self.feedback.setText(
                self.window.tr("Display settings reset.", "تمت إعادة ضبط إعدادات الشاشة.")
            )

    def restore(self):
        if self.saved is None:
            return
        identity, primary, saved = self.saved
        candidate = copy.deepcopy(self.engine.preferences)
        if primary != (identity == candidate["display_target"]):
            self.feedback.setText(
                self.window.tr(
                    "Restore the previous display selection first.",
                    "أعد تحديد الشاشة السابقة أولًا.",
                )
            )
            return
        profile = candidate if primary else candidate["display_profiles"].setdefault(identity, {})
        for key in DISPLAY_CURVE_KEYS:
            profile.pop(key, None)
        profile.update(saved)
        if self.apply(candidate):
            self.saved = None
            self.undo.setEnabled(False)
            self.feedback.setText(self.window.tr("Reset undone.", "تم التراجع عن إعادة الضبط."))

    def apply(self, candidate):
        try:
            self.engine.apply_preferences(candidate)
            return True
        except ValueError as error:
            self.feedback.setText(str(error))
            return False


class FlickerCheckDialog(ToolDialog):
    def __init__(self, window):
        super().__init__(window, ("Camera stability under LED light", "ثبات الكاميرا مع إضاءة LED"))
        self.text(
            "Keep the camera, lamp and screen content steady. This check compares two camera sampling cadences without changing brightness.",
            "ثبّت الكاميرا والمصباح ومحتوى الشاشة. يقارن الفحص توقيتين للالتقاط دون تغيير السطوع.",
        )
        self.feedback = self.text("", "")
        self.check = self.button("Compare captures", "مقارنة القراءات", self.compare)
        self.use = self.button(
            "Use recommended timing", "استخدم التوقيت المقترح", self.apply_timing
        )
        self.use.setEnabled(False)
        self.undo_timing = self.button("Undo timing change", "التراجع عن تغيير التوقيت", self.undo)
        self.undo_timing.setEnabled(False)
        self.recommendation = None
        self.previous_timing = None

    def apply_timing(self):
        if self.recommendation:
            identity, cadence = self.recommendation
            previous = self.engine.preferences["camera_cadences"].get(identity)
            if self.save_timing(identity, cadence):
                self.previous_timing = identity, previous
                self.undo_timing.setEnabled(True)
                self.use.setEnabled(False)

    def undo(self):
        if self.previous_timing and self.save_timing(*self.previous_timing):
            self.previous_timing = None
            self.undo_timing.setEnabled(False)

    def save_timing(self, identity, cadence):
        candidate = copy.deepcopy(self.engine.preferences)
        values = candidate["camera_cadences"]
        if cadence is None:
            values.pop(identity, None)
        else:
            values[identity] = cadence
        try:
            self.engine.apply_preferences(candidate)
        except ValueError as error:
            self.feedback.setText(str(error))
            return False
        self.feedback.setText(self.window.tr("Camera timing saved.", "تم حفظ توقيت الكاميرا."))
        return True

    def compare(self):
        from .camera import sample

        e = self.engine
        device = e.selected_device()
        if e.busy or e.running or e.resume_pending or e.pause_reasons or not device:
            self.feedback.setText(
                self.window.tr(
                    "Stop automatic mode and select a camera.", "أوقف الوضع التلقائي واختر كاميرا."
                )
            )
            return
        e.cancel.clear()
        self.check.setEnabled(False)
        self.use.setEnabled(False)
        self.recommendation = None
        self.feedback.setText(self.window.tr("Measuring…", "جارٍ القياس…"))
        region = e.preferences["meter_region"][:]

        def work():
            try:
                rows = [
                    sample(
                        device["index"],
                        e.cancel,
                        region=region,
                        expected_identity=device["id"],
                        cadence=cadence,
                    )
                    for cadence in (150, 110, 110, 150)
                ]
            except (RuntimeError, ValueError, OSError):
                return None
            if any(row.get("frame_count", 0) < 3 or row.get("exposure_unstable") for row in rows):
                return None
            return [row["level_spread"] for row in rows]

        def done(spreads):
            self.check.setEnabled(True)
            if spreads is None:
                message = self.window.tr(
                    "Not enough stable data. Repeat while the scene stays still.",
                    "البيانات المستقرة غير كافية. كرّر الفحص مع تثبيت المشهد.",
                )
            else:
                normal = (spreads[0], spreads[3])
                fast = (spreads[1], spreads[2])
                if max(fast) + 0.5 < min(normal):
                    self.recommendation = device["id"], 110
                elif max(normal) + 0.5 < min(fast):
                    self.recommendation = device["id"], 150
                self.use.setEnabled(self.recommendation is not None)
                message = self.window.tr(
                    "Brightness spread in camera units · 150 ms: {normal:.1f} · 110 ms: {fast:.1f}. Repeat to check consistency.",
                    "تفاوت سطوع الصورة · ١٥٠ مللي ثانية: {normal:.1f} · ١١٠ مللي ثانية: {fast:.1f}. كرّر الفحص للتحقق.",
                ).format(normal=sum(normal) / 2, fast=sum(fast) / 2)
            self.feedback.setText(message)

        e.work(work, done, "camera_stability")


class TuningMixin:
    def tuning_settings(self, layout):
        layout.addWidget(
            self.label(self.tr("Calibration and measurement", "المعايرة والقياس"), True)
        )
        for cls, en, ar in [
            (FlickerCheckDialog, "Camera stability under LED light", "ثبات الكاميرا مع إضاءة LED"),
            (ResetDisplayDialog, "Reset one display", "إعادة ضبط شاشة واحدة"),
            (BackupCameraDialog, "Backup camera", "الكاميرا الاحتياطية"),
            (DisplayCameraDialog, "Camera per additional display", "كاميرا لكل شاشة إضافية"),
            (AmbientSensorDialog, "Windows light sensor", "حساس إضاءة ويندوز"),
            (QuickCalibrationDialog, "Quick calibration", "معايرة سريعة"),
            (CalibrationDialog, "Guided calibration", "المعايرة الموجّهة"),
            (CompareDialog, "Compare curves", "مقارنة المنحنيات"),
            (
                TuningDialog,
                "Measurement, response and app pauses",
                "القياس والاستجابة وإيقاف التطبيقات",
            ),
            (CompatibilityDialog, "Compatibility check", "فحص التوافق"),
            (PerformanceDialog, "Resource usage", "استهلاك الموارد"),
        ]:
            button = QPushButton(self.tr(en, ar))
            button.clicked.connect(lambda checked=False, kind=cls: self.open_tuning(kind))
            layout.addWidget(button)

    def open_tuning(self, kind):
        self.tuning_dialog = kind(self)
        self.tuning_dialog.open()
