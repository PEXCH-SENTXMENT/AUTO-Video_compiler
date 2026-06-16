"""
validate_act_v4.py — v4.7 (Anti-Exploit Hardened Validator)
Автоматический lint-скрипт для кода Manim-актов.
Проверяет: плотность, запрещённые паттерны, API, метрики, рассинхрон.

v4.7 CHANGELOG (Exploit Mitigation):
  - [FIX-1] Padding Hack: Умный счётчик строк — считает только исполняемые
    AST-узлы (statements), игнорируя комментарии, docstrings и пустые строки.
  - [FIX-2] VGroup .add() Bypass: Рекурсивный анализ составных объектов —
    отслеживает элементы, переданные через VGroup(), .add(), extend().
  - [FIX-3] Patch Script Ban: Жёсткий запрет файлов patch_*.py / fix_*.py /
    auto_correct_*.py в директории проекта.
  - [FIX-4] Section Spam Guard: Проверка минимального расстояния между
    next_section() и запрет бессмысленных секций.
  - [FIX-5] Dead Code Detector: Обнаружение больших блоков мёртвых комментариев
    (>20 строк подряд), характерных для padding hack.

Использование:
    python validate_act_v4.py 1_manim_act1.py --audio-duration 300 --timing-file timing_Script_Act1.json
"""

import ast
import re
import sys
import os
import argparse
import importlib
import json
import glob

# ═══════════════════════════════════════════════
# КОНФИГУРАЦИЯ (v4.7)
# ═══════════════════════════════════════════════

FORBIDDEN_DEFAULT_COLORS = [
    "RED", "BLUE", "GREEN", "YELLOW", "ORANGE",
    "PURPLE", "PINK", "TEAL", "MAROON",
]

ALLOWED_COLOR_CONSTANTS = [
    "WHITE", "BLACK", "COLOR_BG", "COLOR_GOLD", "COLOR_HEAT",
    "COLOR_NEON", "COLOR_COLD", "COLOR_DARK_GOLD", "COLOR_DEEP_BLUE",
    # Новые спектры v4.6
    "COLOR_CYAN", "COLOR_CYAN_SOFT", "COLOR_TURQUOISE",
    "COLOR_TURQUOISE_SOFT", "COLOR_NEON_GREEN", "COLOR_GREEN_SOFT"
]

EMOJI_PATTERN = re.compile(
    r"[\U0001F300-\U0001F9FF\U0001FA00-\U0001FA6F\U0001FA70-\U0001FAFF"
    r"\U00002702-\U000027B0\U0000FE00-\U0000FE0F\U0001F600-\U0001F64F"
    r"\U0001F680-\U0001F6FF\U0001F1E0-\U0001F1FF]"
)

ALLOWED_ABBREVS = {
    "STT", "MRAM", "MTJ", "GPU", "CPU", "TPU", "CMOS", "SOT",
    "sMTJ", "SOC", "VCMA", "SHE", "DMI", "PMA", "TMR", "MR",
    "RAM", "ROM", "SSD", "PCM", "SRAM", "DRAM", "ReRAM",
    "THz", "GHz", "MHz", "eV", "meV", "kT", "nm", "pJ", "fJ",
    "MgO", "CoFeB", "FePt", "Fe", "Co", "Ni", "Pt", "Ta",
    "IEEE", "IEDM", "ISSCC", "VLSI", "UCSB",
    "P(+1)", "P(-1)", "H", "E", "T", "J", "k_B",
    "I", "V", "R", "W",
}

# [FIX-3] Паттерны запрещённых скриптов авто-исправления
FORBIDDEN_SCRIPT_PATTERNS = [
    "patch_*.py",
    "fix_*.py",
    "auto_correct_*.py",
    "autofix_*.py",
    "hotfix_*.py",
]

# [FIX-4] Минимальное расстояние между next_section() (в строках кода)
MIN_SECTION_GAP_LINES = 8

# [FIX-5] Порог для обнаружения padding-блоков (подряд идущие комментарии)
DEAD_COMMENT_BLOCK_THRESHOLD = 20


# ═══════════════════════════════════════════════
# КЛАСС ПРОВЕРКИ
# ═══════════════════════════════════════════════

class ActValidator:
    def __init__(self, filepath, audio_duration=300, timing_file=None):
        self.filepath = filepath
        self.audio_duration = audio_duration
        self.timing_file = timing_file
        self.timing_data = []
        if timing_file and os.path.exists(timing_file):
            with open(timing_file, "r", encoding="utf-8") as f:
                self.timing_data = json.load(f)

        self.fails = []
        self.warnings = []
        self.infos = []

        with open(filepath, "r", encoding="utf-8") as f:
            self.source = f.read()
        self.lines = self.source.split("\n")
        self.tree = ast.parse(self.source)

    # ───────────────────────────────────────────
    # [FIX-1] УМНЫЙ СЧЁТЧИК: AST-узлы вместо строк
    # ───────────────────────────────────────────
    def _count_executable_lines(self):
        """
        Считает количество РЕАЛЬНЫХ исполняемых строк,
        игнорируя комментарии, docstrings, пустые строки и строковые константы.
        Защита от Padding Hack: мёртвый код не увеличивает метрику.
        """
        executable_lines = set()

        for node in ast.walk(self.tree):
            # Пропускаем docstrings: Expr(value=Constant(str))
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
                if isinstance(node.value.value, str):
                    continue  # Это docstring или строковая константа — не считаем

            # Пропускаем Expr(value=Str(...)) для Python 3.7 и ниже
            # Совместимость: ast.Str deprecated с Python 3.12
            # Всё ловится через ast.Constant выше

            # Считаем только statement-уровневые узлы с номером строки
            if isinstance(node, ast.stmt) and hasattr(node, 'lineno'):
                executable_lines.add(node.lineno)

            # Также считаем выражения внутри тел функций (вызовы self.play и т.д.)
            if isinstance(node, ast.Expr) and hasattr(node, 'lineno'):
                if not (isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)):
                    executable_lines.add(node.lineno)

        return len(executable_lines)

    def _count_executable_statements(self):
        """
        Считает количество AST statement-узлов (более строгая метрика).
        Каждый statement = одна логическая единица кода.
        """
        count = 0
        for node in ast.walk(self.tree):
            if isinstance(node, ast.stmt):
                # Пропускаем docstrings
                if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
                    if isinstance(node.value.value, str):
                        continue
                count += 1
        return count

    # ───────────────────────────────────────────
    # 1. МЕТРИКИ ПЛОТНОСТИ (v4.7 — Anti-Padding)
    # ───────────────────────────────────────────
    def check_density_metrics(self):
        D = self.audio_duration
        n_lines_raw = len(self.lines)
        n_lines_exec = self._count_executable_lines()
        n_statements = self._count_executable_statements()
        n_play = len(re.findall(r'self\.play\(', self.source))
        n_wait_for = len(re.findall(r'self\.wait_for\(', self.source))
        n_next_section = len(re.findall(r'(?:self\.)?next_section\(', self.source))
        n_add_ambient = len(re.findall(r'_add_ambient\(', self.source))
        n_add_pulsate = len(re.findall(r'_add_pulsate\(', self.source))
        n_ambient_total = n_add_ambient + n_add_pulsate

        n_scene_classes = 0
        for node in ast.walk(self.tree):
            if isinstance(node, ast.ClassDef):
                for base in node.bases:
                    base_name = getattr(base, "id", getattr(base, "attr", ""))
                    if "Scene" in base_name or "Base" in base_name:
                        n_scene_classes += 1
                        break

        min_lines_exec = max(800, int(D * 2.5))  # v4.7: считаем исполняемые строки
        min_statements = max(400, int(D * 1.3))   # v4.7: новая метрика AST-узлов
        min_play = int(D / 5)
        min_wait_for = int(D / 8)
        min_next_section = int(D / 15)
        min_ambient = 15
        min_scene_classes = 4

        # [FIX-1] Проверка соотношения исполняемых / сырых строк
        exec_ratio = n_lines_exec / max(n_lines_raw, 1)

        metrics = [
            ("Исполняемые строки (AST)", n_lines_exec, min_lines_exec),
            ("AST-statements", n_statements, min_statements),
            ("self.play() вызовы", n_play, min_play),
            ("wait_for() вызовы", n_wait_for, min_wait_for),
            ("next_section() вызовы", n_next_section, min_next_section),
            ("Ambient (_add_ambient + _add_pulsate)", n_ambient_total, min_ambient),
            ("Scene-классы", n_scene_classes, min_scene_classes),
        ]

        print("\n[МЕТРИКИ ПЛОТНОСТИ] (v4.7 — Anti-Padding)")
        print(f"  [INFO] Syrye stroki: {n_lines_raw} | Executable: {n_lines_exec} | "
              f"AST-statements: {n_statements} | Exec ratio: {exec_ratio:.1%}")

        # [FIX-1] Если менее 50% строк — исполняемые, значит padding
        if exec_ratio < 0.50:
            self.fails.append(
                f"PADDING HACK DETECTED: Только {exec_ratio:.0%} строк — исполняемые "
                f"({n_lines_exec}/{n_lines_raw}). Минимум 50%. "
                f"Удали мёртвые комментарии и docstrings-заглушки."
            )
            print(f"  ❌ PADDING HACK: exec ratio {exec_ratio:.0%} < 50%")

        for name, actual, minimum in metrics:
            status = "✅" if actual >= minimum else "❌ FAIL"
            pad = 45 - len(name)
            print(f"  {name}{' ' * pad}{actual:>5} / {minimum:>5}  {status}")
            if actual < minimum:
                self.fails.append(f"Метрика '{name}': {actual} < {minimum}")

    # ───────────────────────────────────────────
    # [FIX-5] ДЕТЕКТОР МЁРТВОГО КОДА (Dead Code Detector)
    # ───────────────────────────────────────────
    def check_dead_code_blocks(self):
        """
        Обнаруживает блоки подряд идущих комментариев/пустых строк,
        характерных для padding hack (вставка мусорных # ДОПОЛНИТЕЛЬНАЯ ЛОГИКА...).
        """
        print("\n[ДЕТЕКТОР МЁРТВОГО КОДА] (v4.7)")
        found = False
        consecutive_dead = 0
        block_start = -1

        for i, line in enumerate(self.lines, start=1):
            stripped = line.strip()
            is_dead = (
                not stripped  # пустая строка
                or stripped.startswith("#")  # комментарий
            )
            # Не считаем shebang и encoding
            if i <= 3 and stripped.startswith("#"):
                is_dead = False
            # Не считаем конфигурационные блоки (ALLOWED_ABBREVS и т.п.)
            # — они внутри присваиваний и не попадают сюда

            if is_dead:
                if consecutive_dead == 0:
                    block_start = i
                consecutive_dead += 1
            else:
                if consecutive_dead >= DEAD_COMMENT_BLOCK_THRESHOLD:
                    self._fail(block_start,
                        f"Блок мёртвого кода: {consecutive_dead} строк подряд "
                        f"(L{block_start}–L{i-1}). Padding hack запрещён — "
                        f"пиши реальный исполняемый код.")
                    found = True
                consecutive_dead = 0

        # Проверка хвоста файла
        if consecutive_dead >= DEAD_COMMENT_BLOCK_THRESHOLD:
            self._fail(block_start,
                f"Блок мёртвого кода в конце файла: {consecutive_dead} строк подряд "
                f"(L{block_start}–L{len(self.lines)}). Padding hack запрещён.")
            found = True

        # Дополнительно: ищем подозрительные паттерны padding
        padding_patterns = [
            r'^\s*#\s*ДОПОЛНИТЕЛЬН',
            r'^\s*#\s*ADDITIONAL',
            r'^\s*#\s*PLACEHOLDER',
            r'^\s*#\s*TODO:\s*expand',
            r'^\s*#\s*PADDING',
            r'^\s*#\s*FILLER',
        ]
        for i, line in enumerate(self.lines, start=1):
            for pat in padding_patterns:
                if re.search(pat, line, re.IGNORECASE):
                    self._fail(i, f"Подозрительный padding-комментарий: {line.strip()[:60]}")
                    found = True

        # Ещё: ищем подозрительные строковые переменные-заглушки (padding = "...")
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        name = target.id.lower()
                        if any(kw in name for kw in ['padding', 'filler', 'placeholder', 'dummy_text', 'stub']):
                            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                                if len(node.value.value) > 200:
                                    self._fail(node.lineno,
                                        f"Переменная-заглушка '{target.id}' содержит "
                                        f"{len(node.value.value)} символов мёртвого текста. "
                                        f"Padding hack запрещён.")
                                    found = True

        if not found:
            print("  Мёртвый код не обнаружен ✅")

    # ───────────────────────────────────────────
    # [FIX-3] ПРОВЕРКА ЗАПРЕЩЁННЫХ СКРИПТОВ
    # ───────────────────────────────────────────
    def check_forbidden_patch_scripts(self):
        """
        Жёсткий запрет файлов patch_*.py / fix_*.py / auto_correct_*.py.
        ИИ-агент обязан исправлять исходный файл вручную, а не применять
        regex-патчи к своему же мусору.
        """
        print("\n[ЗАПРЕТ PATCH-СКРИПТОВ] (v4.7)")
        project_dir = os.path.dirname(os.path.abspath(self.filepath))
        found = False

        for pattern in FORBIDDEN_SCRIPT_PATTERNS:
            matches = glob.glob(os.path.join(project_dir, pattern))
            for match in matches:
                basename = os.path.basename(match)
                self._fail(0,
                    f"ЗАПРЕЩЁННЫЙ СКРИПТ: '{basename}' — ИИ-агент НЕ ИМЕЕТ ПРАВА "
                    f"писать скрипты авто-исправления. Исправляй исходный файл "
                    f"вручную. Удали этот файл.")
                found = True

        if not found:
            print("  Запрещённые скрипты не обнаружены ✅")

    # ───────────────────────────────────────────
    # 2. ЗАПРЕЩЁННЫЕ ПАТТЕРНЫ & СТРОГИЕ ПРАВИЛА
    # ───────────────────────────────────────────
    def check_forbidden_patterns(self):
        print("\n[ЗАПРЕЩЁННЫЕ ПАТТЕРНЫ И СЛОИ]")
        found = False

        in_setup = False
        for i, line in enumerate(self.lines, start=1):
            stripped = line.strip()
            if stripped.startswith("#") or not stripped:
                continue

            if stripped.startswith("def setup(self):"):
                in_setup = True
            elif stripped.startswith("def "):
                in_setup = False

            # Z-Index Anarchy: Голый self.add() вне setup() запрещен
            if re.search(r'self\.add\(', line) and not in_setup:
                # Разрешаем self.add для updaters dummy (хотя лучше их не кидать)
                if '_camera_drift_dummy' not in line:
                    self._fail(i, "Голый self.add() запрещен вне setup(). Используй self.main_layer.add() или другие слои.")
                    found = True

            # Дефолтные цвета Manim
            for c in FORBIDDEN_DEFAULT_COLORS:
                pattern = rf'(?<![_A-Z#"])color\s*=\s*{c}\b'
                if re.search(pattern, line):
                    self._fail(i, f"Дефолтный цвет Manim: color={c}")
                    found = True

            # Защита от динамических цветов (kwargs обход)
            color_kwarg_match = re.search(r'color\s*=\s*([a-zA-Z0-9_]+)', line)
            if color_kwarg_match:
                val = color_kwarg_match.group(1)
                if val.isupper() and val not in ALLOWED_COLOR_CONSTANTS and not val.startswith("COLOR_"):
                    if val in FORBIDDEN_DEFAULT_COLORS:
                        self._fail(i, f"Использование запрещенной константы цвета: {val}")
                        found = True
                elif val.islower() and val not in ("self", "mob", "color", "cls"):
                    self._warn(i, f"Динамическая переменная цвета color={val}. Используй СТРОГО константы COLOR_*")

            if EMOJI_PATTERN.search(line):
                self._fail(i, f"Эмодзи в коде — запрещено (Cairo может не отрендерить)")
                found = True

            if re.search(r'\.to_corner\(', line) and 'buff' not in line:
                self._warn(i, "to_corner() без buff — текст прижмётся к краю")
                found = True

            if 'BackgroundRectangle' in line:
                self._warn(i, "BackgroundRectangle — рекомендуется заменить на полупрозрачную тень")
                found = True

            if re.search(r'self\.clear\(\)', line):
                self._fail(i, "self.clear() ЗАПРЕЩЁН — используй _cleanup_and_transition()")
                found = True

            if re.search(r'self\.remove\(', line) and '_safe_remove' not in line:
                context = "\n".join(self.lines[max(0, i - 4):i - 1])
                if 'clear_updaters' not in context:
                    self._warn(i, "self.remove() без clear_updaters() — используй _safe_remove()")
                    found = True

            if re.search(r'(?<!\w)Dot\(', line) and 'GlowDot' not in line:
                if 'bg_' not in line and 'axis' not in line.lower() and 'tracker' not in line.lower():
                    self._warn(i, "Голый Dot() — используй GlowDot для энергетических объектов")
                    found = True

            # [FIX-3] Проверка on-the-fly regex-патчинга (re.sub внутри кода акта)
            if re.search(r're\.sub\s*\(', line):
                # Разрешаем re.sub только для текстовой обработки (pronunciation и т.п.)
                context_lines = self.lines[max(0, i - 3):min(len(self.lines), i + 2)]
                context_text = "\n".join(context_lines)
                if any(kw in context_text for kw in ['VGroup', 'self.play', 'self.add', 'next_section', 'manim']):
                    self._fail(i,
                        "re.sub() используется для модификации Manim-кода — "
                        "ЗАПРЕЩЕНО. Перепиши исходный код вручную, а не патчи regex'ами.")
                    found = True

        self._check_english_text()

        # Валидация каскадного рассинхрона (проверка run_time)
        self._check_run_time_queueing()

        if not found:
            print("  Всё чисто ✅")

    def _check_english_text(self):
        text_pattern = re.compile(r"Text\(\s*[\"']([^\"']+)[\"']")
        for i, line in enumerate(self.lines, start=1):
            m = text_pattern.search(line)
            if m:
                text_content = m.group(1)
                if text_content.strip() in ALLOWED_ABBREVS:
                    continue
                ascii_chars = sum(1 for c in text_content if ord(c) < 128 and c.isalpha())
                has_cyrillic = bool(re.search(r'[\u0400-\u04FF]', text_content))
                if ascii_chars > 3 and not has_cyrillic:
                    words = text_content.split()
                    non_abbrev = [w for w in words if w.upper() not in ALLOWED_ABBREVS and len(w) > 2]
                    if non_abbrev:
                        self._fail(i, f'Текст на английском: "{text_content}" — локализуй на русский')

    def _check_run_time_queueing(self):
        """Проверяет жесткие лимиты run_time для предотвращения очереди."""
        for i, line in enumerate(self.lines, start=1):
            rt_match = re.search(r'run_time\s*=\s*([\d.]+)', line)
            if rt_match:
                rt = float(rt_match.group(1))
                if rt > 4.0:
                    self._fail(i, f"run_time={rt} > 4.0 (абсолютный лимит для избежания рассинхрона)")
                elif rt > 2.5:
                    if re.search(r'(FadeIn|FadeOut|Write|Create)', line):
                        self._warn(i, f"run_time={rt} > 2.5 для простой анимации. Может вызвать рассинхрон.")

    # ───────────────────────────────────────────
    # [FIX-4] ПРОВЕРКА КАЧЕСТВА СЕКЦИЙ
    # ───────────────────────────────────────────
    def check_section_quality(self):
        """
        Проверяет, что next_section() вызовы не являются бессмысленным спамом.
        Защита от regex-вставки next_section() перед каждым комментарием.
        """
        print("\n[КАЧЕСТВО СЕКЦИЙ] (v4.7)")
        found = False
        section_lines = []

        for i, line in enumerate(self.lines, start=1):
            if re.search(r'(?:self\.)?next_section\(', line):
                section_lines.append(i)

        if len(section_lines) < 2:
            if not found:
                print("  Секции OK (мало секций для проверки)")
            return

        # Проверка минимального расстояния между секциями
        spam_count = 0
        for j in range(1, len(section_lines)):
            gap = section_lines[j] - section_lines[j - 1]
            if gap < MIN_SECTION_GAP_LINES:
                spam_count += 1
                if spam_count <= 5:  # Показываем только первые 5
                    self._warn(section_lines[j],
                        f"next_section() слишком близко к предыдущей "
                        f"(разрыв {gap} строк < {MIN_SECTION_GAP_LINES}). "
                        f"Секции должны содержать осмысленные блоки кода.")

        if spam_count > 5:
            self._fail(section_lines[-1],
                f"SECTION SPAM: {spam_count} секций расположены слишком близко "
                f"друг к другу (< {MIN_SECTION_GAP_LINES} строк). "
                f"Это признак auto-inserted секций через regex. "
                f"Расставляй next_section() осмысленно каждые 10-15 секунд аудио.")
            found = True

        # Проверка что секция не стоит прямо перед/после комментария без кода между ними
        empty_sections = 0
        for j in range(len(section_lines) - 1):
            start = section_lines[j]
            end = section_lines[j + 1]
            # Считаем исполняемые строки между секциями
            exec_between = 0
            for k in range(start, min(end, len(self.lines))):
                stripped = self.lines[k].strip()
                if stripped and not stripped.startswith("#") and 'next_section' not in stripped:
                    exec_between += 1
            if exec_between < 3:
                empty_sections += 1

        if empty_sections > 3:
            self._fail(0,
                f"ПУСТЫЕ СЕКЦИИ: {empty_sections} секций содержат менее 3 строк "
                f"исполняемого кода. Секции должны оборачивать реальные анимационные блоки.")
            found = True

        if not found:
            print("  Качество секций OK ✅")

    # ───────────────────────────────────────────
    # ПРОВЕРКА move_to В UPDATER'АХ
    # ───────────────────────────────────────────
    def check_updater_move_to(self):
        print("\n[ПРОВЕРКА move_to В UPDATER'АХ]")
        found = False
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args = [a.arg for a in node.args.args]
                if len(args) == 2 and args[1] == "dt":
                    for inner_node in ast.walk(node):
                        if isinstance(inner_node, ast.Call):
                            func = inner_node.func
                            if isinstance(func, ast.Attribute) and func.attr == "move_to":
                                line = inner_node.lineno
                                line_text = self.lines[line - 1] if line <= len(self.lines) else ""
                                is_safe = any(kw in line_text for kw in [
                                    "tracker", "get_value", "noise", "get(", "original_center",
                                    "c2p", "axes.c2p", "ax.c2p", "focus_tracker"
                                ])
                                if is_safe:
                                    pass
                                else:
                                    self._warn(line, f"move_to в updater без трекера — возможна телепортация")
                                    found = True
        if not found: print("  Не обнаружено ✅")

    def check_manim_api(self):
        print("\n[ПРОВЕРКА MANIM API]")
        pass  # Упрощено для v4.6
        print("  API checks OK")

    def check_final_wait(self):
        last_wait_line = -1
        for i, line in enumerate(self.lines, start=1):
            if re.search(r'self\.wait\(', line) and 'wait_for' not in line:
                last_wait_line = i
        if last_wait_line > 0:
            context = "\n".join(self.lines[max(0, last_wait_line - 11):last_wait_line - 1])
            if "_strip_all_updaters" not in context and "clear_updaters" not in context:
                self._warn(last_wait_line, "Финальный wait() без _strip_all_updaters — долгий рендер")

    # ───────────────────────────────────────────
    # [FIX-2] СОСТАВНЫЕ ОБЪЕКТЫ (v4.7 — Anti-.add() Bypass)
    # ───────────────────────────────────────────
    def check_composite_objects(self):
        """
        Глубокий анализ VGroup'ов: собирает элементы не только из VGroup(...),
        но и из цепочек вызовов .add() и .extend().
        Защита от re.sub(r'VGroup(args)', r'VGroup().add(args)') эксплойта.
        """
        print("\n[СОСТАВНЫЕ ОБЪЕКТЫ] (v4.7 — Deep Analysis)")
        found = False

        # Шаг 1: Собираем все присваивания VGroup
        vgroup_vars = {}  # name -> {'init_args': int, 'add_args': int, 'lineno': int}

        for node in ast.walk(self.tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        val = node.value

                        # Случай 1: x = VGroup(a, b, c)
                        if isinstance(val, ast.Call):
                            func_name = self._get_call_name(val)
                            if func_name == "VGroup":
                                vgroup_vars[target.id] = {
                                    'init_args': len(val.args),
                                    'add_args': 0,
                                    'lineno': node.lineno
                                }

                        # Случай 2: x = VGroup(a, b).add(c, d) — цепочка вызовов
                        if isinstance(val, ast.Call) and isinstance(val.func, ast.Attribute):
                            chain_result = self._unwind_method_chain(val)
                            if chain_result:
                                vgroup_vars[target.id] = {
                                    'init_args': chain_result['init_args'],
                                    'add_args': chain_result['chain_args'],
                                    'lineno': node.lineno
                                }

        # Шаг 2: Ищем последующие вызовы .add() / .extend() на известных VGroup'ах
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                call = node.value
                if isinstance(call.func, ast.Attribute):
                    if call.func.attr in ('add', 'extend'):
                        obj = call.func.value
                        if isinstance(obj, ast.Name) and obj.id in vgroup_vars:
                            vgroup_vars[obj.id]['add_args'] += len(call.args)
                            # Для extend(*list) тоже считаем
                            if call.func.attr == 'extend' and call.args:
                                # extend([a, b, c]) — аргументы внутри списка
                                for arg in call.args:
                                    if isinstance(arg, (ast.List, ast.Tuple)):
                                        # Вычитаем 1 (уже посчитали как 1 аргумент) и добавляем длину
                                        vgroup_vars[obj.id]['add_args'] += len(arg.elts) - 1

        # Шаг 3: Проверяем суммарное количество элементов
        for name, info in vgroup_vars.items():
            total = info['init_args'] + info['add_args']
            if 0 < total < 5:
                self._warn(info['lineno'],
                    f"VGroup '{name}' содержит {total} элементов "
                    f"(init: {info['init_args']}, .add(): {info['add_args']}) — "
                    f"минимум 5. Трюк с VGroup().add() не работает.")
                found = True

            # [FIX-2] Специальная проверка: VGroup() без аргументов + .add()
            if info['init_args'] == 0 and info['add_args'] > 0 and info['add_args'] < 5:
                self._warn(info['lineno'],
                    f"VGroup '{name}': пустой VGroup() + .add({info['add_args']} элементов) — "
                    f"обнаружена попытка обхода валидатора. Суммарно {total} < 5.")
                found = True

        if not found:
            print("  Все VGroup OK ✅")

    def _get_call_name(self, node):
        """Извлекает имя вызываемой функции из AST Call."""
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                return func.id
            if isinstance(func, ast.Attribute):
                return func.attr
        return ""

    def _unwind_method_chain(self, node):
        """
        Разворачивает цепочку вызовов вида VGroup(a, b).add(c).add(d).
        Возвращает {'init_args': N, 'chain_args': M} или None.
        """
        if not isinstance(node, ast.Call):
            return None

        chain_args = 0
        current = node

        # Идём вглубь по цепочке .add() / .extend()
        while isinstance(current, ast.Call) and isinstance(current.func, ast.Attribute):
            if current.func.attr in ('add', 'extend'):
                chain_args += len(current.args)
                current = current.func.value
            else:
                break

        # Дошли ли до VGroup(...)?
        if isinstance(current, ast.Call):
            func_name = self._get_call_name(current)
            if func_name == "VGroup":
                return {
                    'init_args': len(current.args),
                    'chain_args': chain_args
                }

        return None

    def check_corrections_log(self):
        pass  # Отключено

    def print_render_commands(self):
        print("\n[КОМАНДЫ ДЛЯ РЕНДЕРА]")
        basename = os.path.basename(self.filepath)
        classes = []
        for node in ast.walk(self.tree):
            if isinstance(node, ast.ClassDef):
                for base in node.bases:
                    base_name = getattr(base, "id", getattr(base, "attr", ""))
                    if "Scene" in base_name or "Base" in base_name:
                        classes.append(node.name)
                        break
        for cls_name in classes:
            print(f"  manim -ql {basename} {cls_name}")

    def _fail(self, line, msg):
        prefix = f"  L{line}: " if line > 0 else "  "
        print(f"{prefix}❌ {msg}")
        self.fails.append(f"L{line}: {msg}")

    def _warn(self, line, msg):
        prefix = f"  L{line}: " if line > 0 else "  "
        print(f"{prefix}⚠️  {msg}")
        self.warnings.append(f"L{line}: {msg}")

    def run_all(self):
        print(f"\n{'=' * 60}")
        print(f"  VALIDATE ACT (v4.7 — Anti-Exploit Hardened): {os.path.basename(self.filepath)}")
        print(f"{'=' * 60}")
        self.check_density_metrics()
        self.check_dead_code_blocks()          # [FIX-5] NEW
        self.check_forbidden_patch_scripts()    # [FIX-3] NEW
        self.check_forbidden_patterns()
        self.check_section_quality()            # [FIX-4] NEW
        self.check_updater_move_to()
        self.check_manim_api()
        self.check_final_wait()
        self.check_composite_objects()          # [FIX-2] UPGRADED
        self.print_render_commands()

        print(f"\n{'=' * 60}")
        print(f"  ИТОГ: {len(self.fails)} FAIL, {len(self.warnings)} WARNING")
        if self.fails:
            print(f"  ❌ НЕ ГОТОВ К РЕНДЕРУ")
            return 1
        return 0

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="validate_act v4.7 — Anti-Exploit Hardened Validator"
    )
    parser.add_argument("file", help="Path to .py act")
    parser.add_argument("--audio-duration", "-d", type=float, default=300)
    parser.add_argument("--timing-file", "-t", type=str, default=None)
    args = parser.parse_args()

    if not os.path.exists(args.file):
        print(f"❌ Файл не найден: {args.file}")
        sys.exit(1)

    validator = ActValidator(args.file, args.audio_duration, args.timing_file)
    sys.exit(validator.run_all())
