#!/usr/bin/env python3
"""Off-screen launcher regression checks. Run with PySide6 installed."""
import importlib.util
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, QPointF, QThread, QTimer, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QCheckBox, QSlider

launcher_path = Path(__file__).resolve().parents[1] / "larp_launcher.py"
sys.path.insert(0, str(launcher_path.parent))
spec = importlib.util.spec_from_file_location("larp_launcher", launcher_path)
launcher = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = launcher
spec.loader.exec_module(launcher)

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    home_a, home_b = root / "a", root / "b"
    home_a.mkdir()
    home_b.mkdir()
    launcher.write_title_settings(str(home_a), {"vignette": "off", "motion_blur": "default"})
    launcher.write_title_settings(str(home_b), {"vignette": "on", "film_grain": "off"})
    launcher.CONFIG_PATH = root / "launcher.env"
    original_load = launcher.LauncherConfig.load

    @classmethod
    def load(cls, path):
        config = original_load(path)
        config.larp_home = str(home_a)
        return config

    launcher.LauncherConfig.load = load
    # The test must not check the network or run the delayed first-run dialog.
    QThread.start = lambda self, *args: None
    QTimer.singleShot = lambda *args: None

    def exercise(app):
        win = next(w for w in QApplication.topLevelWidgets() if w.__class__.__name__ == "MainWindow")
        app.processEvents()
        assert win.stack.count() == 4
        win._switch_page(1)
        app.processEvents()
        for dropdown in (win.mon_cb, win.res_cb, win.rt_sliders["rt_dynamic_shadows"]):
            index = dropdown.currentIndex()
            event = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, -120),
                                Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
            QApplication.sendEvent(dropdown, event)
            assert dropdown.currentIndex() == index
        for slider in (win.preset_slider.slider, win.rt_sliders["reflection_quality"].slider,
                       win.picture_sliders["fov_third_on_foot"].slider):
            value = slider.value()
            event = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, -120),
                                Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
            QApplication.sendEvent(slider, event)
            assert slider.value() == value
        vignette = win.picture_sliders["vignette"]
        assert isinstance(vignette, QCheckBox)
        assert vignette.text() == "Off" and vignette.current_data() == "off"
        assert win.picture_sliders["motion_blur"].text() == "Game default"
        vignette.click()
        assert vignette.text() == "On" and launcher.read_title_settings(str(home_a))["vignette"] == "on"
        vignette.click()
        assert vignette.text() == "Off" and launcher.read_title_settings(str(home_a))["vignette"] == "off"
        assert launcher.read_title_settings(str(home_a)).get("motion_blur", "default") == "default"
        motion = win.picture_sliders["motion_blur"]
        assert motion.checkState() == Qt.PartiallyChecked
        motion.click()
        assert motion.text() == "Off" and motion.current_data() == "off"
        motion.click()
        assert motion.text() == "On" and motion.current_data() == "on"
        for key, *_ in launcher.TITLE_POSTFX_KEYS:
            assert isinstance(win.picture_sliders[key], QCheckBox)
        for key, _, _, choices in launcher.TITLE_RT_KEYS:
            assert isinstance(win.rt_sliders[key].findChild(QSlider), QSlider) == (choices is not launcher.RT_SWITCH_CHOICES)
        win.home_edit.setText(str(home_b))
        assert vignette.text() == "On"
        assert win.picture_sliders["film_grain"].text() == "Off"
        vignette.click()
        assert launcher.read_title_settings(str(home_b))["film_grain"] == "off"
        assert launcher.read_title_settings(str(home_a))["vignette"] == "off"
        win._switch_page(1)
        win.log_view.clear()
        class OutputChunks:
            chunks = [b"\x1b[3", b"2mINFO\x1b[0m caf\xc3", b"\xa9\nlast"]
            def readAllStandardOutput(self):
                return self.chunks.pop(0)
        win.proc = OutputChunks()
        for _ in range(3):
            win._on_output()
        assert win.log_view.toPlainText() == "INFO café"
        assert win.nav_group.button(2).text() == "LIVE OUTPUT •"
        win._append_output(win.log_filter.flush())
        assert win.log_view.toPlainText() == "INFO café\nlast"
        win.proc = None
        win.resize(850, 700)
        app.processEvents()
        grid = win.stack.widget(1).widget()
        assert grid.per_row == 1
        assert grid.column_containers[0].layout().indexOf(grid.columns[3]) == 1
        win.resize(1320, 770)
        app.processEvents()
        if grid.per_row == 2:
            assert grid.column_containers[0].layout().indexOf(grid.columns[3]) == 1
            assert grid.column_containers[1].layout().indexOf(grid.columns[2]) == 1
        win._switch_page(2)
        app.processEvents()
        assert win.nav_group.button(2).text() == "LIVE OUTPUT"
        assert win.log_view.isVisible() and win.play_btn.isVisible()
        win.cfg.owned_durables = ["9ABC12345678"]
        for cb in win.dlc_cbs.values():
            cb.setChecked(True)
        env = win._collect_cfg().to_env_dict()
        assert env["LARP_OWNED_DURABLES"] == "9ABC12345678,9PN4LLBR8RCH,9PLVSSH8849X"
        win.dlc_cbs["9PN4LLBR8RCH"].setChecked(False)
        assert win._collect_cfg().owned_durables == ["9ABC12345678", "9PLVSSH8849X"]
        print("launcher GUI regression: OK")
        return 0

    QApplication.exec = exercise
    launcher.run_gui()
