"""
manim_utils_v4_5.py — v4.5 (Immutable Core)
Утилиты для Manim Production Architect с интеграцией Mega-Features:
- Z-Index Lock (Аппаратные слои)
- VRAM Kill-Switch (pynvml)
- Semantic Camera (Поверх дрейфа)
- Terminal HUD (System Override)
- Dedicated B-Roll Player
- Синхронизация: n-grams, Phonetic Map, Absolute Frame Drift
"""

import json
import numpy as np
import gc
import os
import sys
from manim import *

# ═══════════════════════════════════════════════
# Инициализация pynvml (VRAM Kill-Switch)
# ═══════════════════════════════════════════════
HAS_NVML = False
try:
    import pynvml
    pynvml.nvmlInit()
    HAS_NVML = True
    print("[SYSTEM] pynvml initialized. RTX 3070 Ti VRAM tracker active.")
except ImportError:
    print("[WARNING] pynvml not installed. VRAM kill-switch disabled.")
except Exception as e:
    print(f"[WARNING] pynvml init failed: {e}")

# ═══════════════════════════════════════════════
# Опциональный плеер видео для B-Roll
# ═══════════════════════════════════════════════
# VideoMobject не входит в ядро Manim — он поставляется плагином.
# Если плагин не установлен, play_broll() деградирует до статичной заглушки.
try:
    from manim import VideoMobject  # type: ignore
    HAS_VIDEO_MOBJECT = True
except ImportError:
    VideoMobject = None
    HAS_VIDEO_MOBJECT = False
    print("[WARNING] VideoMobject недоступен. play_broll() будет использовать заглушку.")

# ═══════════════════════════════════════════════
# 1. Глобальная конфигурация
# ═══════════════════════════════════════════════
config.background_color = "#0F0F0F"
config.pixel_width = 2560
config.pixel_height = 1440
config.frame_rate = 60
Text.set_default(font="Inter")
MathTex.set_default(color=WHITE)

VISUAL_CENTER = DOWN * 0.5

# ═══════════════════════════════════════════════
# 2. Айдентика — палитра
# ═══════════════════════════════════════════════
COLOR_BG = "#0F0F0F"
COLOR_GOLD = "#D4AF37"
COLOR_HEAT = "#FF0060"
COLOR_NEON = "#FF3DDD"
COLOR_COLD = "#3D5AFE"
COLOR_DARK_GOLD = "#8B6914"
COLOR_DEEP_BLUE = "#1A1A2E"

# Новые спектры v4.6 (Данные, Безопасность, Валидация)
COLOR_CYAN = "#00FFFF"
COLOR_CYAN_SOFT = "#80FFFF"
COLOR_TURQUOISE = "#08E8DE"
COLOR_TURQUOISE_SOFT = "#8AEAE2"
COLOR_NEON_GREEN = "#2CFF05"
COLOR_GREEN_SOFT = "#99FF80"

PHONETIC_MAP = {
    "smtj": ["эс эм ти джи", "эсмтж", "эс эм ти джей", "smtj"],
    "3dsoc": ["три дэ сок", "три дэ эс оу си", "3dsoc"],
    "cmos": ["кмос", "симос", "си мос", "cmos"],
    "p-бит": ["п-бит", "п бит", "пи бит", "пи-бит"]
}

# ═══════════════════════════════════════════════
# Физика хаоса и шума
# ═══════════════════════════════════════════════
class ValueNoise:
    def __init__(self, seed=None):
        rng = np.random.RandomState(seed)
        self.values = rng.uniform(-1, 1, 1000)

    def get(self, t):
        idx = int(t) % len(self.values)
        next_idx = (idx + 1) % len(self.values)
        fract = t - int(t)
        smooth_fract = fract * fract * (3 - 2 * fract)
        return self.values[idx] * (1 - smooth_fract) + self.values[next_idx] * smooth_fract

class SmoothJitterModifier:
    def __init__(self, amplitude=0.03, speed=1.5):
        self.amplitude = amplitude
        self.speed = speed
        self.noise_x = ValueNoise()
        self.noise_y = ValueNoise(seed=np.random.randint(0, 10000))
        self.t = 0.0

    def update(self, dt):
        self.t += dt * self.speed
        dx = self.noise_x.get(self.t) * self.amplitude
        dy = self.noise_y.get(self.t) * self.amplitude
        return np.array([dx, dy, 0])

# ═══════════════════════════════════════════════
# Визуальные примитивы и геометрия
# ═══════════════════════════════════════════════
class GlowDot(VGroup):
    """Светящаяся точка: ядро + затухающие слои свечения."""
    def __init__(self, radius=0.1, color=COLOR_NEON, glow_factor=2.0, layers=4, **kwargs):
        super().__init__(**kwargs)
        self.core = Dot(radius=radius, color=WHITE)
        self.glow_layers = VGroup()
        for i in range(layers):
            alpha = 1.0 - (i / layers)
            layer_radius = radius + (i * radius * glow_factor)
            layer = Dot(radius=layer_radius, color=color, fill_opacity=alpha * 0.3)
            layer.set_stroke(width=0)
            self.glow_layers.add(layer)
        self.add(self.glow_layers, self.core)


def check_intersection(m1, m2):
    """Грубая проверка пересечения bounding box'ов двух Mobject'ов."""
    c1, d1 = m1.get_center(), m1.get_dimensions()
    c2, d2 = m2.get_center(), m2.get_dimensions()
    overlap_x = abs(c1[0] - c2[0]) * 2 < (d1[0] + d2[0])
    overlap_y = abs(c1[1] - c2[1]) * 2 < (d1[1] + d2[1])
    return overlap_x and overlap_y


def _levenshtein(s1, s2):
    """Расстояние Левенштейна между двумя строками (нечёткий fallback wait_for)."""
    if len(s1) < len(s2):
        return _levenshtein(s2, s1)
    if len(s2) == 0:
        return len(s1)
    prev_row = list(range(len(s2) + 1))
    for i, c1 in enumerate(s1):
        curr_row = [i + 1]
        for j, c2 in enumerate(s2):
            insertions = prev_row[j + 1] + 1
            deletions = curr_row[j] + 1
            substitutions = prev_row[j] + (c1 != c2)
            curr_row.append(min(insertions, deletions, substitutions))
        prev_row = curr_row
    return prev_row[-1]


# ═══════════════════════════════════════════════
# 3. Утилиты таймингов (N-Grams & Phonetics)
# ═══════════════════════════════════════════════
def get_timing_data(json_path):
    with open(json_path, 'r', encoding='utf-8') as f:
        return json.load(f)

def get_audio_duration(timing_data):
    if not timing_data:
        return 0.0
    return timing_data[-1].get("end", 0.0)

# ═══════════════════════════════════════════════
# 4. Кибернетический HUD (System Override)
# ═══════════════════════════════════════════════
class TerminalLog(VGroup):
    """Дискретный терминальный лог для ZONE_FOOTER."""
    def __init__(self, topic="SYSTEM", **kwargs):
        super().__init__(**kwargs)
        self.max_lines = 5
        self.lines_data = []
        
        self.pool = [
            f"> INITIALIZING {topic.upper()}...",
            "> DETECTING THERMAL ANOMALY...",
            "> BYPASSING NEUMANN_BOTTLENECK... [SUCCESS]",
            "> SYSTEM OVERRIDE: ACTIVE",
            "> COMPILING TENSOR_V4...",
            "> SYNCING CLOCK DOMAINS...",
            f"> {topic.upper()} INTEGRATION ALIGNED",
            "> VRAM ALLOCATION... STABLE",
            "> QUANTUM FLUCTUATION DETECTED"
        ]
        
        # Контейнер для строк
        self.text_group = VGroup()
        self.add(self.text_group)
        self._last_update_time = 0.0
        self._seed = np.random.randint(0, 10000)
    
    def autonomous_update(self, dt, current_time):
        """Дискретное обновление раз в 1.0 - 2.5 сек."""
        if current_time - self._last_update_time > np.random.uniform(1.0, 2.5):
            self._last_update_time = current_time
            new_text = str(np.random.choice(self.pool))
            color = str(np.random.choice([COLOR_NEON, COLOR_GOLD, WHITE], p=[0.2, 0.2, 0.6]))
            
            self.lines_data.append((new_text, color))
            if len(self.lines_data) > self.max_lines:
                self.lines_data.pop(0)
                
            new_group = VGroup()
            for i, (text, col) in enumerate(self.lines_data):
                t_mob = Text(text, font="JetBrains Mono", font_size=16, color=col)
                # Выравнивание снизу вверх
                y_pos = (i - self.max_lines) * 0.3
                t_mob.move_to([0, y_pos, 0]).align_to(ORIGIN, LEFT)
                new_group.add(t_mob)
            
            # Позиционируем всю группу в ZONE_FOOTER (внизу экрана слева)
            new_group.to_corner(DL, buff=0.5)
            self.text_group.become(new_group)


# ═══════════════════════════════════════════════
# 5. BaseActScene (2D — MovingCameraScene)
# ═══════════════════════════════════════════════
class BaseActScene(MovingCameraScene):
    camera_drift_enabled = True
    camera_drift_amplitude_x = 0.5
    camera_drift_amplitude_y = 0.3
    camera_drift_speed_x = 0.1
    camera_drift_speed_y = 0.08

    def setup(self):
        super().setup()
        np.random.seed(42) # Детерминизм рендера v4.5
        
        self.timing_data = []
        self.audio_start_time = 0.0
        self._is_lagging = False # Флаг для Catch-Up механики

        # --- Z-Index Lock (Аппаратные слои) ---
        self.bg_layer = VGroup().set_z_index(-10)
        self.broll_layer = VGroup().set_z_index(-5)
        self.main_layer = VGroup().set_z_index(0)
        self.hud_layer = VGroup().set_z_index(10)
        self.add(self.bg_layer, self.broll_layer, self.main_layer, self.hud_layer)

        # Контейнеры фона
        self.bg_elements = VGroup()
        self.ambient_particles = VGroup()
        self.bg_layer.add(self.bg_elements, self.ambient_particles)

        # Реактивный модификатор фона (Виньетка)
        self.current_mood = "calm"
        self._mood_params = {"amplitude_mult": 1.0, "speed_mult": 1.0, "pulse_max": 0.4}
        
        self.bg_modifier = VGroup().set_z_index(-50)
        num_vignette_layers = 10
        for i in range(num_vignette_layers):
            layer_opacity = 0.05 * (i / num_vignette_layers) # max opacity 0.05 per layer
            rect = RoundedRectangle(
                corner_radius=1.0 + i * 0.2, 
                width=14.22 - i * 0.4, 
                height=8 - i * 0.4
            )
            rect.set_stroke(width=20, color=BLACK, opacity=layer_opacity)
            self.bg_modifier.add(rect)
            
        self.bg_layer.add(self.bg_modifier)

        # --- Semantic Camera & Drift ---
        self.focus_tracker = Dot(ORIGIN, radius=0).set_opacity(0)
        self.add(self.focus_tracker)

        if self.camera_drift_enabled:
            self._camera_drift_dummy = Mobject()
            amp_x = self.camera_drift_amplitude_x
            amp_y = self.camera_drift_amplitude_y
            spd_x = self.camera_drift_speed_x
            spd_y = self.camera_drift_speed_y
            
            def _drift(m, dt):
                t = self.renderer.time
                base_pos = self.focus_tracker.get_center()
                drift_offset = np.array([
                    np.sin(t * spd_x) * amp_x,
                    np.cos(t * spd_y) * amp_y,
                    0
                ])
                self.camera.frame.move_to(base_pos + drift_offset)
                
            self._camera_drift_dummy.add_updater(_drift)
            self.add(self._camera_drift_dummy)

    # ───────────────────────────────────────────
    # Ambient-эффекты и Фоны
    # ───────────────────────────────────────────
    def _add_ambient(self, mob, amplitude=0.03, speed=1.5):
        jitter = SmoothJitterModifier(amplitude=amplitude, speed=speed)
        original_center = mob.get_center().copy()
        def updater(m, dt):
            delta = jitter.update(dt)
            m.move_to(original_center + delta)
        mob.add_updater(updater)
        return updater

    def _add_pulsate(self, mob, min_opacity=0.7, max_opacity=1.0, period=1.5):
        tracker = ValueTracker(0)
        def updater(m, dt):
            tracker.increment_value(dt)
            t = tracker.get_value()
            alpha = (np.sin(t * 2 * PI / period) + 1) / 2
            m.set_opacity(min_opacity + alpha * (max_opacity - min_opacity))
        mob.add_updater(updater)
        return updater

    def _create_dynamic_background(self, theme="default"):
        """Создаёт тематический фон акта (7 встроенных тем). Живёт в bg_layer."""
        # Очистка предыдущего фона (in-place: контейнер закреплён в bg_layer)
        for mob in self.bg_elements:
            mob.clear_updaters()
        if self.bg_elements.submobjects:
            self.bg_elements.remove(*self.bg_elements.submobjects)

        if theme == "nano":
            grid = NumberPlane(
                x_range=[-15, 15, 1], y_range=[-10, 10, 1],
                background_line_style={"stroke_color": WHITE, "stroke_width": 0.5, "stroke_opacity": 0.015},
                faded_line_style={"stroke_color": WHITE, "stroke_width": 0.25, "stroke_opacity": 0.005},
                axis_config={"stroke_color": WHITE, "stroke_width": 0.5, "stroke_opacity": 0.01},
            ).set_z_index(-100)
            self.bg_elements.add(grid)

        elif theme == "thermo":
            for i in range(5):
                curve = FunctionGraph(
                    lambda x, i=i: np.sin(x / 2 + i) * 2,
                    color=COLOR_HEAT, stroke_opacity=0.05, stroke_width=20,
                ).shift(DOWN * i * 0.5).set_z_index(-100)
                self._add_ambient(curve, amplitude=0.5, speed=0.2)
                self.bg_elements.add(curve)

        elif theme == "quantum":
            for _ in range(40):
                dot = Dot(radius=np.random.uniform(0.01, 0.03), color=WHITE, fill_opacity=0.1)
                dot.move_to([np.random.uniform(-7, 7), np.random.uniform(-4, 4), 0])
                dot.set_z_index(-100)
                self._add_ambient(dot, amplitude=0.5, speed=0.5)
                self.bg_elements.add(dot)

        elif theme == "compute":
            for col in range(15):
                x = (col - 7) * 1.0
                for row in range(8):
                    y = (row - 4) * 1.0
                    char = Text(
                        str(np.random.randint(0, 2)),
                        font_size=14, color=COLOR_NEON, font="JetBrains Mono",
                    ).move_to([x, y, 0]).set_opacity(np.random.uniform(0.02, 0.08)).set_z_index(-100)
                    self._add_ambient(char, amplitude=0.1, speed=np.random.uniform(0.3, 0.8))
                    self._add_pulsate(char, min_opacity=0.02, max_opacity=0.1, period=np.random.uniform(2, 6))
                    self.bg_elements.add(char)

        elif theme == "energy":
            for i in range(6):
                r = 1.0 + i * 0.8
                ring = Circle(radius=r, color=COLOR_GOLD, stroke_width=1, stroke_opacity=0.05).set_z_index(-100)
                self._add_pulsate(ring, min_opacity=0.02, max_opacity=0.08, period=2.0 + i * 0.5)
                self._add_ambient(ring, amplitude=0.1, speed=0.15)
                self.bg_elements.add(ring)

        elif theme == "magnetics":
            for x in np.linspace(-6, 6, 9):
                for y in np.linspace(-3.5, 3.5, 5):
                    arr = Arrow(
                        ORIGIN, UP * 0.3, buff=0,
                        color=COLOR_COLD, stroke_width=1, max_tip_length_to_length_ratio=0.3,
                    ).move_to([x, y, 0]).set_opacity(0.06).set_z_index(-100)
                    self._add_ambient(arr, amplitude=0.08, speed=0.2)
                    self.bg_elements.add(arr)

        elif theme == "materials":
            for x in np.linspace(-5, 5, 8):
                for y in np.linspace(-3, 3, 5):
                    node = Dot(radius=0.03, color=COLOR_GOLD, fill_opacity=0.08).move_to([x, y, 0]).set_z_index(-100)
                    self._add_ambient(node, amplitude=0.06, speed=np.random.uniform(0.5, 1.5))
                    self.bg_elements.add(node)
            nodes = list(self.bg_elements)
            for i, n1 in enumerate(nodes):
                for n2 in nodes[i + 1:]:
                    dist = np.linalg.norm(n1.get_center() - n2.get_center())
                    if dist < 1.6:
                        bond = Line(
                            n1.get_center(), n2.get_center(),
                            color=COLOR_GOLD, stroke_width=0.5, stroke_opacity=0.04,
                        ).set_z_index(-101)
                        self.bg_elements.add(bond)

        self._spawn_ambient_particles()

    def _spawn_ambient_particles(self):
        """Обязательный слой GlowDot-частиц для глубины. Живёт в bg_layer."""
        for mob in self.ambient_particles:
            mob.clear_updaters()
        if self.ambient_particles.submobjects:
            self.ambient_particles.remove(*self.ambient_particles.submobjects)
        for _ in range(25):
            p = GlowDot(radius=np.random.uniform(0.01, 0.03), color=COLOR_NEON, layers=2)
            p.move_to([np.random.uniform(-7, 7), np.random.uniform(-4, 4), 0])
            p.set_z_index(-95)
            p.set_opacity(np.random.uniform(0.1, 0.3))
            self._add_ambient(p, amplitude=0.2, speed=np.random.uniform(0.2, 0.8))
            self._add_pulsate(p, min_opacity=0.1, max_opacity=0.4, period=np.random.uniform(2, 5))
            self.ambient_particles.add(p)

    def set_bg_mood(self, mood, **kwargs):
        if mood == self.current_mood and not kwargs:
            return
        self.current_mood = mood

        target_color = BLACK
        target_opacity = 0.0

        if mood == "heat":
            target_color = COLOR_HEAT
            target_opacity = 0.15
        elif mood == "cold":
            target_color = COLOR_COLD
            target_opacity = 0.15
        elif mood == "tension":
            target_color = COLOR_NEON
            target_opacity = 0.1
        elif mood == "chaos":
            target_color = WHITE
            target_opacity = 0.1
        elif mood == "calm":
            target_color = BLACK
            target_opacity = 0.0
        elif mood == "neon":
            target_color = COLOR_NEON
            target_opacity = 0.08
        elif mood == "dark":
            target_color = COLOR_DEEP_BLUE
            target_opacity = 0.2
        elif mood == "jitter":
            target_color = COLOR_GOLD
            target_opacity = 0.1
        elif mood == "flow":
            target_color = COLOR_COLD
            target_opacity = 0.1
        elif mood == "thermo":
            target_color = COLOR_HEAT

        # bg_modifier есть только у 2D-сцены; 3D-сцена меняет лишь настроение фона
        animations = []
        if hasattr(self, 'bg_modifier'):
            animations.append(self.bg_modifier.animate.set_color(target_color))
        
        # Оповещаем активный фон о смене настроения и забираем анимации
        if hasattr(self, 'act_bg') and hasattr(self.act_bg, 'react_to_mood'):
            bg_anims = self.act_bg.react_to_mood(mood, target_color)
            if bg_anims:
                animations.extend(bg_anims)
                
        if animations:
            self.play(*animations, run_time=1.5)

    # ───────────────────────────────────────────
    # Семантическая камера
    # ───────────────────────────────────────────
    def set_camera_focus(self, mobject, run_time=1.5):
        """Плавное перемещение фокуса камеры."""
        if isinstance(mobject, (np.ndarray, list, tuple)):
            center = mobject
        else:
            center = mobject.get_center_of_mass() if hasattr(mobject, "get_center_of_mass") else mobject.get_center()
        self.play(
            self.focus_tracker.animate.move_to(center),
            run_time=run_time,
            rate_func=rate_functions.ease_in_out_sine
        )

    # ───────────────────────────────────────────
    # Terminal HUD
    # ───────────────────────────────────────────
    def start_hud(self, topic="SYSTEM"):
        """Запускает кибернетический HUD в ZONE_FOOTER."""
        self.hud_log = TerminalLog(topic=topic)
        self.hud_layer.add(self.hud_log)
        def _hud_updater(m, dt):
            m.autonomous_update(dt, self.renderer.time)
        self.hud_log.add_updater(_hud_updater)

    # ───────────────────────────────────────────
    # Smart B-Roll
    # ───────────────────────────────────────────
    def play_broll(self, mp4_filename, quote, duration):
        """Интегрирует оффлайн GLSL-футаж с центрированной цитатой."""
        path = os.path.join("broll_library", mp4_filename)
        if HAS_VIDEO_MOBJECT and os.path.exists(path):
            video_mob = VideoMobject(path)
            # В Manim OpenGL может понадобиться video_mob.play()
            self.broll_layer.add(video_mob)
        else:
            if not os.path.exists(path):
                print(f"[WARNING] B-Roll файл не найден: {path}. Используется заглушка.")
            else:
                print("[WARNING] VideoMobject недоступен. Используется заглушка B-Roll.")
            placeholder = Rectangle(width=16, height=9, color=COLOR_COLD, fill_opacity=0.3)
            self.broll_layer.add(placeholder)
            video_mob = placeholder
            
        quote_text = Text(quote, font="Inter", font_size=36, color=WHITE).set_z_index(5)
        self.broll_layer.add(quote_text)
        
        self.play(FadeIn(video_mob), Write(quote_text), run_time=1.5)
        self.wait(max(0, duration - 3.0))
        self.play(FadeOut(video_mob), FadeOut(quote_text), run_time=1.5)

    # ───────────────────────────────────────────
    # Аудио и синхронизация (N-Grams & Absolute Drift)
    # ───────────────────────────────────────────
    def init_audio(self, filename, timing_filename=None):
        self.add_sound(filename)
        if timing_filename:
            self.timing_data = get_timing_data(timing_filename)
        self.audio_start_time = self.renderer.time

    def wait_for(self, phrase, min_time=0.0):
        """Ищет n-грамму или слово ПОСЛЕ текущего абсолютного времени трека."""
        if not self.timing_data:
            self.wait(max(1.0, min_time))
            return

        current_audio_time = self.renderer.time - self.audio_start_time
        target_time = self._search_phrase(phrase, current_audio_time)

        if target_time >= 0:
            wait_duration = target_time - current_audio_time
            if wait_duration < 0:
                print(f"[CATCH-UP] Анимация отстала от аудио на {-wait_duration:.2f}с. Пропускаем wait().")
                self._is_lagging = True
                wait_duration = max(0.1, min_time)
            else:
                self._is_lagging = False
                wait_duration = max(wait_duration, max(0.1, min_time))
        else:
            print(f"[FALLBACK] Фраза '{phrase}' не найдена. Ожидание 1.5с.")
            wait_duration = max(1.5, max(0.1, min_time))
            self._is_lagging = False

        if wait_duration > 0:
            self.wait(wait_duration)

    def _search_phrase(self, phrase, current_time):
        """Поиск последовательности слов (n-gram) с учетом Phonetic Map."""
        phrase_clean = phrase.lower().strip()
        for p in ".,!?:;\"'()":
            phrase_clean = phrase_clean.replace(p, "")
            
        target_words = phrase_clean.split()
        if not target_words:
            return -1.0
            
        # Применяем Phonetic Map к первому слову для расширения поиска
        first_word = target_words[0]
        possible_first_words = [first_word]
        if first_word in PHONETIC_MAP:
            possible_first_words.extend(PHONETIC_MAP[first_word])
            
        # Поиск по JSON
        for i, w in enumerate(self.timing_data):
            w_start = w.get("start", 0)
            if w_start <= current_time + 0.1:
                continue
                
            w_text = w.get("word", "").lower().strip()
            for p in ".,!?:;\"'()":
                w_text = w_text.replace(p, "")
                
            # Проверяем, совпадает ли первое слово (или его фонетические аналоги)
            match_first = any(w_text == pw or pw in w_text for pw in possible_first_words)
            
            if match_first:
                # Если фраза из одного слова - успех
                if len(target_words) == 1:
                    return w_start
                    
                # Иначе проверяем следующие слова (n-gram)
                full_match = True
                for j in range(1, len(target_words)):
                    if i + j >= len(self.timing_data):
                        full_match = False
                        break
                    next_w_text = self.timing_data[i+j].get("word", "").lower()
                    if target_words[j] not in next_w_text:
                        full_match = False
                        break
                
                if full_match:
                    return w_start

        # Нечёткий fallback (опечатки Whisper): Левенштейн ≤ 2 по первому слову.
        # Срабатывает только для односложных якорей, чтобы не ловить ложные n-граммы.
        if len(target_words) == 1 and len(first_word) >= 4:
            for w in self.timing_data:
                w_start = w.get("start", 0)
                if w_start <= current_time + 0.1:
                    continue
                w_text = w.get("word", "").lower().strip()
                for p in ".,!?:;\"'()":
                    w_text = w_text.replace(p, "")
                if w_text and _levenshtein(w_text, first_word) <= 2:
                    print(f"[FUZZY] '{phrase}' ≈ '{w_text}' (Левенштейн ≤ 2).")
                    return w_start
        return -1.0

    def _adaptive_run_time(self, phrase_duration, min_rt=0.5, max_rt=2.5):
        if self._is_lagging:
            return min_rt # Жестко ужимаем если есть отставание
        return min_rt + (max_rt - min_rt) * min(phrase_duration / 5.0, 1.0)

    # ───────────────────────────────────────────
    # Лейаут
    # ───────────────────────────────────────────
    def _ensure_no_overlap(self, new_obj, existing_group, direction=UP, buff=0.3):
        """Автосдвиг new_obj, если его bbox пересекается с объектами группы."""
        if existing_group is None:
            return
        for existing in existing_group:
            if check_intersection(new_obj, existing):
                new_obj.next_to(existing, direction, buff=buff)

    # ───────────────────────────────────────────
    # Очистка и транзиции (Memory Kill-Switch)
    # ───────────────────────────────────────────
    def _strip_all_updaters(self):
        for mob in self.mobjects:
            mob.clear_updaters()
            if hasattr(mob, 'submobjects'):
                for sub in mob.submobjects:
                    sub.clear_updaters()

    def _safe_remove(self, *mobs):
        for mob in mobs:
            mob.clear_updaters()
            if hasattr(mob, 'submobjects'):
                for sub in mob.submobjects:
                    sub.clear_updaters()
        self.remove(*mobs)

    def _cleanup_and_transition(self, objects_to_remove):
        animations = []
        for obj in objects_to_remove:
            obj.clear_updaters()
            animations.append(FadeOut(obj))

        if animations:
            self.play(AnimationGroup(*animations, lag_ratio=0.1), run_time=1.5)
            
        # VRAM Kill-Switch & GC
        gc.collect()
        if HAS_NVML:
            try:
                handle = pynvml.nvmlDeviceGetHandleByIndex(0)
                info = pynvml.nvmlDeviceGetMemoryInfo(handle)
                used_gb = info.used / (1024**3)
                print(f"[TELEMETRY] VRAM Used: {used_gb:.2f} GB")
                # Лимит для 8GB RTX 3070 Ti -> 7.5 GB
                if used_gb > 7.5:
                    print("\n[CRITICAL ERROR] MEMORY_LEAK_DETECTED. VRAM > 7.5GB!")
                    print("Оптимизируйте глубину VGroup и используйте _safe_remove().")
                    sys.exit(1)
            except Exception as e:
                print(f"[TELEMETRY ERROR] {e}")

    def play_act_intro(self, act_num_str, act_title):
        """Проигрывает кинематографичное интро акта перед началом аудио."""
        # Убедимся, что фон установлен
        self.set_bg_mood("calm")
        
        t1 = Text(act_num_str, font_size=70, font="Consolas", color=COLOR_CYAN)
        t2 = Text(act_title, font_size=40, font="Consolas", color=COLOR_CYAN_SOFT)
        
        group = VGroup(t1, t2).arrange(DOWN, buff=0.8)
        
        # Эффект глитча/появления
        self.play(FadeIn(group, shift=UP*0.5, scale=1.1), run_time=2.0, rate_func=rate_functions.ease_out_sine)
        
        # Легкое пульсирование
        self.play(t1.animate.set_color(WHITE), run_time=0.5)
        self.play(t1.animate.set_color(COLOR_CYAN), run_time=0.5)
        
        self.wait(1.5)
        
        # Растворение
        self.play(
            group.animate.shift(UP * 0.5).scale(0.9).set_opacity(0),
            run_time=1.5,
            rate_func=rate_functions.ease_in_sine
        )
        self.wait(0.5)


# ═══════════════════════════════════════════════
# 6. BaseAct3DScene (ThreeDScene)
# ═══════════════════════════════════════════════
class BaseAct3DScene(ThreeDScene):
    camera_drift_enabled = True

    def setup(self):
        super().setup()
        np.random.seed(42)
        
        self.timing_data = []
        self.audio_start_time = 0.0
        self._is_lagging = False

        self.bg_layer = VGroup().set_z_index(-10)
        self.broll_layer = VGroup().set_z_index(-5)
        self.main_layer = VGroup().set_z_index(0)
        self.hud_layer = VGroup().set_z_index(10)
        self.add(self.bg_layer, self.broll_layer, self.main_layer, self.hud_layer)

        self.focus_tracker = Dot(ORIGIN, radius=0).set_opacity(0)
        self.add(self.focus_tracker)

        if self.camera_drift_enabled:
            self._camera_drift_dummy = Mobject()
            def _drift_3d(m, dt):
                t = self.renderer.time
                base_center = self.focus_tracker.get_center()
                # 3D drift update
                self.camera.frame_center[0] = base_center[0] + np.sin(t * 0.1) * 0.5
                self.camera.frame_center[1] = base_center[1] + np.cos(t * 0.08) * 0.3
                self.camera.frame_center[2] = base_center[2]
            self._camera_drift_dummy.add_updater(_drift_3d)
            self.add(self._camera_drift_dummy)

    # Делегируем общие методы
    init_audio = BaseActScene.init_audio
    wait_for = BaseActScene.wait_for
    _search_phrase = BaseActScene._search_phrase
    _adaptive_run_time = BaseActScene._adaptive_run_time
    _strip_all_updaters = BaseActScene._strip_all_updaters
    _safe_remove = BaseActScene._safe_remove
    _cleanup_and_transition = BaseActScene._cleanup_and_transition
    set_camera_focus = BaseActScene.set_camera_focus
    start_hud = BaseActScene.start_hud
    play_broll = BaseActScene.play_broll
    play_act_intro = BaseActScene.play_act_intro
    set_bg_mood = BaseActScene.set_bg_mood
    _add_ambient = BaseActScene._add_ambient
    _add_pulsate = BaseActScene._add_pulsate
    _ensure_no_overlap = BaseActScene._ensure_no_overlap
