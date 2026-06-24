#!/usr/bin/env python3
"""
TXT 文本阅读器 —— 集成阿里云 Qwen-TTS 语音合成服务
通过 DashScope API 将 TXT 文本转为语音并朗读。

依赖: PyQt6, dashscope, pygame
"""

import sys
import os
import json
import re
import tempfile
import threading
from pathlib import Path

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QPlainTextEdit, QFileDialog, QMessageBox,
    QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QComboBox,
    QSlider, QLabel, QStatusBar, QMenuBar, QMenu, QToolBar, QVBoxLayout,
    QHBoxLayout, QWidget, QPushButton, QProgressBar, QGroupBox,
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QTimer
from PyQt6.QtGui import QAction, QFont, QKeySequence, QIcon, QTextCursor

# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------

CONFIG_DIR = Path.home() / ".qwen_tts_reader"
CONFIG_FILE = CONFIG_DIR / "config.json"
TEMP_DIR = CONFIG_DIR / "audio_cache"

KNOWN_VOICES = [
    # 按阿里云文档列出常用音色（Qwen-TTS 实际可用音色请以 DashScope 控制台为准）
    "Cherry",   # 中文女声
    "Dylan",    # 中文男声
    "Jada",     # 英文女声
    "Sunny",    # 英文男声
    "Luna",
    "Henry",
    "Amelia",
    "Ethan",
    "Ava",
    "Leo",
]

DEFAULTS = {
    "api_key": "",
    "voice": "Cherry",
    "max_chunk_chars": 300,
    "font_family": "Microsoft YaHei",
    "font_size": 14,
    "window_width": 900,
    "window_height": 640,
}


# ---------------------------------------------------------------------------
# 配置持久化
# ---------------------------------------------------------------------------

def load_config() -> dict:
    """加载配置，不存在则返回默认值。"""
    cfg = dict(DEFAULTS)
    try:
        if CONFIG_FILE.exists():
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            cfg.update(loaded)
    except Exception:
        pass
    return cfg


def save_config(cfg: dict) -> None:
    """保存配置到 JSON 文件。"""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# 文本分块
# ---------------------------------------------------------------------------

SENTENCE_PAT = re.compile(r"([。！？；\n.!?;]+)")

def split_text(text: str, max_chars: int = 300) -> list[str]:
    """按句子边界把长文本切分为适合 API 的片段；无标点则硬切。"""
    if len(text) <= max_chars:
        return [text] if text.strip() else []

    parts = SENTENCE_PAT.split(text)
    chunks: list[str] = []
    buf = ""

    for part in parts:
        # 如果单个 part 本身就超长（无标点长文），硬切
        while len(part) > max_chars:
            chunks.append(part[:max_chars].strip())
            part = part[max_chars:]
        if buf and len(buf) + len(part) > max_chars:
            chunks.append(buf.strip())
            buf = part
        else:
            buf += part
    if buf.strip():
        chunks.append(buf.strip())
    return chunks


# ---------------------------------------------------------------------------
# 后台语音合成线程
# ---------------------------------------------------------------------------

class TTSWorker(QThread):
    """在后台线程中调用 DashScope Qwen-TTS API。"""

    finished = pyqtSignal(str)   # 音频临时文件路径
    error = pyqtSignal(str)      # 错误描述
    progress = pyqtSignal(int, int)  # current_chunk, total_chunks

    def __init__(self, text: str, voice: str, api_key: str,
                 max_chunk_chars: int, parent=None):
        super().__init__(parent)
        self.text = text
        self.voice = voice
        self.api_key = api_key
        self.max_chunk_chars = max_chunk_chars

    def run(self) -> None:
        import os
        import requests as http
        from dashscope.audio.qwen_tts import SpeechSynthesizer

        # 绕过系统代理 —— 直连 DashScope API
        old_env = {}
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
                    "http_proxy", "https_proxy", "no_proxy"):
            old_env[key] = os.environ.pop(key, None)
        os.environ["NO_PROXY"] = "*"

        chunks = split_text(self.text, self.max_chunk_chars)
        total = len(chunks)
        audio_parts: list[bytes] = []

        TEMP_DIR.mkdir(parents=True, exist_ok=True)

        for i, chunk in enumerate(chunks):
            if not chunk.strip():
                continue
            self.progress.emit(i + 1, total)
            try:
                result = SpeechSynthesizer.call(
                    model="qwen-tts",
                    text=chunk,
                    voice=self.voice,
                    api_key=self.api_key,
                )
                if result.status_code != 200:
                    msg = (result.message if hasattr(result, 'message')
                           else str(result.output))
                    self.error.emit(f"片段 {i+1}/{total} 失败: {msg}")
                    return

                # 从 OSS URL 下载音频
                output = result.output
                if isinstance(output, dict):
                    audio_url = (output.get('audio') or {}).get('url', '')
                elif hasattr(output, 'audio'):
                    audio_url = output.audio.url
                else:
                    audio_url = ''
                if not audio_url:
                    self.error.emit(
                        f"片段 {i+1}/{total} 未获取到音频 URL"
                    )
                    return
                # 使用 trust_env=False 绕过系统代理下载音频
                session = http.Session()
                session.trust_env = False
                dl = session.get(audio_url, timeout=60)
                if dl.status_code != 200:
                    self.error.emit(
                        f"片段 {i+1}/{total} 下载音频失败 HTTP {dl.status_code}"
                    )
                    return
                audio_parts.append(dl.content)
            except Exception as e:
                self.error.emit(f"API 调用异常 (片段 {i+1}/{total}): {e}")
                return

        # 将所有片段写入一个临时文件
        if not audio_parts:
            self.error.emit("没有生成任何音频数据")
            return

        fd, path = tempfile.mkstemp(suffix=".wav", dir=str(TEMP_DIR))
        os.close(fd)
        with open(path, "wb") as f:
            for data in audio_parts:
                f.write(data)

        self.finished.emit(path)


# ---------------------------------------------------------------------------
# 设置对话框
# ---------------------------------------------------------------------------

class SettingsDialog(QDialog):
    """配置 API Key、音色等偏好。"""

    def __init__(self, config: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("设置 — Qwen-TTS")
        self.setMinimumWidth(440)
        self.config = config

        layout = QFormLayout(self)

        # ---- API Key ----
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setText(config.get("api_key", ""))
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("sk-xxxxxxxxxxxxxxxxxxxxxxxx")
        layout.addRow("DashScope API Key:", self.api_key_edit)

        # ---- 音色 ----
        self.voice_combo = QComboBox()
        self.voice_combo.setEditable(True)
        for v in KNOWN_VOICES:
            self.voice_combo.addItem(v)
        current = config.get("voice", "Cherry")
        idx = self.voice_combo.findText(current)
        if idx >= 0:
            self.voice_combo.setCurrentIndex(idx)
        else:
            self.voice_combo.setCurrentText(current)
        layout.addRow("默认音色:", self.voice_combo)

        # ---- 分块大小 ----
        self.chunk_size_edit = QLineEdit()
        self.chunk_size_edit.setText(str(config.get("max_chunk_chars", 300)))
        layout.addRow("单段最大字符数:", self.chunk_size_edit)

        # ---- 按钮 ----
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def get_config(self) -> dict:
        return {
            "api_key": self.api_key_edit.text().strip(),
            "voice": self.voice_combo.currentText().strip(),
            "max_chunk_chars": int(self.chunk_size_edit.text() or "300"),
        }


# ---------------------------------------------------------------------------
# 主窗口
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.config = load_config()
        self._tts_thread: TTSWorker | None = None
        self._audio_file: str | None = None
        self._playing = False

        self._init_ui()
        self._apply_config()
        self._init_audio()

    # ---- 界面构建 ----

    def _init_ui(self) -> None:
        self.setWindowTitle("TXT 阅读器 — Qwen-TTS")
        self.resize(
            self.config.get("window_width", 900),
            self.config.get("window_height", 640),
        )

        # 菜单栏
        menubar = self.menuBar()

        file_menu = menubar.addMenu("文件(&F)")
        act_open = QAction("打开(&O)...", self)
        act_open.setShortcut(QKeySequence.StandardKey.Open)
        act_open.triggered.connect(self._open_file)
        file_menu.addAction(act_open)

        act_save_audio = QAction("保存音频(&S)...", self)
        act_save_audio.setShortcut(QKeySequence("Ctrl+Shift+S"))
        act_save_audio.triggered.connect(self._save_audio)
        file_menu.addAction(act_save_audio)
        file_menu.addSeparator()

        act_exit = QAction("退出(&X)", self)
        act_exit.setShortcut(QKeySequence("Ctrl+Q"))
        act_exit.triggered.connect(self.close)
        file_menu.addAction(act_exit)

        settings_menu = menubar.addMenu("设置(&S)")
        act_settings = QAction("偏好设置(&P)...", self)
        act_settings.triggered.connect(self._open_settings)
        settings_menu.addAction(act_settings)

        # 工具栏
        toolbar = QToolBar("主工具栏")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        self.btn_open = QPushButton("📂 打开文件")
        self.btn_open.clicked.connect(self._open_file)
        toolbar.addWidget(self.btn_open)

        toolbar.addSeparator()

        voice_label = QLabel(" 音色: ")
        toolbar.addWidget(voice_label)
        self.voice_combo = QComboBox()
        self.voice_combo.setEditable(True)
        for v in KNOWN_VOICES:
            self.voice_combo.addItem(v)
        self.voice_combo.setMinimumWidth(100)
        toolbar.addWidget(self.voice_combo)

        toolbar.addSeparator()

        self.btn_read_all = QPushButton("▶ 朗读全文")
        self.btn_read_all.clicked.connect(self._read_all)
        toolbar.addWidget(self.btn_read_all)

        self.btn_read_sel = QPushButton("▷ 朗读选中")
        self.btn_read_sel.clicked.connect(self._read_selection)
        toolbar.addWidget(self.btn_read_sel)

        self.btn_stop = QPushButton("⏹ 停止")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._stop)
        toolbar.addWidget(self.btn_stop)

        # 进度条
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        self.progress_bar.setMaximumWidth(200)
        toolbar.addWidget(self.progress_bar)

        # 中央文本区域
        central = QWidget()
        self.setCentralWidget(central)
        vbox = QVBoxLayout(central)
        vbox.setContentsMargins(6, 6, 6, 6)

        self.text_edit = QPlainTextEdit()
        self.text_edit.setPlaceholderText(
            "在这里输入或粘贴文本，或通过「文件 → 打开」加载 TXT 文件…\n\n"
            "选中部分文字后点击「朗读选中」可只朗读选中部分。"
        )
        vbox.addWidget(self.text_edit)

        # 状态栏
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("就绪 — 请打开 TXT 文件或输入文本")

    def _apply_config(self) -> None:
        voice = self.config.get("voice", "Cherry")
        idx = self.voice_combo.findText(voice)
        if idx >= 0:
            self.voice_combo.setCurrentIndex(idx)
        else:
            self.voice_combo.setCurrentText(voice)

        font_family = self.config.get("font_family", "Microsoft YaHei")
        font_size = self.config.get("font_size", 14)
        self.text_edit.setFont(QFont(font_family, font_size))

    # ---- 音频播放 ----

    def _init_audio(self) -> None:
        """延迟初始化 pygame mixer（避免启动卡顿）。"""
        try:
            import pygame
            pygame.mixer.init()
        except Exception as e:
            self.status_bar.showMessage(f"音频初始化失败: {e}")

    def _play_audio(self, path: str) -> None:
        """播放音频文件（在 QTimer 回调中执行，确保在主线程）。"""
        try:
            import pygame
            pygame.mixer.music.load(path)
            pygame.mixer.music.play()
            self._playing = True
            self.btn_stop.setEnabled(True)
            self._audio_file = path

            # 轮询播放状态
            self._playback_timer = QTimer(self)
            self._playback_timer.timeout.connect(self._check_playback)
            self._playback_timer.start(200)
        except Exception as e:
            self.status_bar.showMessage(f"播放失败: {e}")
            self._reset_ui_state()

    def _check_playback(self) -> None:
        """检查 pygame 是否播放完毕。"""
        import pygame
        if not pygame.mixer.music.get_busy():
            self._on_playback_finished()

    def _on_playback_finished(self) -> None:
        if hasattr(self, "_playback_timer"):
            self._playback_timer.stop()
        self._playing = False
        self.btn_stop.setEnabled(False)
        self.progress_bar.setVisible(False)
        self.status_bar.showMessage("朗读完毕")

    def _stop(self) -> None:
        """停止朗读 / 取消合成。"""
        # 取消后台合成
        if self._tts_thread and self._tts_thread.isRunning():
            self._tts_thread.terminate()
            self._tts_thread.wait(2000)
            self._tts_thread = None
            self.progress_bar.setVisible(False)
        # 停止播放
        try:
            import pygame
            pygame.mixer.music.stop()
        except Exception:
            pass
        if hasattr(self, "_playback_timer"):
            self._playback_timer.stop()
        self._playing = False
        self.btn_stop.setEnabled(False)
        self.progress_bar.setVisible(False)
        self.status_bar.showMessage("已停止")

    def _save_audio(self) -> None:
        """将最后一次生成的音频另存到用户指定路径。"""
        if not self._audio_file or not os.path.exists(self._audio_file):
            QMessageBox.information(self, "提示", "还没有生成音频。请先朗读文本。")
            return
        fmt = "wav"
        default_name = f"qwen_tts_output.{fmt}"
        path, _ = QFileDialog.getSaveFileName(
            self, "保存音频", default_name,
            f"音频文件 (*.{fmt});;所有文件 (*)"
        )
        if path:
            import shutil
            shutil.copy2(self._audio_file, path)
            self.status_bar.showMessage(f"已保存: {path}")

    # ---- 朗读逻辑 ----

    def _get_text_to_read(self) -> str:
        """获取要朗读的文本（全文或选中）。"""
        text = self.text_edit.toPlainText().strip()
        if not text:
            QMessageBox.warning(self, "提示", "没有可朗读的文本。")
            return ""
        return text

    def _get_selected_text(self) -> str:
        cursor = self.text_edit.textCursor()
        return cursor.selectedText().replace("\u2029", "\n").strip()

    def _read_all(self) -> None:
        text = self._get_text_to_read()
        if text:
            self._start_tts(text)

    def _read_selection(self) -> None:
        text = self._get_selected_text()
        if not text:
            QMessageBox.information(self, "提示", "请先在文本区域中选中要朗读的文字。")
            return
        self._start_tts(text)

    def _start_tts(self, text: str) -> None:
        """启动后台 TTS 线程。"""
        api_key = self.config.get("api_key", "")
        if not api_key:
            QMessageBox.warning(
                self, "缺少 API Key",
                "请先在「设置 → 偏好设置」中填入 DashScope API Key。\n"
                "可在 https://dashscope.console.aliyun.com/apiKey 获取。"
            )
            self._open_settings()
            return

        # 确保之前的线程已结束
        if self._tts_thread and self._tts_thread.isRunning():
            self._tts_thread.terminate()
            self._tts_thread.wait(2000)

        voice = self.voice_combo.currentText().strip()
        max_chunk = min(self.config.get("max_chunk_chars", 300), 300)

        self._tts_thread = TTSWorker(
            text=text,
            voice=voice,
            api_key=api_key,
            max_chunk_chars=max_chunk,
        )
        self._tts_thread.progress.connect(self._on_tts_progress)
        self._tts_thread.finished.connect(self._on_tts_finished)
        self._tts_thread.error.connect(self._on_tts_error)
        self._tts_thread.start()

        self.btn_read_all.setEnabled(False)
        self.btn_read_sel.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.status_bar.showMessage("正在调用 Qwen-TTS 合成语音…")

    def _on_tts_progress(self, current: int, total: int) -> None:
        pct = int(current / total * 100) if total else 0
        self.progress_bar.setValue(pct)
        self.status_bar.showMessage(f"合成中… {current}/{total} 段")

    def _on_tts_finished(self, path: str) -> None:
        self._reset_ui_state()
        self.status_bar.showMessage("合成完成，正在播放…")
        # QTimer 确保在主线程播放
        QTimer.singleShot(100, lambda: self._play_audio(path))

    def _on_tts_error(self, msg: str) -> None:
        self._reset_ui_state()
        QMessageBox.critical(self, "TTS 错误", msg)

    def _reset_ui_state(self) -> None:
        self.btn_read_all.setEnabled(True)
        self.btn_read_sel.setEnabled(True)
        self.btn_stop.setEnabled(False)

    # ---- 文件操作 ----

    def _open_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "打开文本文件", "",
            "文本文件 (*.txt *.md *.text);;所有文件 (*)"
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
        except UnicodeDecodeError:
            try:
                with open(path, "r", encoding="gbk") as f:
                    text = f.read()
            except Exception as e:
                QMessageBox.critical(self, "文件错误", f"无法读取文件:\n{e}")
                return
        except Exception as e:
            QMessageBox.critical(self, "文件错误", f"无法打开文件:\n{e}")
            return

        self.text_edit.setPlainText(text)
        self.setWindowTitle(f"TXT 阅读器 — {Path(path).name}")
        self.status_bar.showMessage(f"已加载: {path}  ({len(text)} 字符)")

    # ---- 设置 ----

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self.config, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            new_cfg = dlg.get_config()
            self.config.update(new_cfg)
            save_config(self.config)
            self._apply_config()
            self.status_bar.showMessage("设置已保存")

    # ---- 生命周期 ----

    def closeEvent(self, event) -> None:
        self._stop()
        self.config["window_width"] = self.width()
        self.config["window_height"] = self.height()
        save_config(self.config)
        event.accept()


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Qwen-TTS Reader")
    app.setApplicationDisplayName("TXT 阅读器 — Qwen-TTS")

    # 全局字体
    font = QFont("Microsoft YaHei", 11)
    app.setFont(font)

    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
