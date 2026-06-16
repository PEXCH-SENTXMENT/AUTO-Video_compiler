"""
manim_utils.py — v4.0
Утилиты для Manim Production Architect.
Два базовых класса: BaseActScene (2D) и BaseAct3DScene (3D).
"""

import json
import numpy as np
from manim import *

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

# ═══════════════════════════════════════════════
# 3. Утилиты таймингов
# ═══════════════════════════════════════════════
def get_timing_data(json_path):
    """Загружает JSON с таймингами слов из Whisper."""
    with open(json_path, 'r', encoding='utf-8') as f:
        return json.load(f)

def get_audio_duration(timing_data):
    """Возвращает длительность аудио (время конца последнего слова)."""
    if not timing_data:
        return 0.0
    return timing_data[-1].get("end", 0.0)

# ═══════════════════════════════════════════════
# 4. Физика хаоса и шума
# ═══════════════════════════════════════════════
class ValueNoise:
    """1D шум на базе Hermite-интерполяции для микровибраций."""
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
    """Класс-обёртка для плавного 2D-шума позиции."""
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
# 5. Графические примитивы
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

# ═══════════════════════════════════════════════
# 6. Нечёткое сравнение строк (Левенштейн)
# ═══════════════════════════════════════════════
def _levenshtein(s1, s2):
    """Расстояние Левенштейна между двумя строками."""
    if len(s1) < len(s2):
        return _levenshtein(s2, s1)
    if len(s2) == 0:
        return len(s1)
    prev_row = range(len(s2) + 1)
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
# 7. Вспомогательные функции
# ═══════════════════════════════════════════════
def check_intersection(m1, m2):
    """Грубая проверка пересечения bounding box'ов двух Mobject'ов."""
    c1, d1 = m1.get_center(), m1.get_dimensions()
    c2, d2 = m2.get_center(), m2.get_dimensions()
    overlap_x = abs(c1[0] - c2[0]) * 2 < (d1[0] + d2[0])
    overlap_y = abs(c1[1] - c2[1]) * 2 < (d1[1] + d2[1])
    return overlap_x and overlap_y

# ═══════════════════════════════════════════════
# 8. BaseActScene (2D — MovingCameraScene)
# ═══════════════════════════════════════════════
class BaseActScene(MovingCameraScene):
    """
    Базовый класс для 2D-актов (Cairo рендерер).
    Наследует MovingCameraScene для поддержки камера-дрейфа.
    Для 3D-актов используй BaseAct3DScene.
    """

    # --- Параметры камера-дрейфа (переопределяемые) ---
    camera_drift_enabled = True
    camera_drift_amplitude_x = 0.5
    camera_drift_amplitude_y = 0.3
    camera_drift_speed_x = 0.1
    camera_drift_speed_y = 0.08

    def setup(self):
        super().setup()
        self.timing_data = []
        self.audio_start_time = 0.0
        self.bg_elements = VGroup()
        self.ambient_particles = VGroup()
        self.current_mood = "calm"
        self._mood_params = {"amplitude_mult": 1.0, "speed_mult": 1.0, "pulse_max": 0.4}

        # Реактивный модификатор фона
        self.bg_modifier = Rectangle(width=30, height=20, color=BLACK, fill_opacity=0).set_z_index(-90)
        self.add(self.bg_modifier)

        # Камера-дрейф (автоматический, отключаемый)
        if self.camera_drift_enabled:
            self._camera_drift_dummy = Mobject()
            amp_x = self.camera_drift_amplitude_x
            amp_y = self.camera_drift_amplitude_y
            spd_x = self.camera_drift_speed_x
            spd_y = self.camera_drift_speed_y
            def _drift(m, dt):
                t = self.renderer.time
                self.camera.frame.move_to([
                    np.sin(t * spd_x) * amp_x,
                    np.cos(t * spd_y) * amp_y,
                    0
                ])
            self._camera_drift_dummy.add_updater(_drift)
            self.add(self._camera_drift_dummy)

    # ───────────────────────────────────────────
    # Аудио и синхронизация
    # ───────────────────────────────────────────
    def init_audio(self, filename, timing_filename=None):
        """Загрузка аудио и таймингов. Вызывать ПОСЛЕ заставки."""
        self.add_sound(filename)
        if timing_filename:
            self.timing_data = get_timing_data(timing_filename)
        self.audio_start_time = self.renderer.time

    def wait_for(self, word, occurrence=1, min_time=0.0):
        """
        v4.0 wait_for: Ищет слово ПОСЛЕ текущего времени.
        3 уровня fallback:
          1. Точное совпадение (подстрока)
          2. Нечёткое совпадение (Левенштейн ≤ 2)
          3. Временной fallback (2.0 сек)
        """
        if not self.timing_data:
            self.wait(max(1.0, min_time))
            return

        current_audio_time = self.renderer.time - self.audio_start_time
        word_clean = word.lower().strip()
        for p in ".,!?:;\"'()":
            word_clean = word_clean.replace(p, "")

        # --- Уровень 1: Точное совпадение ---
        target_time = self._search_word(word_clean, current_audio_time, occurrence, exact=True)

        # --- Уровень 2: Нечёткое совпадение (Левенштейн ≤ 2) ---
        if target_time < 0:
            target_time = self._search_word(word_clean, current_audio_time, occurrence, exact=False)
            if target_time >= 0:
                print(f"[FUZZY] Слово '{word}' найдено нечётко после t={current_audio_time:.1f}")

        # --- Уровень 3: Fallback ---
        if target_time >= 0:
            wait_duration = max(target_time - current_audio_time, min_time)
        else:
            print(f"[FALLBACK] Слово '{word}' (occur={occurrence}) не найдено после t={current_audio_time:.1f}. Ожидание 2.0с.")
            wait_duration = max(2.0, min_time)

        if wait_duration > 0:
            self.wait(wait_duration)

    def _search_word(self, word_clean, current_time, occurrence, exact=True):
        """Внутренний поиск слова в timing_data."""
        found_count = 0
        for w in self.timing_data:
            w_start = w.get("start", 0)
            if w_start <= current_time + 0.1:
                continue

            w_text = w.get("word", "").lower().strip()
            for p in ".,!?:;\"'()":
                w_text = w_text.replace(p, "")

            if exact:
                match = word_clean in w_text
            else:
                match = _levenshtein(word_clean, w_text) <= 2 and len(word_clean) >= 3

            if match:
                found_count += 1
                if found_count == occurrence:
                    return w_start
        return -1.0

    # ───────────────────────────────────────────
    # Тематические фоны (7+ тем)
    # ───────────────────────────────────────────
    def _create_dynamic_background(self, theme="default"):
        """Создаёт тематический фон для акта. 7 встроенных тем."""
        # Очистка предыдущего фона
        for mob in self.bg_elements:
            mob.clear_updaters()
        self.remove(self.bg_elements)
        self.bg_elements = VGroup()

        if theme == "nano":
            # Точечная нано-решётка с микро-дрейфом
            grid = NumberPlane(
                x_range=[-15, 15, 1], y_range=[-10, 10, 1],
                background_line_style={"stroke_color": WHITE, "stroke_width": 0.5, "stroke_opacity": 0.015},
                faded_line_style={"stroke_color": WHITE, "stroke_width": 0.25, "stroke_opacity": 0.005},
                axis_config={"stroke_color": WHITE, "stroke_width": 0.5, "stroke_opacity": 0.01}
            ).set_z_index(-100)
            self.bg_elements.add(grid)

        elif theme == "thermo":
            # Градиентные тепловые волны
            for i in range(5):
                curve = FunctionGraph(
                    lambda x, i=i: np.sin(x / 2 + i) * 2,
                    color=COLOR_HEAT, stroke_opacity=0.05, stroke_width=20
                ).shift(DOWN * i * 0.5).set_z_index(-100)
                self._add_ambient(curve, amplitude=0.5, speed=0.2)
                self.bg_elements.add(curve)

        elif theme == "quantum":
            # Мерцающие квантовые точки
            for _ in range(40):
                dot = Dot(radius=np.random.uniform(0.01, 0.03), color=WHITE, fill_opacity=0.1)
                dot.move_to([np.random.uniform(-7, 7), np.random.uniform(-4, 4), 0])
                dot.set_z_index(-100)
                self._add_ambient(dot, amplitude=0.5, speed=0.5)
                self.bg_elements.add(dot)

        elif theme == "compute":
            # Бегущие биты (вертикальные столбцы цифр, а-ля «Матрица»)
            for col in range(15):
                x = (col - 7) * 1.0
                for row in range(8):
                    y = (row - 4) * 1.0
                    char = Text(
                        str(np.random.randint(0, 2)),
                        font_size=14, color=COLOR_NEON, font="JetBrains Mono"
                    ).move_to([x, y, 0]).set_opacity(np.random.uniform(0.02, 0.08)).set_z_index(-100)
                    self._add_ambient(char, amplitude=0.1, speed=np.random.uniform(0.3, 0.8))
                    self._add_pulsate(char, min_opacity=0.02, max_opacity=0.1, period=np.random.uniform(2, 6))
                    self.bg_elements.add(char)

        elif theme == "energy":
            # Пульсирующие изолинии потенциала
            for i in range(6):
                r = 1.0 + i * 0.8
                ring = Circle(radius=r, color=COLOR_GOLD, stroke_width=1, stroke_opacity=0.05).set_z_index(-100)
                self._add_pulsate(ring, min_opacity=0.02, max_opacity=0.08, period=2.0 + i * 0.5)
                self._add_ambient(ring, amplitude=0.1, speed=0.15)
                self.bg_elements.add(ring)

        elif theme == "magnetics":
            # Тихое векторное поле из маленьких стрелок
            for x in np.linspace(-6, 6, 9):
                for y in np.linspace(-3.5, 3.5, 5):
                    arr = Arrow(
                        ORIGIN, UP * 0.3, buff=0,
                        color=COLOR_COLD, stroke_width=1, max_tip_length_to_length_ratio=0.3
                    ).move_to([x, y, 0]).set_opacity(0.06).set_z_index(-100)
                    self._add_ambient(arr, amplitude=0.08, speed=0.2)
                    self.bg_elements.add(arr)

        elif theme == "materials":
            # Кристаллическая решётка с вибрацией узлов
            for x in np.linspace(-5, 5, 8):
                for y in np.linspace(-3, 3, 5):
                    node = Dot(radius=0.03, color=COLOR_GOLD, fill_opacity=0.08).move_to([x, y, 0]).set_z_index(-100)
                    self._add_ambient(node, amplitude=0.06, speed=np.random.uniform(0.5, 1.5))
                    self.bg_elements.add(node)
            # Связи между соседними узлами
            nodes = list(self.bg_elements)
            for i, n1 in enumerate(nodes):
                for n2 in nodes[i + 1:]:
                    dist = np.linalg.norm(n1.get_center() - n2.get_center())
                    if dist < 1.6:
                        bond = Line(
                            n1.get_center(), n2.get_center(),
                            color=COLOR_GOLD, stroke_width=0.5, stroke_opacity=0.04
                        ).set_z_index(-101)
                        self.bg_elements.add(bond)

        self.add(self.bg_elements)
        self._spawn_ambient_particles()

    def _spawn_ambient_particles(self):
        """Обязательный слой GlowDot частиц для глубины."""
        for mob in self.ambient_particles:
            mob.clear_updaters()
        self.remove(self.ambient_particles)
        self.ambient_particles = VGroup()
        for _ in range(25):
            p = GlowDot(radius=np.random.uniform(0.01, 0.03), color=COLOR_NEON, layers=2)
            p.move_to([np.random.uniform(-7, 7), np.random.uniform(-4, 4), 0])
            p.set_z_index(-95)
            p.set_opacity(np.random.uniform(0.1, 0.3))
            self._add_ambient(p, amplitude=0.2, speed=np.random.uniform(0.2, 0.8))
            self._add_pulsate(p, min_opacity=0.1, max_opacity=0.4, period=np.random.uniform(2, 5))
            self.ambient_particles.add(p)
        self.add(self.ambient_particles)

    # ───────────────────────────────────────────
    # Реактивный фон (расширенный)
    # ───────────────────────────────────────────
    def set_bg_mood(self, mood, **kwargs):
        """
        Реактивный модификатор фона v4.5.
        Меняет: цвет/opacity прямоугольника + амплитуду/скорость ambient-частиц + эффекты.
        """
        if mood == self.current_mood and not kwargs:
            return
        self.current_mood = mood

        target_color = BLACK
        target_opacity = 0.0
        amp_mult = 1.0
        spd_mult = 1.0
        pulse_max = 0.4

        if mood == "heat":
            target_color = COLOR_HEAT
            target_opacity = 0.15
            amp_mult = 1.3
            spd_mult = 1.3
            pulse_max = 0.6
        elif mood == "cold":
            target_color = COLOR_COLD
            target_opacity = 0.15
            amp_mult = 0.5
            spd_mult = 0.5
            pulse_max = 0.25
        elif mood == "tension":
            target_color = COLOR_NEON
            target_opacity = 0.1
            amp_mult = 1.5
            spd_mult = 1.8
            pulse_max = 0.5
        elif mood == "chaos":
            target_color = WHITE
            target_opacity = 0.1
            amp_mult = 2.0
            spd_mult = 2.5
            pulse_max = 0.7
        elif mood == "calm":
            target_color = BLACK
            target_opacity = 0.0
            amp_mult = 1.0
            spd_mult = 1.0
            pulse_max = 0.4
        elif mood == "neon":
            target_color = COLOR_NEON
            target_opacity = 0.08
            amp_mult = 1.2
            spd_mult = 1.2
            pulse_max = 0.5
        elif mood == "dark":
            target_color = COLOR_DEEP_BLUE
            target_opacity = 0.2
            amp_mult = 0.7
            spd_mult = 0.7
            pulse_max = 0.3
        elif mood == "jitter":
            target_color = COLOR_GOLD
            target_opacity = 0.1
            amp_mult = 2.5
            spd_mult = 3.0
            pulse_max = 0.8
        elif mood == "void":
            target_color = COLOR_BG
            target_opacity = 0.95
            amp_mult = 0.1
            spd_mult = 0.1
            pulse_max = 0.1
        elif mood == "flow":
            target_color = COLOR_COLD
            target_opacity = 0.1
            amp_mult = 0.5
            spd_mult = 2.0
            pulse_max = 0.5
        elif mood == "strobe":
            target_color = COLOR_HEAT
            target_opacity = 0.3
            amp_mult = 1.5
            spd_mult = 2.0
            pulse_max = 0.9
        elif mood == "echo":
            target_color = COLOR_NEON
            target_opacity = 0.15
            amp_mult = 1.2
            spd_mult = 1.5
            pulse_max = 0.6

        self._mood_params = {"amplitude_mult": amp_mult, "speed_mult": spd_mult, "pulse_max": pulse_max}
        self._mood_params.update(kwargs)

        # Анимируем фон
        self.play(
            self.bg_modifier.animate.set_fill(color=target_color, opacity=target_opacity),
            run_time=1.5
        )

        # Искры для chaos
        if mood == "chaos":
            sparks = VGroup()
            for _ in range(10):
                spark = GlowDot(radius=0.05, color=WHITE, layers=2)
                spark.move_to([np.random.uniform(-5, 5), np.random.uniform(-3, 3), 0])
                spark.set_z_index(5)
                sparks.add(spark)
            self.play(
                *[Flash(s, color=WHITE, line_length=0.2, num_lines=6, run_time=0.5) for s in sparks],
                run_time=0.5
            )

    # ───────────────────────────────────────────
    # Ambient-эффекты
    # ───────────────────────────────────────────
    def _add_ambient(self, mob, amplitude=0.03, speed=1.5):
        """Добавляет микровибрацию (jitter) к Mobject."""
        jitter = SmoothJitterModifier(amplitude=amplitude, speed=speed)
        original_center = mob.get_center().copy()

        def updater(m, dt):
            delta = jitter.update(dt)
            m.move_to(original_center + delta)

        mob.add_updater(updater)
        return updater

    def _add_pulsate(self, mob, min_opacity=0.7, max_opacity=1.0, period=1.5):
        """Пульсация opacity для энергетических объектов."""
        tracker = ValueTracker(0)

        def updater(m, dt):
            tracker.increment_value(dt)
            t = tracker.get_value()
            alpha = (np.sin(t * 2 * PI / period) + 1) / 2
            m.set_opacity(min_opacity + alpha * (max_opacity - min_opacity))

        mob.add_updater(updater)
        return updater

    def _adaptive_run_time(self, phrase_duration, min_rt=0.5, max_rt=2.5):
        """Адаптивный run_time привязанный к длительности фразы."""
        return min_rt + (max_rt - min_rt) * min(phrase_duration / 5.0, 1.0)

    # ───────────────────────────────────────────
    # Верстка и overlap
    # ───────────────────────────────────────────
    def _ensure_no_overlap(self, new_obj, existing_group, direction=UP, buff=0.3):
        """Автосдвиг, если bounding box'ы пересекаются."""
        if existing_group is None:
            return
        for existing in existing_group:
            if check_intersection(new_obj, existing):
                new_obj.next_to(existing, direction, buff=buff)

    # ───────────────────────────────────────────
    # Очистка и транзиции
    # ───────────────────────────────────────────
    def _strip_all_updaters(self):
        """
        Снимает ВСЕ updater'ы со ВСЕХ объектов в сцене.
        Вызывать перед финальным self.wait() для оптимизации рендера.
        """
        for mob in self.mobjects:
            mob.clear_updaters()
            if hasattr(mob, 'submobjects'):
                for sub in mob.submobjects:
                    sub.clear_updaters()

    def _safe_remove(self, *mobs):
        """
        Безопасное удаление: clear_updaters → remove.
        ВСЕГДА использовать вместо self.remove().
        """
        for mob in mobs:
            mob.clear_updaters()
            if hasattr(mob, 'submobjects'):
                for sub in mob.submobjects:
                    sub.clear_updaters()
        self.remove(*mobs)

    def _cleanup_and_transition(self, objects_to_remove):
        """Снимает updater'ы и делает FadeOut с lag_ratio."""
        animations = []
        for obj in objects_to_remove:
            obj.clear_updaters()
            if hasattr(obj, 'submobjects'):
                for sub in obj.submobjects:
                    sub.clear_updaters()
            animations.append(FadeOut(obj))

        if animations:
            self.play(AnimationGroup(*animations, lag_ratio=0.1), run_time=1.5)


# ═══════════════════════════════════════════════
# 9. BaseAct3DScene (ThreeDScene)
# ═══════════════════════════════════════════════
class BaseAct3DScene(ThreeDScene):
    """
    Базовый класс для 3D-актов (с Surface, Arrow3D, ThreeDAxes и т.д.).
    Используй ТОЛЬКО когда акт содержит реальную 3D-графику.
    """

    camera_drift_enabled = True

    def setup(self):
        super().setup()
        self.timing_data = []
        self.audio_start_time = 0.0
        self.bg_elements = VGroup()
        self.ambient_particles = VGroup()
        self.current_mood = "calm"
        self._mood_params = {"amplitude_mult": 1.0, "speed_mult": 1.0, "pulse_max": 0.4}
        self.bg_modifier = Rectangle(width=30, height=20, color=BLACK, fill_opacity=0).set_z_index(-90)
        self.add(self.bg_modifier)

        # Камера-дрейф для 3D (через frame_center)
        if self.camera_drift_enabled:
            self._camera_drift_dummy = Mobject()
            def _drift_3d(m, dt):
                t = self.renderer.time
                self.camera.frame_center[0] = np.sin(t * 0.1) * 0.5
                self.camera.frame_center[1] = np.cos(t * 0.08) * 0.3
            self._camera_drift_dummy.add_updater(_drift_3d)
            self.add(self._camera_drift_dummy)

    # --- Делегируем все общие методы из BaseActScene ---
    # (Чтобы не дублировать код, копируем те же методы)
    init_audio = BaseActScene.init_audio
    wait_for = BaseActScene.wait_for
    _search_word = BaseActScene._search_word
    _create_dynamic_background = BaseActScene._create_dynamic_background
    _spawn_ambient_particles = BaseActScene._spawn_ambient_particles
    set_bg_mood = BaseActScene.set_bg_mood
    _add_ambient = BaseActScene._add_ambient
    _add_pulsate = BaseActScene._add_pulsate
    _adaptive_run_time = BaseActScene._adaptive_run_time
    _ensure_no_overlap = BaseActScene._ensure_no_overlap
    _strip_all_updaters = BaseActScene._strip_all_updaters
    _safe_remove = BaseActScene._safe_remove
    _cleanup_and_transition = BaseActScene._cleanup_and_transition
