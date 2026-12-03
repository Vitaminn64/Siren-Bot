import os
import time
import asyncio
from threading import Thread
from flask import Flask
import discord
from discord.ext import commands
import imageio_ffmpeg

# --- НАСТРОЙКИ ЭВАКУАЦИИ ---
VOICE_CATEGORY_NAME = "╔═『🔊・ГОЛОС』═╗" # Точное название категории с войсами
TARGET_VOICE_NAME = "🔊・Общий зал"        # Точное название голосового канала для захода бота
SIREN_FILE = "siren.mp3"                  # Имя файла сирены (50 сек)
COOLDOWN_SECONDS = 300                    # КД кнопки в секундах (300 = 5 минут)
DELAY_BEFORE_KICK = 10                    # Через сколько секунд после начала звука выкидывать всех
LOCK_DURATION = 10                        # На сколько секунд закрывать вход в каналы после кика
ALLOWED_ROLES = [                         # Роли, которым можно жать на кнопку
    "👑・Основатель",
    "🛡️・Администратор",
    "🎖️・Ветеран"
]

# --- МИНИ-СЕРВЕР ДЛЯ RENDER И CRON-JOB ---
app = Flask('')

@app.route('/')
def home():
    return "Evac Bot is alive!"

def run_web():
    port = int(os.environ.get("PORT", 8080))
    app.run(host='0.0.0.0', port=port)

def keep_alive():
    t = Thread(target=run_web)
    t.start()

# --- НАСТРОЙКА БОТА ---
intents = discord.Intents.default()
intents.message_content = True
intents.voice_states = True
intents.guilds = True

bot = commands.Bot(command_prefix="!", intents=intents)
last_evac_time = 0
ffmpeg_path = imageio_ffmpeg.get_ffmpeg_exe()

class EvacView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="🚨 ЭВАКУАЦИЯ", style=discord.ButtonStyle.danger, custom_id="persistent_evac_btn")
    async def evac_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        global last_evac_time
        
        # 1. Проверка ролей
        user_roles = [role.name for role in interaction.user.roles]
        if not any(role in ALLOWED_ROLES for role in user_roles):
            await interaction.response.send_message(
                "❌ У вас нет допуска к Красной кнопке (доступно со звания Ветеран).", 
                ephemeral=True
            )
            return

        # 2. Проверка КД
        current_time = time.time()
        if current_time - last_evac_time < COOLDOWN_SECONDS:
            remaining = int(COOLDOWN_SECONDS - (current_time - last_evac_time))
            mins, secs = divmod(remaining, 60)
            await interaction.response.send_message(
                f"⏳ Система перезаряжается. Попробуйте через **{mins} мин. {secs} сек.**", 
                ephemeral=True
            )
            return

        # 3. Поиск канала "Общий зал"
        guild = interaction.guild
        target_channel = discord.utils.get(guild.voice_channels, name=TARGET_VOICE_NAME)
        
        if not target_channel:
            await interaction.response.send_message(
                f"⚠️ Ошибка: голосовой канал «{TARGET_VOICE_NAME}» не найден!", 
                ephemeral=True
            )
            return

        last_evac_time = current_time
        # Тихое подтверждение нажатия (в чат ничего не пишется)
        await interaction.response.defer(ephemeral=True)

        # 4. Подключение к войсу + пауза 2.5 сек, чтобы не съело начало звука
        vc = await target_channel.connect()
        await asyncio.sleep(2.5)
        
        # Запускаем сирену (играет фоном все 50 секунд)
        vc.play(discord.FFmpegPCMAudio(SIREN_FILE, executable=ffmpeg_path))

        # 5. Ждём 10 секунд воспроизведения, пока люди слушают предупреждение
        await asyncio.sleep(DELAY_BEFORE_KICK)

        # 6. Блокируем вход на 10 секунд и выкидываем абсолютно всех
        category = discord.utils.get(guild.categories, name=VOICE_CATEGORY_NAME)
        admin_role = discord.utils.get(guild.roles, name="🛡️・Администратор")
        
        if category:
            await category.set_permissions(guild.default_role, connect=False)
            if admin_role:
                await category.set_permissions(admin_role, connect=False)
            
            for channel in category.voice_channels:
                for member in channel.members:
                    if not member.bot:
                        try:
                            await member.move_to(None)
                        except discord.Forbidden:
                            pass

            # Держим замок 10 секунд
            await asyncio.sleep(LOCK_DURATION)

            # Возвращаем права входа в исходное состояние
            await category.set_permissions(guild.default_role, connect=None)
            if admin_role:
                await category.set_permissions(admin_role, connect=None)

        # 7. Ждём, пока доиграет остаток 50-секундного звука, и только потом выходим
        while vc.is_playing():
            await asyncio.sleep(0.5)
            
        await vc.disconnect()

@bot.event
async def on_ready():
    bot.add_view(EvacView())
    print(f"Бот {bot.user} успешно запущен!")

@bot.command(name="evac")
@commands.has_any_role("👑・Основатель", "🛡️・Администратор")
async def spawn_evac(ctx):
    try:
        await ctx.message.delete()
    except discord.Forbidden:
        pass

    embed = discord.Embed(
        title="🚨 СИСТЕМА ЭКСТРЕННОЙ ЭВАКУАЦИИ",
        description=(
            "Нажмите кнопку ниже для запуска протокола эвакуации.\n\n"
            f"• Бот зайдёт в **{TARGET_VOICE_NAME}** и включит сирену.\n"
            f"• Через **{DELAY_BEFORE_KICK} секунд** все участники будут отключены от голосовых каналов.\n"
            f"• Вход в войсы заблокируется на **{LOCK_DURATION} секунд**."
        ),
        color=discord.Color.red()
    )
    await ctx.send(embed=embed, view=EvacView())

if __name__ == "__main__":
    keep_alive()
    TOKEN = os.environ.get("TOKEN")
    bot.run(TOKEN)
