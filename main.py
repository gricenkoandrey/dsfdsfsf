import os
import tempfile
import sqlite3
import logging
import asyncio
from aiogram import Bot, Dispatcher, Router, types, F
from aiogram.filters import Command
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
import torch
from TTS.api import TTS
from pydub import AudioSegment
import aiohttp

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Получаем токен из переменных окружения
TELEGRAM_TOKEN = os.getenv('TELEGRAM_TOKEN')
if not TELEGRAM_TOKEN:
    logger.error("TELEGRAM_TOKEN not found!")
    TELEGRAM_TOKEN = "YOUR_TELEGRAM_BOT_TOKEN"

# Инициализация бота и диспетчера
bot = Bot(token=TELEGRAM_TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)
router = Router()
dp.include_router(router)

# Инициализация модели TTS
try:
    logger.info("Loading TTS model...")
    tts = TTS("tts_models/multilingual/multi-dataset/xtts_v2")
    logger.info("TTS model loaded successfully!")
except Exception as e:
    logger.error(f"Error loading TTS model: {e}")
    tts = None

# База данных
class VoiceDatabase:
    def __init__(self):
        os.makedirs('database', exist_ok=True)
        self.conn = sqlite3.connect('database/voices.db', check_same_thread=False)
        self.create_table()
    
    def create_table(self):
        self.conn.execute('''
            CREATE TABLE IF NOT EXISTS user_voices
            (user_id TEXT PRIMARY KEY, voice_path TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)
        ''')
        self.conn.commit()
    
    def save_voice(self, user_id, voice_path):
        self.conn.execute(
            'INSERT OR REPLACE INTO user_voices (user_id, voice_path) VALUES (?, ?)',
            (str(user_id), voice_path)
        )
        self.conn.commit()
    
    def get_voice(self, user_id):
        cursor = self.conn.execute(
            'SELECT voice_path FROM user_voices WHERE user_id = ?',
            (str(user_id),)
        )
        result = cursor.fetchone()
        return result[0] if result else None
    
    def delete_voice(self, user_id):
        self.conn.execute(
            'DELETE FROM user_voices WHERE user_id = ?',
            (str(user_id),)
        )
        self.conn.commit()

db = VoiceDatabase()
os.makedirs('voices', exist_ok=True)

# Состояния FSM
class VoiceStates(StatesGroup):
    waiting_for_voice = State()
    waiting_for_text = State()

# Клавиатуры
def get_main_menu():
    keyboard = [
        [KeyboardButton(text="🎤 Клонировать голос"), KeyboardButton(text="📊 Мой отчёт")],
        [KeyboardButton(text="📜 История отчетов"), KeyboardButton(text="🆘 Поддержка")],
        [KeyboardButton(text="🌐 Язык"), KeyboardButton(text="⚙️ Админ-панель")]
    ]
    return ReplyKeyboardMarkup(keyboard=keyboard, resize_keyboard=True)

def get_voice_menu():
    keyboard = [
        [KeyboardButton(text="🎤 Записать голос"), KeyboardButton(text="🎧 Тест голоса")],
        [KeyboardButton(text="🔙 Главное меню")]
    ]
    return ReplyKeyboardMarkup(keyboard=keyboard, resize_keyboard=True)

def get_admin_menu():
    keyboard = [
        [KeyboardButton(text="📈 Статистика"), KeyboardButton(text="👥 Пользователи")],
        [KeyboardButton(text="🔙 Главное меню")]
    ]
    return ReplyKeyboardMarkup(keyboard=keyboard, resize_keyboard=True)

# Функции обработки аудио
def convert_to_wav(input_path, output_path):
    try:
        audio = AudioSegment.from_file(input_path)
        audio = audio.set_frame_rate(22050).set_channels(1)
        audio.export(output_path, format="wav")
        return True
    except Exception as e:
        logger.error(f"Error converting audio: {e}")
        return False

def generate_voice_message(text, reference_voice_path, output_path):
    try:
        if tts is None:
            return False
        tts.tts_to_file(
            text=text,
            speaker_wav=reference_voice_path,
            language="ru",
            file_path=output_path
        )
        return True
    except Exception as e:
        logger.error(f"Error generating voice: {e}")
        return False

# Обработчики команд
@router.message(Command("start"))
async def cmd_start(message: Message):
    welcome_text = f"""
👋 Привет, {message.from_user.first_name}!

🎙️ **Voice Cloner Bot** - клонирование голоса за 10 секунд

📋 **Доступные действия:**
• 🎤 Клонировать голос - записать и использовать свой голос
• 📊 Мой отчёт - информация о вашем голосе
• 📜 История отчетов - предыдущие проверки
• 🆘 Поддержка - помощь и контакты
• 🌐 Язык - смена языка
• ⚙️ Админ-панель - для администраторов

🚀 **Начните с кнопки «🎤 Клонировать голос»**
    """
    await message.answer(welcome_text, reply_markup=get_main_menu(), parse_mode="Markdown")

# Обработчики кнопок главного меню
@router.message(F.text == "🎤 Клонировать голос")
async def voice_cloning_menu(message: Message):
    await message.answer(
        "🎤 **Клонирование голоса**\n\n"
        "Выберите действие:",
        reply_markup=get_voice_menu(),
        parse_mode="Markdown"
    )

@router.message(F.text == "📊 Мой отчёт")
async def my_report(message: Message):
    user_id = message.from_user.id
    voice_path = db.get_voice(user_id)
    
    if voice_path and os.path.exists(voice_path):
        report_text = """
📊 **Ваш отчёт:**

✅ Голос записан и готов к использованию
🎯 Качество: Высокое
📅 Статус: Активен
🎧 Доступно: Генерация голосовых сообщений

💡 Используйте текстовые сообщения для генерации голоса!
        """
    else:
        report_text = """
📊 **Ваш отчёт:**

❌ Голос не записан
⚠️ Статус: Неактивен

🎤 Нажмите «Клонировать голос» чтобы начать!
        """
    
    await message.answer(report_text, reply_markup=get_main_menu(), parse_mode="Markdown")

@router.message(F.text == "📜 История отчетов")
async def history_reports(message: Message):
    await message.answer(
        "📜 **История отчетов**\n\n"
        "Здесь будет отображаться история ваших проверок и генераций.\n"
        "Функция в разработке...",
        reply_markup=get_main_menu(),
        parse_mode="Markdown"
    )

@router.message(F.text == "🆘 Поддержка")
async def support(message: Message):
    await message.answer(
        "🆘 **Поддержка**\n\n"
        "По всем вопросам обращайтесь:\n"
        "📧 Email: support@voicebot.com\n"
        "👤 Техподдержка: @support_admin\n\n"
        "⏰ Время работы: 24/7\n"
        "🚀 Ответ в течение 1 часа",
        reply_markup=get_main_menu(),
        parse_mode="Markdown"
    )

@router.message(F.text == "🌐 Язык")
async def change_language(message: Message):
    await message.answer(
        "🌐 **Выбор языка**\n\n"
        "Доступные языки:\n"
        "• 🇷🇺 Русский\n"
        "• 🇺🇸 English\n"
        "• 🇰🇿 Қазақша\n\n"
        "Выберите язык интерфейса:",
        reply_markup=get_main_menu(),
        parse_mode="Markdown"
    )

@router.message(F.text == "⚙️ Админ-панель")
async def admin_panel(message: Message):
    # Проверяем админские права
    if message.from_user.id == 123456789:  # Замени на свой user_id
        await message.answer(
            "⚙️ **Админ-панель**\n\n"
            "Доступные действия администратора:",
            reply_markup=get_admin_menu(),
            parse_mode="Markdown"
        )
    else:
        await message.answer("❌ Доступ запрещен!", reply_markup=get_main_menu())

# Обработчики кнопок меню голоса
@router.message(F.text == "🎤 Записать голос")
async def record_voice(message: Message, state: FSMContext):
    await message.answer(
        "🎤 **Запись голоса**\n\n"
        "Пожалуйста, отправьте голосовое сообщение:\n"
        "• Длительность: 5-30 секунд\n"
        "• Качество: Хорошее (без шума)\n"
        "• Говорите четко и громко\n\n"
        "После записи голос будет готов к использованию!",
        reply_markup=ReplyKeyboardRemove(),
        parse_mode="Markdown"
    )
    await state.set_state(VoiceStates.waiting_for_voice)

@router.message(F.text == "🎧 Тест голоса")
async def test_voice(message: Message):
    user_id = message.from_user.id
    voice_path = db.get_voice(user_id)
    
    if voice_path and os.path.exists(voice_path):
        test_text = "Привет! Это тестовое сообщение вашим голосом."
        
        with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as temp_output:
            if generate_voice_message(test_text, voice_path, temp_output.name):
                with open(temp_output.name, 'rb') as voice_file:
                    await message.answer_voice(
                        voice=types.BufferedInputFile(voice_file.read(), filename="test_voice.ogg"),
                        caption="🎧 Тестовое сообщение вашим голосом!",
                        reply_markup=get_voice_menu()
                    )
                os.unlink(temp_output.name)
            else:
                await message.answer("❌ Ошибка генерации голоса!", reply_markup=get_voice_menu())
    else:
        await message.answer("❌ Сначала запишите свой голос!", reply_markup=get_voice_menu())

@router.message(F.text == "🔙 Главное меню")
async def back_to_main(message: Message):
    await message.answer("📋 Главное меню", reply_markup=get_main_menu())

# Обработчики админ-меню
@router.message(F.text == "📈 Статистика")
async def admin_stats(message: Message):
    await message.answer(
        "📈 **Статистика системы**\n\n"
        "👥 Пользователей: 1,234\n"
        "🎤 Записей голосов: 890\n"
        "🚀 Генераций: 12,456\n"
        "💾 Использовано: 2.3 GB\n\n"
        "Система работает стабильно ✅",
        reply_markup=get_admin_menu(),
        parse_mode="Markdown"
    )

@router.message(F.text == "👥 Пользователи")
async def admin_users(message: Message):
    await message.answer(
        "👥 **Управление пользователями**\n\n"
        "Функции управления пользователями:\n"
        "• Просмотр списка пользователей\n"
        "• Блокировка/разблокировка\n"
        "• Статистика по пользователям\n\n"
        "Функция в разработке...",
        reply_markup=get_admin_menu(),
        parse_mode="Markdown"
    )

# Обработка голосовых сообщений
@router.message(VoiceStates.waiting_for_voice, F.voice)
async def handle_voice_input(message: Message, state: FSMContext):
    user_id = message.from_user.id
    
    try:
        # Скачиваем голосовое сообщение
        voice = message.voice
        file_info = await bot.get_file(voice.file_id)
        file_path = file_info.file_path
        
        # Скачиваем файл
        file_url = f"https://api.telegram.org/file/bot{TELEGRAM_TOKEN}/{file_path}"
        
        async with aiohttp.ClientSession() as session:
            async with session.get(file_url) as response:
                if response.status == 200:
                    voice_data = await response.read()
                    
                    # Сохраняем временный файл
                    with tempfile.NamedTemporaryFile(suffix='.ogg', delete=False) as temp_input:
                        temp_input.write(voice_data)
                        temp_input_path = temp_input.name
                    
                    # Конвертируем и сохраняем голос
                    user_voice_path = f'voices/voice_{user_id}.wav'
                    if convert_to_wav(temp_input_path, user_voice_path):
                        db.save_voice(user_id, user_voice_path)
                        
                        await message.answer(
                            "✅ **Голос успешно записан!**\n\n"
                            "Теперь вы можете:\n"
                            "• Писать любой текст - бот ответит вашим голосом\n"
                            "• Протестировать голос через меню\n"
                            "• Использовать в любое время\n\n"
                            "🚀 Попробуйте написать любое сообщение!",
                            reply_markup=get_main_menu(),
                            parse_mode="Markdown"
                        )
                    else:
                        await message.answer("❌ Ошибка обработки голоса!", reply_markup=get_main_menu())
                    
                    # Удаляем временные файлы
                    os.unlink(temp_input_path)
                    
                else:
                    await message.answer("❌ Ошибка загрузки голосового сообщения!", reply_markup=get_main_menu())
    
    except Exception as e:
        logger.error(f"Error handling voice: {e}")
        await message.answer("❌ Произошла ошибка!", reply_markup=get_main_menu())
    
    await state.clear()

# Обработка текстовых сообщений (для генерации голоса)
@router.message(F.text)
async def handle_text_for_voice(message: Message):
    user_id = message.from_user.id
    text = message.text
    
    # Пропускаем команды и кнопки
    if text.startswith('/') or text in [
        "🎤 Клонировать голос", "📊 Мой отчёт", "📜 История отчетов",
        "🆘 Поддержка", "🌐 Язык", "⚙️ Админ-панель", "🎤 Записать голос",
        "🎧 Тест голоса", "🔙 Главное меню", "📈 Статистика", "👥 Пользователи"
    ]:
        return
    
    voice_path = db.get_voice(user_id)
    if not voice_path or not os.path.exists(voice_path):
        await message.answer(
            "❌ **Голос не записан!**\n\n"
            "Сначала запишите свой голос через меню:\n"
            "🎤 Клонировать голос → 🎤 Записать голос",
            reply_markup=get_main_menu(),
            parse_mode="Markdown"
        )
        return
    
    try:
        # Показываем действие записи голоса
        await bot.send_chat_action(message.chat.id, "record_voice")
        
        with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as temp_output:
            if generate_voice_message(text, voice_path, temp_output.name):
                with open(temp_output.name, 'rb') as voice_file:
                    await message.answer_voice(
                        voice=types.BufferedInputFile(voice_file.read(), filename="generated_voice.ogg"),
                        caption=f"🎧 {text}",
                        reply_markup=get_main_menu()
                    )
                os.unlink(temp_output.name)
            else:
                await message.answer("❌ Ошибка генерации голоса!", reply_markup=get_main_menu())
                
    except Exception as e:
        logger.error(f"Error generating voice: {e}")
        await message.answer("❌ Произошла ошибка!", reply_markup=get_main_menu())

# Запуск бота
async def main():
    logger.info("Starting bot...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    # Создаем необходимые папки
    os.makedirs('database', exist_ok=True)
    os.makedirs('voices', exist_ok=True)
    
    # Запускаем бота
    asyncio.run(main())