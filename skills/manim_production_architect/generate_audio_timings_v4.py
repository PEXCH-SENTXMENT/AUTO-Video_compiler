import os
import json
import re
import argparse
import asyncio
import random
import string
import edge_tts
from pydub import AudioSegment
from faster_whisper import WhisperModel

# Настройки
VOICE = "ru-RU-DmitryNeural"
DICT_PATH = "pronunciation_dict.json"
TEMP_DIR = "temp_audio"

def load_dict():
    if os.path.exists(DICT_PATH):
        with open(DICT_PATH, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {}

def apply_dict(text, pron_dict):
    # Замена с учетом границ слов (опционально можно усложнить)
    for key, value in pron_dict.items():
        # Используем regex для точной замены слов, игнорируя регистр
        text = re.sub(r'(?i)\b' + re.escape(key) + r'\b', value, text)
    return text

async def generate_chunk(text, filename):
    communicate = edge_tts.Communicate(text, VOICE)
    await communicate.save(filename)

def transcribe_chunk(model, filename):
    segments, info = model.transcribe(filename, language="ru", word_timestamps=True)
    words = []
    for segment in segments:
        for word in segment.words:
            words.append({
                "word": word.word.strip(".,!?\"'-:;"),
                "start": word.start,
                "end": word.end,
                "probability": word.probability
            })
    return words

def parse_markdown(filepath):
    chunks = []
    with open(filepath, 'r', encoding='utf-8') as f:
        lines = f.readlines()
    
    is_scene_transition = False
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if line.startswith("#"):
            continue
        if line.startswith("[SCENE_TRANSITION]"):
            is_scene_transition = True
            continue
        if line.startswith("["):
            continue
        
        # Рандомизация пауз по новым требованиям (от 0 до 150 и от 25 до 150)
        pause_ms = random.randint(25, 150) if is_scene_transition else random.randint(0, 150)
        
        # Если это обычный текст - это наш чанк
        chunks.append({
            "text": line,
            "pause_before": pause_ms
        })
        is_scene_transition = False
        
    return chunks

async def process_act(act_file, model_size, report_file):
    print(f"=== Начинаем обработку {act_file} ===")
    act_name = os.path.splitext(os.path.basename(act_file))[0]
    out_audio = f"audio_{act_name}.mp3"
    out_timing = f"timing_{act_name}.json"
    
    pron_dict = load_dict()
    chunks = parse_markdown(act_file)
    print(f"Найдено {len(chunks)} текстовых блоков.")
    
    if not os.path.exists(TEMP_DIR):
        os.makedirs(TEMP_DIR)
        
    # 2. Инициализация Whisper (один раз на весь запуск)
    print(f"Загрузка модели Whisper ({model_size})...")
    import torch
    device = "cuda" if torch.cuda.is_available() else "cpu"
    compute_type = "float16" if device == "cuda" else "int8"
    whisper_model = WhisperModel(model_size, device=device, compute_type=compute_type)
    
    # Очищаем лог QA
    if os.path.exists(report_file):
        os.remove(report_file)
        
    final_audio = AudioSegment.empty()
    global_timings = []
    current_global_time_sec = 0.0
    
    for i, chunk in enumerate(chunks):
        # 1. Подготовка текста
        raw_text = chunk["text"]
        processed_text = apply_dict(raw_text, pron_dict)
        print(f"[{i+1}/{len(chunks)}] Генерируем: {processed_text[:50]}...")
        
        # 2. Генерация аудио
        chunk_mp3 = os.path.join(TEMP_DIR, f"chunk_{i:03d}.mp3")
        await generate_chunk(processed_text, chunk_mp3)
        
        # 3. Транскрибация чанка
        word_timings = transcribe_chunk(whisper_model, chunk_mp3)
        
        # QA: Автоматическая проверка
        transcribed_text = "".join(w["word"] for w in word_timings).strip()
        
        def clean_text(text):
            t = text.lower().translate(str.maketrans('', '', string.punctuation)).replace("ё", "е").replace(" ", "")
            t = t.replace("pbit", "пэбит").replace("pбиты", "пэбиты").replace("npтрудных", "нптрудных")
            return t
            
        orig_clean = clean_text(processed_text)
        trans_clean = clean_text(transcribed_text)
        
        if orig_clean != trans_clean:
            # Игнорируем мелкие различия длины <= 1 символа (по требованию пользователя)
            import Levenshtein
            if Levenshtein.distance(orig_clean, trans_clean) > 1:
                print(f"  [QA WARNING] Несовпадение текста!")
                print(f"    Оригинал: {processed_text}")
                print(f"    Услышано: {transcribed_text}")
                with open(report_file, "a", encoding="utf-8") as qa_f:
                    qa_f.write(f"Чанк {i:03d}:\nОриг: {processed_text}\nУслышано: {transcribed_text}\n\n")

        # 4. Сборка (Pydub)
        audio_segment = AudioSegment.from_mp3(chunk_mp3)
        pause_ms = chunk["pause_before"] if i > 0 else 0
        pause_segment = AudioSegment.silent(duration=pause_ms)
        
        final_audio += pause_segment
        current_global_time_sec += pause_ms / 1000.0
        
        # 5. Сдвиг таймингов
        for w in word_timings:
            global_timings.append({
                "word": w["word"],
                "start": current_global_time_sec + w["start"],
                "end": current_global_time_sec + w["end"],
                "probability": w["probability"]
            })
            
        final_audio += audio_segment
        current_global_time_sec += len(audio_segment) / 1000.0

    print("Сохранение итоговых файлов...")
    final_audio.export(out_audio, format="mp3", bitrate="320k")
    with open(out_timing, "w", encoding="utf-8") as f:
        json.dump(global_timings, f, ensure_ascii=False, indent=2)
        
    print(f"[УСПЕХ] Созданы {out_audio} и {out_timing}")
    
    # Очистка
    for file in os.listdir(TEMP_DIR):
        os.remove(os.path.join(TEMP_DIR, file))
    os.rmdir(TEMP_DIR)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--act", required=True, help="Путь к markdown файлу акта")
    parser.add_argument("--model_size", default="large-v3", help="Размер модели Whisper (tiny, base, small, medium, large-v3)")
    args = parser.parse_args()

    # Файлы
    script_file = args.act
    report_file = f"qa_report_{args.model_size}.txt"
    
    asyncio.run(process_act(args.act, args.model_size, report_file))
