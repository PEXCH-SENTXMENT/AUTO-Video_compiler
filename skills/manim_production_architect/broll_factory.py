"""
broll_factory.py — Служебный скрипт для генерации B-Roll футажей (v4.5)

Этот скрипт работает СТРОГО на OpenGL (--renderer=opengl).
Он генерирует бесшовные математические 3D-лупы для использования в Фазе C.

Использование:
    manim -qk --renderer=opengl broll_factory.py MagneticWaves
    manim -qk --renderer=opengl broll_factory.py ThermalNoise
    manim -qk --renderer=opengl broll_factory.py DataRain

Сгенерированные файлы нужно вручную или скриптом скопировать в папку broll_library/ проекта.
"""

from manim import *
import numpy as np

# Айдентика v4.5
COLOR_BG = "#0F0F0F"
COLOR_GOLD = "#D4AF37"
COLOR_HEAT = "#FF0060"
COLOR_NEON = "#FF3DDD"
COLOR_COLD = "#3D5AFE"
COLOR_DEEP_BLUE = "#1A1A2E"

config.background_color = COLOR_BG

class BaseBRoll(ThreeDScene):
    """Базовый класс для всех B-Roll сцен с настройкой камеры."""
    def setup(self):
        super().setup()
        self.set_camera_orientation(phi=75 * DEGREES, theta=30 * DEGREES)
        # Освещение для 3D объектов в OpenGL
        if hasattr(self.camera, "light_source"):
            self.camera.light_source.move_to([5, 5, 5])

class MagneticWaves(BaseBRoll):
    """
    Абстрактные магнитные волны вероятности.
    Цвета: COLD -> NEON
    Луп: 10 секунд.
    """
    def construct(self):
        # Создаем параметрическую поверхность, которая эволюционирует во времени
        # Используем OpenGLSurface для быстрой отрисовки в OpenGL
        
        # Функция поверхности: волны, меняющиеся во времени t
        # Для бесшовного лупа используем sin(t + ...)
        
        surface = Surface(
            lambda u, v: np.array([
                u,
                v,
                0.5 * np.sin(u + 2 * PI * 0) * np.cos(v + 2 * PI * 0) # Начальное состояние
            ]),
            u_range=[-6, 6],
            v_range=[-4, 4],
            resolution=(40, 40),
            color=COLOR_COLD
        )
        
        # Добавляем градиент от синего к мадженте
        surface.set_style(fill_opacity=0.3, stroke_width=1, stroke_color=COLOR_NEON)
        self.add(surface)

        # Updater для бесшовного лупа (10 сек = 1 полный цикл)
        def update_surface(mob, dt):
            t = (self.renderer.time % 10.0) / 10.0 # t от 0 до 1
            # Интерполируем так, чтобы при t=1 волна возвращалась в начало
            phase = t * 2 * PI
            
            new_surface = Surface(
                lambda u, v: np.array([
                    u,
                    v,
                    0.8 * np.sin(u + phase) * np.cos(v + phase)
                ]),
                u_range=[-6, 6],
                v_range=[-4, 4],
                resolution=(40, 40)
            )
            mob.match_points(new_surface)

        surface.add_updater(update_surface)

        # Камера слегка вращается для динамики
        self.move_camera(theta=self.camera.get_theta() + PI/4, run_time=10, rate_func=linear)

class ThermalNoise(BaseBRoll):
    """
    Кипящие стохастические частицы для тепловых эффектов.
    Цвета: HEAT, DARK_GOLD
    Луп: 10 секунд.
    """
    def construct(self):
        self.set_camera_orientation(phi=60 * DEGREES, theta=45 * DEGREES)
        
        # Создаем облако точек (сотни сфер для OpenGL)
        dots = VGroup()
        for _ in range(300):
            dot = Sphere(radius=0.05, fill_color=COLOR_HEAT, fill_opacity=0.8)
            # Случайные стартовые координаты
            dot.start_pos = np.array([
                np.random.uniform(-5, 5),
                np.random.uniform(-5, 5),
                np.random.uniform(-2, 2)
            ])
            # Индивидуальная фаза и частота для псевдо-хаоса
            dot.phase_x = np.random.uniform(0, 2*PI)
            dot.phase_y = np.random.uniform(0, 2*PI)
            dot.phase_z = np.random.uniform(0, 2*PI)
            
            dot.move_to(dot.start_pos)
            dots.add(dot)

        self.add(dots)

        def update_noise(mob, dt):
            t = (self.renderer.time % 10.0) / 10.0
            phase = t * 2 * PI
            
            for dot in mob:
                # Движение по 3D-Лиссажу, замкнутое на 2*PI
                dx = 0.5 * np.sin(dot.phase_x + phase)
                dy = 0.5 * np.cos(dot.phase_y + phase)
                dz = 0.5 * np.sin(dot.phase_z + phase)
                dot.move_to(dot.start_pos + np.array([dx, dy, dz]))

        dots.add_updater(update_noise)
        self.move_camera(phi=75 * DEGREES, theta=self.camera.get_theta() - PI/4, run_time=10, rate_func=linear)

class DataRain(BaseBRoll):
    """
    Потоки золотых данных (Матрица стайл).
    Цвета: GOLD
    Луп: 10 секунд.
    """
    def construct(self):
        self.set_camera_orientation(phi=0, theta=-90 * DEGREES) # Почти 2D вид
        
        lines = VGroup()
        for x in np.linspace(-7, 7, 30):
            # Каждая линия падает с разной скоростью и фазой
            line = Line(UP*6, DOWN*6, stroke_color=COLOR_GOLD, stroke_width=2, stroke_opacity=0.3)
            # Добавляем "капли" (яркие отрезки)
            drop = Line(UP, DOWN, stroke_color=COLOR_GOLD, stroke_width=6)
            drop.x_pos = x
            drop.phase = np.random.uniform(0, 1)
            drop.speed = np.random.uniform(1.0, 2.0)
            
            group = VGroup(line, drop).move_to([x, 0, 0])
            lines.add(group)

        self.add(lines)

        def update_rain(mob, dt):
            t = self.renderer.time
            for group in mob:
                drop = group[1]
                # Вычисляем Y позицию (сброс сверху вниз)
                y = 6.0 - ((t * drop.speed + drop.phase * 10) % 12.0)
                drop.move_to([drop.x_pos, y, 0])

        lines.add_updater(update_rain)
        self.wait(10) # 10 секунд чистой симуляции без движения камеры
