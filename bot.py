import os
import re
import discord
from discord import app_commands
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.environ["DISCORD_TOKEN"]
# ID пользователей, которым можно управлять ботом (через запятую в .env)
OWNER_IDS = {int(x) for x in os.environ.get("OWNER_IDS", "").split(",") if x.strip()}

# Пинги пользователей разрешены, @everyone/@here и роли — нет
SAFE_MENTIONS = discord.AllowedMentions(everyone=False, roles=False, users=True)

# Канал по умолчанию для режима личных сообщений (можно сменить командой !to)
_default = os.environ.get("DEFAULT_CHANNEL_ID", "").strip()
state = {"channel_id": int(_default) if _default else None, "reply_to": None}

HELP = (
    "**Пиши мне сюда — я отправлю это в выбранный канал от своего имени.**\n"
    "Текст и фото пересылаются как есть (фото — чистыми вложениями).\n\n"
    "`!to #канал` или `!to ID` — выбрать канал\n"
    "`!reply ID` — следующее сообщение будет ответом на сообщение с этим ID\n"
    "`!where` — показать текущий канал\n"
    "`!help` — эта справка"
)


class Bot(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents.default())
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        await self.tree.sync()


bot = Bot()


def owner_only():
    async def predicate(interaction: discord.Interaction) -> bool:
        return interaction.user.id in OWNER_IDS

    return app_commands.check(predicate)


async def send_as_bot(channel, content, files, reply_to):
    kwargs = dict(
        content=content or None,
        files=files or None,
        allowed_mentions=SAFE_MENTIONS,
        suppress_embeds=True,  # без превью-карточек ссылок
    )
    if reply_to:
        msg = await channel.fetch_message(int(reply_to))
        return await msg.reply(mention_author=False, **kwargs)
    return await channel.send(**kwargs)


@bot.tree.command(name="say", description="Написать от лица бота")
@app_commands.describe(
    text="Текст сообщения",
    channel="Канал (по умолчанию текущий)",
    reply_to="ID сообщения, на которое ответить",
)
@owner_only()
async def say(
    interaction: discord.Interaction,
    text: str,
    channel: discord.TextChannel | None = None,
    reply_to: str | None = None,
):
    await interaction.response.defer(ephemeral=True)
    target = channel or interaction.channel
    await send_as_bot(target, text.replace("\\n", "\n"), None, reply_to)
    await interaction.followup.send("Отправлено ✅", ephemeral=True)


@bot.tree.command(name="img", description="Отправить фото от лица бота (чистым вложением)")
@app_commands.describe(
    image1="Фото",
    image2="Ещё фото",
    image3="Ещё фото",
    image4="Ещё фото",
    text="Подпись (необязательно)",
    channel="Канал (по умолчанию текущий)",
    spoiler="Скрыть под спойлер",
    reply_to="ID сообщения, на которое ответить",
)
@owner_only()
async def img(
    interaction: discord.Interaction,
    image1: discord.Attachment,
    image2: discord.Attachment | None = None,
    image3: discord.Attachment | None = None,
    image4: discord.Attachment | None = None,
    text: str | None = None,
    channel: discord.TextChannel | None = None,
    spoiler: bool = False,
    reply_to: str | None = None,
):
    await interaction.response.defer(ephemeral=True)
    target = channel or interaction.channel
    # Перезаливаем файлы как обычные вложения: Discord покажет их нативно,
    # без ссылки, без embed и без «ephemeral»-обвязки команды.
    files = [
        await a.to_file(spoiler=spoiler)
        for a in (image1, image2, image3, image4)
        if a is not None
    ]
    await send_as_bot(target, text, files, reply_to)
    await interaction.followup.send("Отправлено ✅", ephemeral=True)


# ---------- Красивые «карточки» (Components V2): заголовок, текст, медиа, кнопка-ссылка ----------

def parse_color(value: str | None) -> discord.Colour:
    try:
        return discord.Colour(int((value or "").strip().lstrip("#"), 16))
    except ValueError:
        return discord.Colour(0xFF4655)  # красный по умолчанию


class PostModal(discord.ui.Modal, title="Новое сообщение"):
    post_title = discord.ui.TextInput(
        label="Заголовок (можно с эмодзи)",
        placeholder="📢 Обзор тренировочного режима",
        max_length=256,
        required=False,
    )
    body = discord.ui.TextInput(
        label="Описание",
        style=discord.TextStyle.paragraph,
        max_length=3500,
        required=False,
    )

    def __init__(self, *, target, color, media, media_url, spoiler, btn_text, btn_url, reply_to):
        super().__init__()
        self.target, self.color = target, color
        self.media, self.media_url, self.spoiler = media, media_url, spoiler
        self.btn_text, self.btn_url, self.reply_to = btn_text, btn_url, reply_to

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        parts = []
        if self.post_title.value.strip():
            parts.append(f"# {self.post_title.value.strip()}")
        if self.body.value.strip():
            parts.append(self.body.value.strip())

        children = []
        if parts:
            children.append(discord.ui.TextDisplay("\n\n".join(parts)))

        files, gallery = [], []
        if self.media:
            ext = os.path.splitext(self.media.filename)[1]
            name = f"media{ext}"
            files.append(await self.media.to_file(filename=name))
            gallery.append(discord.MediaGalleryItem(f"attachment://{name}", spoiler=self.spoiler))
        if self.media_url:
            gallery.append(discord.MediaGalleryItem(self.media_url, spoiler=self.spoiler))
        if gallery:
            if children:
                children.append(discord.ui.Separator(visible=True))
            children.append(discord.ui.MediaGallery(*gallery))

        if self.btn_text and self.btn_url:
            if children:
                children.append(discord.ui.Separator(visible=True))
            row = discord.ui.ActionRow()
            row.add_item(
                discord.ui.Button(style=discord.ButtonStyle.link, label=self.btn_text, url=self.btn_url)
            )
            children.append(row)

        if not children:
            return await interaction.followup.send("Пусто: нечего отправлять.", ephemeral=True)

        view = discord.ui.LayoutView(timeout=None)
        view.add_item(discord.ui.Container(*children, accent_colour=self.color))

        kwargs = dict(view=view, allowed_mentions=SAFE_MENTIONS)
        if files:
            kwargs["files"] = files
        if self.reply_to:
            msg = await self.target.fetch_message(int(self.reply_to))
            await msg.reply(mention_author=False, **kwargs)
        else:
            await self.target.send(**kwargs)
        await interaction.followup.send("Отправлено ✅", ephemeral=True)


@bot.tree.command(name="post", description="Карточка: заголовок, текст, фото/видео, кнопка-ссылка")
@app_commands.describe(
    media="Фото или видео файлом",
    media_url="Или ссылка на фото/видео (прямая, например .mp4 или .png)",
    button_text="Текст кнопки-ссылки, например: Telegram - VALORANT СНГ",
    button_url="Куда ведёт кнопка",
    color="Цвет полосы слева, HEX (по умолчанию FF4655)",
    channel="Канал (по умолчанию текущий)",
    spoiler="Медиа под спойлером",
    reply_to="ID сообщения, на которое ответить",
)
@owner_only()
async def post(
    interaction: discord.Interaction,
    media: discord.Attachment | None = None,
    media_url: str | None = None,
    button_text: str | None = None,
    button_url: str | None = None,
    color: str | None = None,
    channel: discord.TextChannel | None = None,
    spoiler: bool = False,
    reply_to: str | None = None,
):
    await interaction.response.send_modal(
        PostModal(
            target=channel or interaction.channel,
            color=parse_color(color),
            media=media,
            media_url=media_url,
            spoiler=spoiler,
            btn_text=button_text,
            btn_url=button_url,
            reply_to=reply_to,
        )
    )


@bot.tree.error
async def on_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    msg = "Нет доступа." if isinstance(error, app_commands.CheckFailure) else f"Ошибка: {error}"
    if interaction.response.is_done():
        await interaction.followup.send(msg, ephemeral=True)
    else:
        await interaction.response.send_message(msg, ephemeral=True)


@bot.event
async def on_message(message: discord.Message):
    # Режим «пишу боту в личку — он отправляет в канал»
    if message.author.bot or message.guild is not None:
        return
    if message.author.id not in OWNER_IDS:
        return

    content = (message.content or "").strip()

    if content.startswith("!"):
        cmd, _, arg = content[1:].partition(" ")
        cmd, arg = cmd.lower(), arg.strip()
        if cmd == "to":
            m = re.search(r"\d{15,25}", arg)
            if not m:
                return await message.reply("Укажи канал: `!to #канал` или `!to ID`")
            try:
                ch = bot.get_channel(int(m.group())) or await bot.fetch_channel(int(m.group()))
            except discord.DiscordException:
                return await message.reply("Не вижу такой канал. Бот есть на сервере?")
            state["channel_id"] = ch.id
            return await message.reply(f"Канал: **#{ch.name}** ({ch.guild.name})")
        if cmd == "reply":
            m = re.search(r"\d{15,25}", arg)
            if not m:
                return await message.reply("Укажи ID сообщения: `!reply 123456789012345678`")
            state["reply_to"] = m.group()
            return await message.reply("Следующее сообщение уйдёт ответом.")
        if cmd == "where":
            if not state["channel_id"]:
                return await message.reply("Канал не выбран. Используй `!to`.")
            ch = bot.get_channel(state["channel_id"])
            return await message.reply(f"Сейчас: **#{ch.name}**" if ch else "Канал недоступен.")
        return await message.reply(HELP)

    if not state["channel_id"]:
        return await message.reply("Сначала выбери канал: `!to #канал`\n\n" + HELP)
    if not content and not message.attachments:
        return

    try:
        ch = bot.get_channel(state["channel_id"]) or await bot.fetch_channel(state["channel_id"])
        files = [await a.to_file() for a in message.attachments]
        await send_as_bot(ch, content, files, state["reply_to"])
        state["reply_to"] = None
        await message.add_reaction("✅")
    except discord.DiscordException as e:
        await message.reply(f"Не вышло: {e}")


@bot.event
async def on_ready():
    print(f"Запущен как {bot.user} (id {bot.user.id})")


bot.run(TOKEN)
