import os
import threading
import subprocess
import numpy as np
import imageio_ffmpeg

from PyQt6.QtCore import Qt, QThread, pyqtSignal, QRectF, QPointF
from PyQt6.QtGui import QPainter, QColor, QLinearGradient, QImage, QPainterPath, QPen, QPolygonF


def _blend_color(c1: QColor, c2: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor(
        int(c1.red() + (c2.red() - c1.red()) * t),
        int(c1.green() + (c2.green() - c1.green()) * t),
        int(c1.blue() + (c2.blue() - c1.blue()) * t),
    )


def _add_dots_to_path(path: QPainterPath, px: np.ndarray, py: np.ndarray,
                      dot_d: float, roundness: float):
    r = dot_d * 0.5
    if roundness >= 0.92:
        for x, y in zip(px, py):
            path.addEllipse(float(x - r), float(y - r), dot_d, dot_d)
    elif roundness <= 0.05:
        for x, y in zip(px, py):
            path.addRect(float(x - r), float(y - r), dot_d, dot_d)
    else:
        cr = r * roundness
        for x, y in zip(px, py):
            path.addRoundedRect(float(x - r), float(y - r), dot_d, dot_d, cr, cr)


def _draw_dots(painter: QPainter, px: np.ndarray, py: np.ndarray,
               dot_d: float, roundness: float, color: QColor):
    if len(px) == 0:
        return
    if roundness >= 0.92 or roundness <= 0.05:
        cap = Qt.PenCapStyle.RoundCap if roundness >= 0.92 else Qt.PenCapStyle.SquareCap
        pen = QPen(color, dot_d, Qt.PenStyle.SolidLine, cap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        pts = QPolygonF([QPointF(float(x), float(y)) for x, y in zip(px, py)])
        painter.drawPoints(pts)
        painter.setPen(Qt.PenStyle.NoPen)
    else:
        path = QPainterPath()
        _add_dots_to_path(path, px, py, dot_d, roundness)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPath(path)


def render_waveform(painter: QPainter, canvas_w: int, canvas_h: int,
                    top_bars: np.ndarray, bottom_bars: np.ndarray,
                    progress: float, params: dict):
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)

    num_bars = len(top_bars)
    if num_bars == 0:
        return

    scale_x = canvas_w / 1920.0
    scale_y = canvas_h / 1080.0
    scale_min = min(scale_x, scale_y)
    scale_h = min(scale_y, scale_x * 1.35)

    wave_type = params.get("wave_type", "linear")
    roundness = params["roundness"] / 100.0
    sensitivity = params["sensitivity"] / 100.0
    color1 = QColor(params["color1"])
    color2 = QColor(params["color2"])
    mode = params["mode"]

    if wave_type == "lissajous":
        liss = params.get("_lissajous_data")
        if not liss or liss.get("activity", 0.0) < 0.015:
            return

        xs, ys, density = liss["points"]
        if len(xs) == 0:
            return

        cx, cy = canvas_w / 2.0, canvas_h / 2.0
        rx = (params["wave_width"] * 0.42) * scale_min * sensitivity
        ry = (params["max_height"] * 0.42) * scale_min * sensitivity
        dot_d = max(1.8, params["bar_thickness"] * 1.0 * scale_min)

        trails = liss.get("trails", [])
        n_trails = len(trails)
        if n_trails > 0:
            trail_base = _blend_color(color2, color1, 0.35)
            # При высоких FPS (много слоёв шлейфа) пропорционально снижаем альфу каждого слоя
            alpha_scale = min(1.0, 2.5 / max(2.5, float(n_trails)))
            for idx_t, (txs, tys, _tdens) in enumerate(trails):
                frac = (idx_t + 1) / (n_trails + 1)
                alpha = max(10, int((26 + 62 * (frac ** 1.25)) * alpha_scale))
                t_col = QColor(trail_base)
                t_col.setAlpha(alpha)
                _draw_dots(
                    painter, cx + txs * rx, cy - tys * ry,
                    dot_d * (0.72 + 0.14 * frac), roundness, t_col
                )

        px = cx + xs * rx
        py = cy - ys * ry

        if roundness >= 0.45:
            bloom_mask = density >= 0.45
            if np.any(bloom_mask):
                bpx = px[bloom_mask]
                bpy = py[bloom_mask]
                if len(bpx) > 220:
                    bpx = bpx[::2]
                    bpy = bpy[::2]
                bloom_col = QColor(color1)
                bloom_col.setAlpha(20)
                _draw_dots(painter, bpx, bpy, dot_d * 1.9, 1.0, bloom_col)

        if mode == 1:
            angles = (np.arctan2(xs, ys) % (2.0 * np.pi)) / (2.0 * np.pi)
            played_mask = angles <= progress
            unplayed_mask = ~played_mask

            if np.any(unplayed_mask):
                c_dim = QColor(color2)
                c_dim.setAlpha(95)
                _draw_dots(painter, px[unplayed_mask], py[unplayed_mask], dot_d * 0.85, roundness, c_dim)

            if np.any(played_mask):
                c_hi = QColor(color1)
                c_hi.setAlpha(255)
                _draw_dots(painter, px[played_mask], py[played_mask], dot_d, roundness, c_hi)
            return

        sparse_mask = density < 0.48
        dense_mask = ~sparse_mask

        if np.any(sparse_mask):
            c_sparse = _blend_color(color1, color2, 0.45)
            c_sparse.setAlpha(185)
            _draw_dots(painter, px[sparse_mask], py[sparse_mask], dot_d * 0.84, roundness, c_sparse)

        if np.any(dense_mask):
            c_dense = QColor(color1)
            c_dense.setAlpha(255)
            _draw_dots(painter, px[dense_mask], py[dense_mask], dot_d, roundness, c_dense)
        return

    if wave_type == "circle":
        cx, cy = canvas_w / 2.0, canvas_h / 2.0
        bass_punch = float(params.get("_bass_punch", 0.0))

        base_radius = (params["wave_width"] * 0.27) * scale_min * (1.0 + 0.11 * bass_punch)
        max_bar_h = (params["max_height"] * 0.62) * scale_min
        thickness = max(2.0, params["bar_thickness"] * scale_min)
        corner_r = (thickness / 2.0) * roundness

        for i in range(num_bars):
            val = float(top_bars[i])
            h = max(thickness, val * max_bar_h * sensitivity)
            angle_deg = (360.0 * i) / num_bars

            bar_ratio = i / max(1, num_bars - 1)
            if mode == 1 and bar_ratio > progress:
                c = QColor(color2)
                c.setAlpha(110)
                painter.setBrush(c)
            else:
                grad = QLinearGradient(0, -base_radius - h * 0.72, 0, -base_radius + h * 0.28)
                grad.setColorAt(0.0, color1)
                grad.setColorAt(1.0, color2)
                painter.setBrush(grad)

            painter.save()
            painter.translate(cx, cy)
            painter.rotate(angle_deg)
            rect = QRectF(-thickness / 2.0, -base_radius - h * 0.72, thickness, h)
            if corner_r > 0.2:
                painter.drawRoundedRect(rect, corner_r, corner_r)
            else:
                painter.drawRect(rect)
            painter.restore()
        return

    wave_width = params["wave_width"] * scale_x
    max_height = params["max_height"] * scale_h
    bar_thickness = max(1.5, params["bar_thickness"] * scale_x)
    corner_r = (bar_thickness / 2.0) * roundness

    step = (wave_width - bar_thickness) / (num_bars - 1) if num_bars > 1 else 0
    start_x = (canvas_w - wave_width) / 2.0
    center_y = canvas_h / 2.0

    if wave_type == "split":
        gap = max(1.5, 3.0 * scale_h)
        half_max = max_height * 0.52

        for i in range(num_bars):
            x = start_x + i * step
            h_top = max(bar_thickness * 0.6, float(top_bars[i]) * half_max * sensitivity)
            h_bot = max(bar_thickness * 0.6, float(bottom_bars[i]) * half_max * sensitivity)

            bar_ratio = i / max(1, num_bars - 1)
            alpha = 100 if (mode == 1 and bar_ratio > progress) else 255

            c_top = QColor(color1)
            c_top.setAlpha(alpha)
            painter.setBrush(c_top)
            rect_top = QRectF(x, center_y - gap - h_top, bar_thickness, h_top)
            if corner_r > 0.2:
                painter.drawRoundedRect(rect_top, corner_r, corner_r)
            else:
                painter.drawRect(rect_top)

            c_bot = QColor(color2)
            c_bot.setAlpha(alpha)
            painter.setBrush(c_bot)
            rect_bot = QRectF(x, center_y + gap, bar_thickness, h_bot)
            if corner_r > 0.2:
                painter.drawRoundedRect(rect_bot, corner_r, corner_r)
            else:
                painter.drawRect(rect_bot)
        return

    for i, val in enumerate(top_bars):
        h = max(bar_thickness, float(val) * max_height * sensitivity)
        h = min(h, canvas_h * 0.95)
        x = start_x + i * step
        y = center_y - h / 2.0

        bar_ratio = i / max(1, num_bars - 1)
        if mode == 1:
            if bar_ratio <= progress:
                painter.setBrush(color1)
            else:
                c_unplayed = QColor(color2)
                c_unplayed.setAlpha(110)
                painter.setBrush(c_unplayed)
        else:
            grad = QLinearGradient(x, y, x, y + h)
            grad.setColorAt(0.0, color1)
            grad.setColorAt(0.5, color2)
            grad.setColorAt(1.0, color1)
            painter.setBrush(grad)

        rect = QRectF(x, y, bar_thickness, h)
        if corner_r > 0.2:
            painter.drawRoundedRect(rect, corner_r, corner_r)
        else:
            painter.drawRect(rect)


class ExportWorker(QThread):
    progress_changed = pyqtSignal(int)
    finished_signal = pyqtSignal(bool, str)

    def __init__(self, audio_path: str, output_path: str, analyzer,
                 params: dict, export_w: int, export_h: int, fps: int,
                 fmt_idx: int, include_audio: bool = True):
        super().__init__()
        self.audio_path = audio_path
        self.output_path = output_path
        self.analyzer = analyzer
        self.params = {k: v for k, v in params.items() if not k.startswith("_")}
        self.export_w = export_w
        self.export_h = export_h
        self.fps = fps
        self.fmt_idx = fmt_idx
        self.include_audio = include_audio
        self._is_cancelled = False

    def cancel(self):
        self._is_cancelled = True

    def _remove_partial_output(self):
        try:
            if self.output_path and os.path.exists(self.output_path):
                os.remove(self.output_path)
        except OSError:
            pass

    def run(self):
        proc = None
        stderr_chunks = []
        stderr_thread = None
        completed_ok = False

        try:
            ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
            total_frames = max(1, int(round(self.analyzer.duration * self.fps)))
            frame_dt = 1.0 / max(1, self.fps)

            if self.fmt_idx == 0:
                v_codec = ["-c:v", "png", "-pix_fmt", "rgba"]
                a_codec = ["-c:a", "aac", "-b:a", "192k"]
            elif self.fmt_idx == 1:
                v_codec = ["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le"]
                a_codec = ["-c:a", "aac", "-b:a", "192k"]
            else:
                v_codec = [
                    "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p",
                    "-auto-alt-ref", "0", "-row-mt", "1", "-cpu-used", "2", "-b:v", "4M"
                ]
                a_codec = ["-c:a", "libopus", "-b:a", "192k"]

            audio_src = self.analyzer.extracted_wav_path or self.audio_path

            cmd = [
                ffmpeg_exe, "-y", "-loglevel", "error",
                "-f", "rawvideo", "-vcodec", "rawvideo",
                "-s", f"{self.export_w}x{self.export_h}",
                "-pix_fmt", "rgba", "-r", str(self.fps),
                "-i", "-"
            ]

            if self.include_audio and audio_src and os.path.exists(audio_src):
                cmd.extend([
                    "-i", audio_src,
                    "-map", "0:v:0", "-map", "1:a:0",
                    *v_codec, *a_codec, "-shortest", self.output_path
                ])
            else:
                cmd.extend([
                    "-an",
                    *v_codec, self.output_path
                ])

            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            proc = subprocess.Popen(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, creationflags=flags
            )

            def _drain_stderr(pipe, sink):
                try:
                    data = pipe.read()
                    if data:
                        sink.append(data)
                except Exception:
                    pass

            stderr_thread = threading.Thread(
                target=_drain_stderr, args=(proc.stderr, stderr_chunks), daemon=True
            )
            stderr_thread.start()

            # Изолированное состояние сглаживания — исключает гонку с превью-потоком
            render_state = self.analyzer.create_render_state()
            image = QImage(self.export_w, self.export_h, QImage.Format.Format_RGBA8888)

            pipe_broken = False
            for frame_idx in range(total_frames):
                if self._is_cancelled:
                    proc.kill()
                    proc.wait()
                    if stderr_thread:
                        stderr_thread.join(timeout=1.0)
                    self._remove_partial_output()
                    self.finished_signal.emit(False, "Экспорт отменён пользователем.")
                    return

                t_sec = frame_idx / self.fps
                progress = t_sec / max(0.01, self.analyzer.duration)
                top_b, bot_b = self.analyzer.get_frame_data(
                    t_sec, self.params,
                    reset_smoothing=(frame_idx == 0),
                    dt=frame_dt,
                    state=render_state
                )

                image.fill(Qt.GlobalColor.transparent)
                painter = QPainter(image)
                render_waveform(painter, self.export_w, self.export_h, top_b, bot_b, progress, self.params)
                painter.end()

                ptr = image.constBits()
                ptr.setsize(image.sizeInBytes())
                try:
                    proc.stdin.write(bytes(ptr))
                except (BrokenPipeError, OSError):
                    pipe_broken = True
                    break

                if frame_idx % 5 == 0 or frame_idx == total_frames - 1:
                    self.progress_changed.emit(int((frame_idx + 1) / total_frames * 100))

            try:
                if proc.stdin and not proc.stdin.closed:
                    proc.stdin.close()
            except OSError:
                pass

            proc.wait()
            if stderr_thread:
                stderr_thread.join(timeout=2.0)
            stderr_out = b"".join(stderr_chunks).decode("utf-8", errors="ignore").strip()

            if proc.returncode != 0 or pipe_broken:
                self._remove_partial_output()
                err_text = stderr_out or f"FFmpeg завершился с кодом {proc.returncode}"
                self.finished_signal.emit(False, f"Ошибка FFmpeg:\n{err_text}")
            else:
                completed_ok = True
                self.finished_signal.emit(True, self.output_path)

        except Exception as e:
            if proc is not None and proc.poll() is None:
                try:
                    proc.kill()
                    proc.wait(timeout=3)
                except Exception:
                    pass
            if stderr_thread:
                stderr_thread.join(timeout=1.0)
            self._remove_partial_output()
            stderr_out = b"".join(stderr_chunks).decode("utf-8", errors="ignore").strip()
            msg = f"{e}\n{stderr_out}" if stderr_out else str(e)
            self.finished_signal.emit(False, msg)
        finally:
            if proc is not None and not completed_ok and proc.poll() is None:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:
                    pass
