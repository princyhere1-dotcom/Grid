import asyncio
import random
import string
import io
import os
import logging
import urllib.request
import aiosqlite
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import Message, ChatMemberUpdated, BufferedInputFile, BotCommand
from PIL import Image, ImageDraw, ImageFont
from word import WORD_SETS

# --- INITIALIZATION & LOGGING ---
load_dotenv()
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(name)s - %(message)s')
logger = logging.getLogger(__name__)

# --- CONFIGURATION ---
BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", 0))
NOTIFICATION_GROUP = int(os.getenv("NOTIFICATION_GROUP", 0))
GRID_SIZE = 10  
WORDS_PER_GAME = 10 

if not BOT_TOKEN:
    logger.error("BOT_TOKEN is missing from .env file!")
    exit(1)

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

games = {}
ENGLISH_DICTIONARY = set()

# Colors for the highlights (RGBA format for transparency)
COLORS = [
    (255, 105, 97, 160),  # Red
    (119, 221, 119, 160), # Green
    (174, 198, 207, 160), # Blue
    (253, 253, 150, 160), # Yellow
    (203, 153, 201, 160), # Purple
    (255, 179, 71, 160),  # Orange
    (167, 199, 231, 160), # Pastel Blue
    (255, 209, 220, 160), # Pink
    (194, 203, 206, 160), # Gray
    (150, 222, 209, 160)  # Cyan
]

# --- DICTIONARY LOADER ---
def load_dictionary():
    logger.info("Downloading English dictionary into memory...")
    url = "https://raw.githubusercontent.com/first20hours/google-10000-english/master/google-10000-english-no-swears.txt"
    try:
        response = urllib.request.urlopen(url)
        for line in response:
            word = line.decode('utf-8').strip().upper()
            if len(word) >= 3:  # Enforce the 3-letter minimum
                ENGLISH_DICTIONARY.add(word)
        logger.info(f"Loaded {len(ENGLISH_DICTIONARY)} valid bonus words into RAM.")
    except Exception as e:
        logger.error(f"Failed to load dictionary: {e}")

# --- DATABASE SETUP ---
async def init_db():
    try:
        async with aiosqlite.connect("scores.db") as db:
            await db.execute("CREATE TABLE IF NOT EXISTS scores (user_id INTEGER, chat_id INTEGER, username TEXT, score INTEGER DEFAULT 0, PRIMARY KEY (user_id, chat_id))")
            await db.execute("CREATE TABLE IF NOT EXISTS played_sets (chat_id INTEGER, set_id INTEGER, PRIMARY KEY (chat_id, set_id))")
            await db.execute("CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY)")
            await db.commit()
        logger.info("Database initialized successfully.")
    except Exception as e:
        logger.error(f"Database initialization failed: {e}")

async def track_user(user_id: int):
    async with aiosqlite.connect("scores.db") as db:
        await db.execute("INSERT OR IGNORE INTO users (user_id) VALUES (?)", (user_id,))
        await db.commit()

async def get_and_set_wordset(chat_id: int):
    async with aiosqlite.connect("scores.db") as db:
        cursor = await db.execute("SELECT set_id FROM played_sets WHERE chat_id = ?", (chat_id,))
        played_sets = [row[0] for row in await cursor.fetchall()]
        available_sets = [sid for sid in WORD_SETS.keys() if sid not in played_sets]
        
        if not available_sets:
            await db.execute("DELETE FROM played_sets WHERE chat_id = ?", (chat_id,))
            await db.commit()
            available_sets = list(WORD_SETS.keys())
            
        chosen_set_id = random.choice(available_sets)
        await db.execute("INSERT INTO played_sets (chat_id, set_id) VALUES (?, ?)", (chat_id, chosen_set_id))
        await db.commit()
        return WORD_SETS[chosen_set_id]

async def add_score(user_id: int, chat_id: int, username: str, points: int = 1):
    async with aiosqlite.connect("scores.db") as db:
        await db.execute("INSERT INTO scores (user_id, chat_id, username, score) VALUES (?, ?, ?, ?) ON CONFLICT(user_id, chat_id) DO UPDATE SET score = score + ?, username = ?", (user_id, chat_id, username, points, points, username))
        await db.commit()

async def get_user_score(user_id: int, chat_id: int):
    async with aiosqlite.connect("scores.db") as db:
        cursor = await db.execute("SELECT score FROM scores WHERE user_id = ? AND chat_id = ?", (user_id, chat_id))
        row = await cursor.fetchone()
        return row[0] if row else 0

async def get_top_10(chat_id: int):
    async with aiosqlite.connect("scores.db") as db:
        cursor = await db.execute("SELECT username, score FROM scores WHERE chat_id = ? ORDER BY score DESC LIMIT 10", (chat_id,))
        return await cursor.fetchall()

# --- GAME LOGIC & IMAGE GENERATION ---
def generate_game(chosen_words):
    for _ in range(100):
        grid = [['' for _ in range(GRID_SIZE)] for _ in range(GRID_SIZE)]
        target_words = {}
        directions = [(0, 1), (1, 0), (1, 1), (0, -1), (-1, 0), (-1, -1), (1, -1), (-1, 1)]
        
        all_placed = True
        for word in chosen_words:
            placed = False
            attempts = 0
            while not placed and attempts < 200:
                direction = random.choice(directions)
                r, c = random.randint(0, GRID_SIZE - 1), random.randint(0, GRID_SIZE - 1)
                
                if 0 <= r + direction[0] * (len(word) - 1) < GRID_SIZE and 0 <= c + direction[1] * (len(word) - 1) < GRID_SIZE:
                    can_place = True
                    for i in range(len(word)):
                        curr_r, curr_c = r + direction[0] * i, c + direction[1] * i
                        if grid[curr_r][curr_c] != '' and grid[curr_r][curr_c] != word[i]:
                            can_place = False
                            break
                    if can_place:
                        coords = []
                        for i in range(len(word)):
                            curr_r, curr_c = r + direction[0] * i, c + direction[1] * i
                            grid[curr_r][curr_c] = word[i]
                            coords.append((curr_r, curr_c))
                        target_words[word] = coords
                        placed = True
                attempts += 1
                
            if not placed:
                all_placed = False
                break 
                
        if all_placed:
            break 

    for r in range(GRID_SIZE):
        for c in range(GRID_SIZE):
            if grid[r][c] == '':
                grid[r][c] = random.choice(string.ascii_uppercase)
                
    return grid, target_words

def find_in_grid(grid, word):
    """Scans the grid dynamically to find the coordinates of unintended words."""
    directions = [(0, 1), (1, 0), (1, 1), (0, -1), (-1, 0), (-1, -1), (1, -1), (-1, 1)]
    for r in range(GRID_SIZE):
        for c in range(GRID_SIZE):
            if grid[r][c] == word[0]:
                for dr, dc in directions:
                    coords = []
                    valid = True
                    for i in range(len(word)):
                        nr, nc = r + dr * i, c + dc * i
                        if 0 <= nr < GRID_SIZE and 0 <= nc < GRID_SIZE and grid[nr][nc] == word[i]:
                            coords.append((nr, nc))
                        else:
                            valid = False
                            break
                    if valid:
                        return coords
    return None

def _create_grid_image_sync(game):
    cell_size = 50
    img_size = GRID_SIZE * cell_size
    
    base = Image.new('RGBA', (img_size, img_size), (255, 255, 255, 255))
    overlay = Image.new('RGBA', (img_size, img_size), (255, 255, 255, 0))
    
    draw_base = ImageDraw.Draw(base)
    draw_over = ImageDraw.Draw(overlay)
    
    for i in range(GRID_SIZE + 1):
        coord = i * cell_size
        draw_base.line([(coord, 0), (coord, img_size)], fill=(220, 220, 220, 255), width=1)
        draw_base.line([(0, coord), (img_size, coord)], fill=(220, 220, 220, 255), width=1)
        
    for idx, item in enumerate(game['found']):
        word = item['word']
        coords = game['target_words'].get(word)
        if not coords: continue
        color = COLORS[idx % len(COLORS)]
        
        r1, c1 = coords[0]
        r2, c2 = coords[-1]
        x1, y1 = c1 * cell_size + cell_size // 2, r1 * cell_size + cell_size // 2
        x2, y2 = c2 * cell_size + cell_size // 2, r2 * cell_size + cell_size // 2
        
        line_width = int(cell_size * 0.75)
        draw_over.line([(x1, y1), (x2, y2)], fill=color, width=line_width)
        r = line_width // 2
        draw_over.ellipse([x1 - r, y1 - r, x1 + r, y1 + r], fill=color)
        draw_over.ellipse([x2 - r, y2 - r, x2 + r, y2 + r], fill=color)
        
    img = Image.alpha_composite(base, overlay)
    draw_final = ImageDraw.Draw(img)
    
    try:
        font = ImageFont.load_default(size=int(cell_size * 0.6))
    except Exception:
        font = ImageFont.load_default()

    for r in range(GRID_SIZE):
        for c in range(GRID_SIZE):
            letter = game['grid'][r][c]
            bbox = font.getbbox(letter)
            text_w, text_h = bbox[2] - bbox[0], bbox[3] - bbox[1]
            x = c * cell_size + (cell_size - text_w) // 2
            y = r * cell_size + (cell_size - text_h) // 2 - 4 
            draw_final.text((x, y), letter, font=font, fill=(0, 0, 0, 255))
            
    buf = io.BytesIO()
    img.convert('RGB').save(buf, format='JPEG', quality=85)
    buf.seek(0)
    return buf

async def create_grid_image(game):
    return await asyncio.to_thread(_create_grid_image_sync, game)

def generate_game_text(chat_id: int):
    game = games[chat_id]
    total_words = WORDS_PER_GAME
    found_count = len(game["found"])
    
    found_str = ", ".join([item['word'].capitalize() for item in game["found"]]) if game["found"] else "None yet"
    return f"🎯 New Word-Grid game started\n\n🧩 Find the words by typing them in the chat!\n\n⏩ Words found: {found_str}\nTotal: {found_count}/{total_words}"

# --- GAME END & TIMER LOGIC ---
async def end_game_sequence(chat_id: int, reason: str = "win"):
    if chat_id not in games: return
    game = games[chat_id]
    
    if reason == "timeout": end_text = "⏳ Time out\n\n• Scores\n\n"
    elif reason == "stopped": end_text = "🛑 Game stopped by admin\n\n• Scores\n\n"
    else: end_text = "🎯 Game finished!\n\n• Scores\n\n"
        
    round_scores = {}
    for item in game["found"]:
        # Strip the " (Bonus!)" tag when calculating username scores for cleaner display
        username = item["username"]
        round_scores[username] = round_scores.get(username, 0) + 1
        
    if not round_scores: end_text += "No words found.\n"
    else:
        for name, score in sorted(round_scores.items(), key=lambda x: x[1], reverse=True):
            end_text += f"{name} - {score}\n"
            
    end_text += "\n🎯 /Newgame - start new game"
    
    if game.get("last_msg_id"):
        try: await bot.delete_message(chat_id, game["last_msg_id"])
        except Exception as e: logger.warning(f"Could not delete message: {e}")
            
    if "timer_task" in game and not game["timer_task"].done():
        game["timer_task"].cancel()

    try:
        await bot.send_message(chat_id, end_text)
    except Exception as e:
        logger.error(f"Failed to send end game message: {e}")
        
    del games[chat_id]

async def game_timer(chat_id: int):
    try:
        await asyncio.sleep(1800) # 30 minutes
        await end_game_sequence(chat_id, reason="timeout")
    except asyncio.CancelledError:
        pass 

# --- BOT HANDLERS ---
@dp.my_chat_member()
async def on_bot_added_to_group(event: ChatMemberUpdated):
    if event.new_chat_member.status in ["member", "administrator"] and event.old_chat_member.status not in ["member", "administrator"]:
        chat = event.chat
        link = f"@{chat.username}" if chat.username else "Private Group (No public link)"
        try: await bot.send_message(NOTIFICATION_GROUP, f"🟢 **Bot added to a new group!**\n\n**Name:** {chat.title}\n**ID:** {chat.id}\n**Link:** {link}", parse_mode="Markdown")
        except Exception as e: logger.error(f"Notification error: {e}")

@dp.message(Command("Total", ignore_case=True))
async def cmd_total(message: Message):
    if message.from_user.id != ADMIN_ID: return 
    async with aiosqlite.connect("scores.db") as db:
        cursor = await db.execute("SELECT COUNT(*) FROM users")
        row = await cursor.fetchone()
    await message.answer(f"📊 **Total unique users tracked:** {row[0] if row else 0}")

@dp.message(Command("start", ignore_case=True))
async def cmd_start(message: Message):
    asyncio.create_task(track_user(message.from_user.id))
    await message.answer("Hello! I am the Word Grid Bot. Use /Newgame to start playing, /profile to see your score, and /Top10 for the leaderboard.")

@dp.message(Command("Newgame", "newgame", ignore_case=True))
async def cmd_newgame(message: Message):
    asyncio.create_task(track_user(message.from_user.id))
    chat_id = message.chat.id
    
    if chat_id in games:
        if "timer_task" in games[chat_id]:
            games[chat_id]["timer_task"].cancel()
        if games[chat_id].get("last_msg_id"):
            try: await bot.delete_message(chat_id, games[chat_id]["last_msg_id"])
            except Exception: pass
    
    chosen_words = await get_and_set_wordset(chat_id)
    grid, target_words = generate_game(chosen_words)
    
    games[chat_id] = {
        "grid": grid,
        "target_words": target_words,
        "found": [],
        "last_msg_id": None,
        "lock": asyncio.Lock(),
        "timer_task": asyncio.create_task(game_timer(chat_id))
    }
    
    text = generate_game_text(chat_id)
    img_buf = await create_grid_image(games[chat_id])
    photo = BufferedInputFile(img_buf.read(), filename="grid.jpg")
    
    sent_msg = await message.answer_photo(photo=photo, caption=text)
    games[chat_id]["last_msg_id"] = sent_msg.message_id

@dp.message(Command("stop", ignore_case=True))
async def cmd_stop(message: Message):
    chat_id = message.chat.id
    if chat_id not in games:
        await message.answer("There is no active game to stop.")
        return

    try:
        member = await bot.get_chat_member(chat_id, message.from_user.id)
        if member.status not in ["administrator", "creator"]:
            await message.answer("⚠️ Only group admins can stop the game.")
            return
    except Exception:
        pass 
        
    await end_game_sequence(chat_id, reason="stopped")

@dp.message(Command("profile", ignore_case=True))
async def cmd_profile(message: Message):
    asyncio.create_task(track_user(message.from_user.id))
    score = await get_user_score(message.from_user.id, message.chat.id)
    await message.answer(f"👤 {message.from_user.first_name}, your personal score in this chat is: {score}")

@dp.message(Command("Top10", "top10", ignore_case=True))
async def cmd_top10(message: Message):
    asyncio.create_task(track_user(message.from_user.id))
    top_players = await get_top_10(message.chat.id)
    if not top_players:
        await message.answer("No scores recorded yet!")
        return
        
    text = "🏆 **Top 10 Scores** 🏆\n\n"
    for i, (username, score) in enumerate(top_players, 1):
        text += f"{i}. {username} - {score}\n"
    await message.answer(text)

@dp.message(F.text)
async def check_word(message: Message):
    chat_id = message.chat.id
    if chat_id not in games: return

    game = games[chat_id]
    attempt = message.text.strip().upper()
    
    # Require 3+ letter words
    if len(attempt) < 3: return

    async with game["lock"]:
        # Prevent double claiming
        if attempt in [f["word"].replace(" (Bonus!)", "") for f in game["found"]]: return
        
        matched_coords = None
        is_bonus = False

        # Check target words
        if attempt in game["target_words"]:
            matched_coords = game["target_words"][attempt]
        # Check dictionary
        elif attempt in ENGLISH_DICTIONARY:
            matched_coords = find_in_grid(game["grid"], attempt)
            if matched_coords:
                is_bonus = True

        if not matched_coords: return
            
        display_word = attempt + (" (Bonus!)" if is_bonus else "")
        game["found"].append({"username": message.from_user.first_name, "word": display_word})
        
        if is_bonus:
            game["target_words"][display_word] = matched_coords
        
        asyncio.create_task(track_user(message.from_user.id))
        asyncio.create_task(add_score(message.from_user.id, chat_id, message.from_user.first_name, 1)) # Exactly 1 point for every valid word

        if game.get("last_msg_id"):
            try: await bot.delete_message(chat_id, game["last_msg_id"])
            except Exception: pass 

        if len(game["found"]) >= WORDS_PER_GAME:
            await end_game_sequence(chat_id, reason="win")
        else:
            text = generate_game_text(chat_id)
            img_buf = await create_grid_image(game) 
            photo = BufferedInputFile(img_buf.read(), filename="grid.jpg")
            
            try:
                sent_msg = await message.answer_photo(photo=photo, caption=text)
                game["last_msg_id"] = sent_msg.message_id
            except Exception as e:
                logger.error(f"Failed to send updated grid: {e}")

async def set_bot_commands():
    commands = [
        BotCommand(command="newgame", description="Start a new Word Grid game"),
        BotCommand(command="profile", description="View your personal score"),
        BotCommand(command="top10", description="View the leaderboard"),
        BotCommand(command="stop", description="Stop the current game (Admins)")
    ]
    await bot.set_my_commands(commands)

async def main():
    load_dictionary() # Loads the 10k words into RAM
    
    logger.info("Initializing database...")
    await init_db()
    
    logger.info("Setting bot commands menu...")
    await set_bot_commands()
    
    logger.info("Bot is running and listening for updates...")
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Bot shut down gracefully.")
