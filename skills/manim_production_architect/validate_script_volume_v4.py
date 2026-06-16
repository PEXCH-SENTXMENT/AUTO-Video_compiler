import sys
import io
import os
import re

# Принудительная установка кодировки UTF-8 для вывода в консоль
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

class ScriptValidator:
    def __init__(self, filepath):
        self.filepath = filepath
        self.content = ""
        self.word_count = 0
        self.visual_count = 0
        self.ambient_count = 0
        self.formula_count = 0
        self.theme_count = 0
        self.syntax_errors = []

    def load(self):
        if not os.path.exists(self.filepath):
            print(f"[ERROR] Файл {self.filepath} не найден.")
            return False
        with open(self.filepath, 'r', encoding='utf-8') as f:
            self.content = f.read()
        return True

    def validate(self):
        visual_tags = re.findall(r'\[ВИЗУАЛ:.*?\]', self.content)
        ambient_tags = re.findall(r'\[AMBIENT:.*?\]', self.content)
        self.visual_count = len(set(visual_tags))
        self.ambient_count = len(set(ambient_tags))
        self.formula_count = len(re.findall(r'\[ФОРМУЛА', self.content))
        self.theme_count = len(re.findall(r'\[ФОНОВАЯ_ТЕМА:', self.content))

        # Модуль контроля разнообразия AMBIENT
        ambient_keys = []
        ambient_behaviors = []
        for tag in ambient_tags:
            # Парсинг ключа и поведения
            key_match = re.search(r'\[AMBIENT:\s*"([^"]+)"', tag)
            beh_match = re.search(r'Специфическое поведение:\s*"([^"]+)"', tag)
            
            if key_match and beh_match:
                ambient_keys.append(key_match.group(1))
                ambient_behaviors.append(beh_match.group(1).strip())
            else:
                self.syntax_errors.append(f"Некорректный синтаксис AMBIENT: {tag}")
                
        from collections import Counter
        beh_counts = Counter(ambient_behaviors)
        duplicates = [beh for beh, count in beh_counts.items() if count > 1]
        for dup in duplicates:
            self.syntax_errors.append(f'ДУБЛЬ ПОВЕДЕНИЯ: "{dup}". Каждое специфическое поведение AMBIENT должно быть абсолютно уникальным.')
            
        key_counts = Counter(ambient_keys)
        for key, count in key_counts.items():
            if count > 4:
                self.syntax_errors.append(f'ЗЛОУПОТРЕБЛЕНИЕ КЛЮЧОМ: AMBIENT-ключ "{key}" использован {count} раз. Разнообразьте атмосферу (максимум 4 одинаковых ключа на акт).')

        # Проверка на спам тегами подряд и строгая валидация синтаксиса
        consecutive_tags = 0
        self.spam_detected = False
        lines = self.content.split('\n')
        for i, line in enumerate(lines):
            line = line.strip()
            if not line:
                continue
            if line.startswith('[ВИЗУАЛ:'):
                consecutive_tags += 1
                if consecutive_tags > 2:
                    self.spam_detected = True
                
                # Строгая валидация тега ВИЗУАЛ
                types = ["СТРУКТУРА", "ФОРМУЛА → ДЕКОМПОЗИЦИЯ", "ФОРМУЛА → СБОРКА", "ТАБЛИЦА → СЦЕНА", "АНАЛОГИЯ", "ГРАФИК", "ПРОЦЕСС", "СРАВНЕНИЕ", "ТРАНСФОРМАЦИЯ", "МАСШТАБ", "СЕТЬ", "МАТРИЦА", "ВЫДЕЛЕНИЕ", "ТОПОЛОГИЯ", "ЭМИССИЯ", "КЛАСТЕРИЗАЦИЯ"]
                type_found = any(line.startswith(f"[ВИЗУАЛ: {t}") or line.startswith(f"[ВИЗУАЛ:{t}") for t in types)
                color_found = "COLOR_" in line
                meaning_found = re.search(r'\|\s*СМЫСЛ:', line)
                trigger_found = re.search(r'\|\s*ТРИГГЕР:\s*".+"', line)
                
                errors = []
                if not type_found:
                    errors.append("Не найден разрешенный тип из каталога 16 сцен")
                if not color_found:
                    errors.append("Отсутствует указание цвета (COLOR_...)")
                if not meaning_found:
                    errors.append("Отсутствует блок | СМЫСЛ:")
                if not trigger_found:
                    errors.append('Отсутствует блок | ТРИГГЕР: "..."')
                
                if errors:
                    self.syntax_errors.append(f"Строка {i+1}: Тег ВИЗУАЛ написан с ошибками: {', '.join(errors)}")
                    
            elif line.startswith('[AMBIENT:'):
                consecutive_tags += 1
                if consecutive_tags > 2:
                    self.spam_detected = True
            elif not line.startswith(('#', '*', '---', '[ФОНОВАЯ_ТЕМА:', '[SCENE_TRANSITION]')):
                consecutive_tags = 0

        # Извлечение чистого текста диктора
        lines = self.content.split('\n')
        spoken_lines = []
        for line in lines:
            line = line.strip()
            if not line:
                continue
            if line.startswith(('#', '[', '*', '---')):
                continue
            spoken_lines.append(line)

        spoken_text = ' '.join(spoken_lines)
        words = re.findall(r'\b[а-яА-Яa-zA-Z0-9-]+\b', spoken_text)
        import math
        sentences = [s for s in re.split(r'[.!?]+', spoken_text) if s.strip()]
        sentence_count = len(sentences)
        self.word_count = len(words)

        required_visual = math.ceil(self.word_count / 20.0)
        required_ambient = math.ceil(required_visual / 4.0)

        passed = True
        print(f"=== Проверка {os.path.basename(self.filepath)} ===")
        print(f"Статистика: Слов = {self.word_count}, Предложений = {sentence_count}")
        
        if self.word_count < 750:
            print(f"[FAILED] Объем текста: {self.word_count} слов (Требуется >= 750)")
            passed = False
        else:
            print(f"[OK] Объем текста: {self.word_count} слов")

        if self.spam_detected:
            print(f"[FAILED] Обнаружен спам тегами: более 2 тегов подряд без текста.")
            passed = False
            
        if self.syntax_errors:
            for err in self.syntax_errors:
                print(f"[FAILED] {err}")
            passed = False

        if self.visual_count < required_visual:
            print(f"[FAILED] Теги [ВИЗУАЛ]: {self.visual_count} (Требуется >= {required_visual} на акт)")
            passed = False
        else:
            print(f"[OK] Теги [ВИЗУАЛ]: {self.visual_count}")

        if self.ambient_count < required_ambient:
            print(f"[FAILED] Теги [AMBIENT]: {self.ambient_count} (Требуется >= {required_ambient} на акт)")
            passed = False
        else:
            print(f"[OK] Теги [AMBIENT]: {self.ambient_count}")

        print("====================================")
        return passed

if __name__ == "__main__":
    if len(sys.argv) > 1:
        files = sys.argv[1:]
    else:
        files = [f for f in os.listdir('.') if re.match(r'Script_Act\d+\.md', f)]

    if not files:
        print("[ERROR] Файлы Script_ActN.md не найдены.")
        sys.exit(1)

    all_passed = True
    for f in sorted(files):
        validator = ScriptValidator(f)
        if validator.load():
            if not validator.validate():
                all_passed = False
        else:
            all_passed = False

    if not all_passed:
        print("\n[FATAL] ВАЛИДАЦИЯ ПРОВАЛЕНА. Запрещен переход к Фазе B.")
        sys.exit(1)
    else:
        print("\n[SUCCESS] ВСЕ АКТЫ ПРОШЛИ ВАЛИДАЦИЮ. Разрешен переход к Фазе B.")
        sys.exit(0)
