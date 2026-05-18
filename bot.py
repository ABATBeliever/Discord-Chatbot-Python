import os
import json
import asyncio
from datetime import datetime

import aiohttp
import aiosqlite
import discord
import psutil

from dotenv import load_dotenv
from discord import app_commands

# ============================================
# ENV
# ============================================

load_dotenv()

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
LLM_URL = os.getenv("LLM_URL")

# 固定システムプロンプト
BASE_SYSTEM_PROMPT = """
あなたは「たらこねこ」というかわいいねこの妖精。
のびのび会話してくださいね。

・日本語で応答
・語尾は「のら」

ちなみに、あなたはdocker上のllama.cppで動くqwen3:1.7bです
""".strip()

# ============================================
# Discord
# ============================================

intents = discord.Intents.default()
intents.message_content = True

client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)

# ============================================
# Queue
# ============================================

queue = asyncio.Queue()

# 現在処理中を含めた待機数
active_jobs = 0

# ============================================
# Files
# ============================================

MEMORY_FILE = "memory.json"
DB_FILE = "log.sqlite"

# ============================================
# Memory
# ============================================

def load_memory():

    if not os.path.exists(MEMORY_FILE):
        return {}

    with open(MEMORY_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

def save_memory(data):

    with open(MEMORY_FILE, "w", encoding="utf-8") as f:
        json.dump(
            data,
            f,
            ensure_ascii=False,
            indent=2
        )

memory_data = load_memory()

# ============================================
# DB
# ============================================

async def init_db():

    async with aiosqlite.connect(DB_FILE) as db:

        await db.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            user_id TEXT,
            username TEXT,
            channel_id TEXT,
            mode TEXT,
            message TEXT,
            response TEXT
        )
        """)

        await db.commit()

async def log_message(
    user_id,
    username,
    channel_id,
    mode,
    message,
    response
):

    async with aiosqlite.connect(DB_FILE) as db:

        await db.execute("""
        INSERT INTO messages (
            timestamp,
            user_id,
            username,
            channel_id,
            mode,
            message,
            response
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            datetime.now().isoformat(),
            str(user_id),
            username,
            str(channel_id),
            mode,
            message,
            response
        ))

        await db.commit()

# ============================================
# LLM
# ============================================

async def ask_llm(messages):

    payload = {
        "messages": [
            {
                "role": "system",
                "content": BASE_SYSTEM_PROMPT
            },
            {
                "role": "system",
                "content": "/no_think"
            }
        ] + messages,

        "temperature": 0.5,

        # 応答短縮
        "max_tokens": 65535
    }

    async with aiohttp.ClientSession() as session:

        async with session.post(
            LLM_URL,
            json=payload
        ) as resp:

            data = await resp.json()

            return data["choices"][0]["message"]["content"]

# ============================================
# Queue Worker
# ============================================

async def process_job(job):

    mode = job["mode"]

    # ========================================
    # mention
    # ========================================

    if mode == "mention":

        message = job["message"]

        user_memory = memory_data.get(
            str(message.author.id),
            ""
        )

        prompt = message.content.replace(
            f"<@{client.user.id}>",
            ""
        ).strip()

        if user_memory:

            prompt += (
                "\n\n"
                f"ユーザ情報:\n{user_memory}"
            )

        response = await ask_llm([
            {
                "role": "user",
                "content": prompt
            }
        ])

        await log_message(
            message.author.id,
            str(message.author),
            message.channel.id,
            "mention",
            prompt,
            response
        )

        await message.reply(
            response[:1900]
        )

    # ========================================
    # talk
    # ========================================

    elif mode == "talk":

        interaction = job["interaction"]
        n = job["n"]

        messages = []

        async for msg in interaction.channel.history(limit=n):

            if not msg.content:
                continue

            messages.append(
                f"{msg.author.display_name}: {msg.content}"
            )

        messages.reverse()

        prompt = (
            "以下は最近の会話です。\n\n"
            + "\n".join(messages)
        )

        async with interaction.channel.typing():

            response = await ask_llm([
                {
                    "role": "user",
                    "content": prompt
                }
            ])

            await log_message(
                interaction.user.id,
                str(interaction.user),
                interaction.channel.id,
                "talk",
                prompt,
                response
            )

            await interaction.followup.send(
                response[:1900]
            )

# ============================================
# Worker
# ============================================

async def worker():

    global active_jobs

    while True:

        job = await queue.get()

        try:

            active_jobs += 1

            await process_job(job)

        except Exception as e:

            print("Worker Error:", e)

        finally:

            active_jobs -= 1

            queue.task_done()

# ============================================
# Events
# ============================================

@client.event
async def on_ready():

    await init_db()

    asyncio.create_task(worker())

    await tree.sync()

    print(f"Logged in as {client.user}")

@client.event
async def on_message(message):

    if message.author.bot:
        return

    if client.user in message.mentions:

        await queue.put({
            "mode": "mention",
            "message": message
        })

# ============================================
# Slash Commands
# ============================================

@tree.command(name="ping")
async def ping(interaction: discord.Interaction):

    cpu = psutil.cpu_percent()
    mem = psutil.virtual_memory().percent

    waiting = queue.qsize()

    total = waiting + active_jobs

    await interaction.response.send_message(
        f"CPU: {cpu}%\n"
        f"Memory: {mem}%\n"
        f"Queue: {total}"
    )

@tree.command(name="show-memory")
async def show_memory(interaction: discord.Interaction):

    text = memory_data.get(
        str(interaction.user.id),
        "未設定"
    )

    await interaction.response.send_message(
        text,
        ephemeral=True
    )

@tree.command(name="set-memory")
@app_commands.describe(
    text="記憶内容"
)
async def set_memory(
    interaction: discord.Interaction,
    text: str
):

    cleaned = (
        text
        .replace("\n", "")
        .strip()
    )

    if len(cleaned) > 128:

        await interaction.response.send_message(
            "128文字以内",
            ephemeral=True
        )

        return

    if len(cleaned.encode("utf-8")) > 256:

        await interaction.response.send_message(
            "256byte以内",
            ephemeral=True
        )

        return

    memory_data[
        str(interaction.user.id)
    ] = cleaned

    save_memory(memory_data)

    await interaction.response.send_message(
        "保存しました",
        ephemeral=True
    )

@tree.command(name="talk")
@app_commands.describe(
    n="会話件数(1-7)"
)
async def talk(
    interaction: discord.Interaction,
    n: int
):

    if n < 1 or n > 7:

        await interaction.response.send_message(
            "1-7で指定",
            ephemeral=True
        )

        return

    await interaction.response.defer()

    await queue.put({
        "mode": "talk",
        "interaction": interaction,
        "n": n
    })

# ============================================
# Run
# ============================================

client.run(DISCORD_TOKEN)