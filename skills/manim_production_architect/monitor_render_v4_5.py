"""
monitor_render_v4_5.py — v4.5 (Immutable Core)
Обёртка-монитор для продакшен-рендера Manim (Фаза D, правило R13).

Функции:
- Запускает Manim как подпроцесс и стримит его вывод в реальном времени.
- Парсит прогресс-бары (tqdm) → считает среднее время на кадр и выводит ETA.
- Пишет лог в render_progress.log.
- По завершении находит итоговый .mp4 и через ffprobe проверяет наличие
  аудиодорожки. Если дорожки нет, а рядом лежит .wav — автоматически
  подмешивает звук (FAQ 11.12).

Использование:
    python monitor_render.py -- manim -qk 3_manim_actN.py ActN_Full
                              ^^ всё после `--` передаётся Manim как есть.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import time

LOG_FILE = "render_progress.log"

# tqdm-прогресс вида: " 50%|####5     | 150/300 [00:10<00:10, 14.50it/s]"
PROGRESS_RE = re.compile(r"(\d+)%\|.*?\|\s*(\d+)/(\d+)")
# Manim сообщает путь готового файла: "File ready at '/abs/path/file.mp4'"
FILE_READY_RE = re.compile(r"File ready at ['\"]?(?:file://)?([^'\"]+\.mp4)")


def _log(handle, message):
    """Печатает строку и дублирует её в лог-файл."""
    print(message, flush=True)
    handle.write(message + "\n")
    handle.flush()


def _format_eta(seconds):
    seconds = int(max(0, seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}ч {m:02d}м {s:02d}с"
    return f"{m}м {s:02d}с"


def _find_output_files(manim_output):
    """Извлекает пути .mp4, о которых отчитался Manim."""
    return FILE_READY_RE.findall(manim_output)


def _has_audio_stream(mp4_path):
    """Возвращает True, если в .mp4 есть аудиопоток (через ffprobe)."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        print("[WARNING] ffprobe не найден — проверка аудио пропущена.")
        return True  # не блокируем рендер, просто не можем проверить
    result = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "a",
         "-show_entries", "stream=codec_type", "-of", "csv=p=0", mp4_path],
        capture_output=True, text=True,
    )
    return "audio" in result.stdout


def _mux_audio(mp4_path):
    """Подмешивает соседний .wav в .mp4, если у видео нет аудио (FAQ 11.12)."""
    wav_path = os.path.splitext(mp4_path)[0] + ".wav"
    if not os.path.exists(wav_path):
        print(f"[WARNING] Аудиодорожка отсутствует, но {wav_path} не найден. Пропуск.")
        return
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        print("[WARNING] ffmpeg не найден — не могу подмешать аудио.")
        return
    out_path = os.path.splitext(mp4_path)[0] + "_with_audio.mp4"
    print(f"[FIX] Подмешиваю {wav_path} → {out_path}")
    subprocess.run(
        [ffmpeg, "-y", "-i", mp4_path, "-i", wav_path,
         "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", out_path],
        check=False,
    )


def main():
    parser = argparse.ArgumentParser(
        description="Монитор продакшен-рендера Manim (v4.5).",
    )
    parser.add_argument(
        "manim_cmd", nargs=argparse.REMAINDER,
        help="Команда Manim после '--', например: -- manim -qk file.py ActN_Full",
    )
    args = parser.parse_args()

    cmd = args.manim_cmd
    # argparse.REMAINDER оставляет ведущий '--' — убираем его.
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        print("Использование: python monitor_render.py -- manim -qk file.py SceneName")
        sys.exit(2)

    start = time.time()
    last_count = 0
    captured = []

    with open(LOG_FILE, "w", encoding="utf-8") as log:
        _log(log, f"[MONITOR] Старт рендера: {' '.join(cmd)}")
        process = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, encoding="utf-8", errors="replace",
        )

        assert process.stdout is not None
        for line in process.stdout:
            line = line.rstrip("\n")
            captured.append(line)

            match = PROGRESS_RE.search(line)
            if match:
                percent = int(match.group(1))
                done = int(match.group(2))
                total = int(match.group(3))
                elapsed = time.time() - start
                if done > 0:
                    per_frame = elapsed / done
                    eta = per_frame * (total - done)
                    _log(log, f"[PROGRESS] {percent}% ({done}/{total}) "
                              f"| {per_frame:.3f} с/кадр | ETA {_format_eta(eta)}")
                last_count = done
            elif line.strip():
                _log(log, line)

        process.wait()
        total_time = time.time() - start
        _log(log, f"[MONITOR] Рендер завершён за {_format_eta(total_time)} "
                  f"(код выхода {process.returncode}, кадров обработано ~{last_count}).")

        if process.returncode != 0:
            _log(log, "[ERROR] Manim завершился с ошибкой. Аудио-проверка пропущена.")
            sys.exit(process.returncode)

        # Проверка аудио в готовых файлах
        outputs = _find_output_files("\n".join(captured))
        if not outputs:
            _log(log, "[WARNING] Не удалось определить путь итогового .mp4 из вывода Manim.")
        for mp4 in outputs:
            if not os.path.exists(mp4):
                continue
            if _has_audio_stream(mp4):
                _log(log, f"[AUDIO OK] {mp4} содержит аудиодорожку.")
            else:
                _log(log, f"[AUDIO MISSING] {mp4} без звука — пытаюсь подмешать .wav.")
                _mux_audio(mp4)


if __name__ == "__main__":
    main()
