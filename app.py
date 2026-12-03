"""Telegram buyurtma boti: katalog, savatcha, mijoz profili va admin paneli."""

from __future__ import annotations

import html
import hashlib
import json
import logging
import math
import os
import re
import secrets
import time
from datetime import datetime
from threading import Lock
from typing import Optional

import telebot
from dotenv import load_dotenv
from flask import Flask, abort, jsonify, request
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    create_engine,
    func,
)
from sqlalchemy.orm import declarative_base, sessionmaker


# -----------------------------------------------------------------------------
# Sozlamalar
# -----------------------------------------------------------------------------

load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("order_bot")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()


def parse_admin_ids(raw_value: str) -> set[int]:
    """ADMIN_IDS qiymatidan vergul/bo'sh joy bilan ajratilgan Telegram ID'larni oladi."""
    parsed: set[int] = set()
    invalid_values: list[str] = []
    for value in re.split(r"[,;\s]+", raw_value or ""):
        value = value.strip()
        if not value:
            continue
        if value.isdecimal() and int(value) > 0:
            parsed.add(int(value))
        else:
            invalid_values.append(value)
    if invalid_values:
        logger.warning("ADMIN_IDS ichida noto'g'ri qiymatlar e'tiborsiz qoldirildi: %s", ", ".join(invalid_values))
    return parsed


# ADMIN_IDS asosiy nom. ADMIN_ID eski/yakka sozlama uchun zaxira alias sifatida qabul qilinadi.
ADMIN_IDS_RAW = (os.getenv("ADMIN_IDS") or os.getenv("ADMIN_ID") or "").strip()
ADMIN_IDS = parse_admin_ids(ADMIN_IDS_RAW)

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN topilmadi. .env faylini yoki Render Environment sozlamalarini tekshiring.")
if not ADMIN_IDS:
    logger.warning(
        "ADMIN_IDS sozlanmagan. Ilova ishga tushadi, ammo admin funksiyalari va buyurtma berish "
        "ADMIN_IDS Render Environment'da to'ldirilguncha ishlamaydi. Telegram'da /myid yuboring."
    )

CURRENCY = os.getenv("CURRENCY", "so'm").strip() or "so'm"
DATABASE_URL = (os.getenv("DATABASE_URL") or "sqlite:///bot.db").strip()
RENDER_EXTERNAL_URL = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "").strip() or secrets.token_urlsafe(32)
if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", WEBHOOK_SECRET):
    logging.warning("WEBHOOK_SECRET formati Telegram talablariga mos emas; yangi maxfiy kalit yaratildi.")
    WEBHOOK_SECRET = secrets.token_urlsafe(32)

if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg2://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg2://", 1)

# -----------------------------------------------------------------------------
# Ma'lumotlar bazasi (SQLite lokalda, PostgreSQL serverda)
# -----------------------------------------------------------------------------

Base = declarative_base()


class User(Base):
    __tablename__ = "users"

    tg_id = Column(BigInteger, primary_key=True)
    username = Column(String(100), nullable=True)
    first_name = Column(String(200), nullable=True)
    last_name = Column(String(200), nullable=True)
    language_code = Column(String(20), nullable=True)
    phone = Column(String(40), nullable=True)
    address = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class Item(Base):
    __tablename__ = "items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    category = Column(String(100), nullable=False, default="Umumiy")
    name = Column(String(200), nullable=False)
    description = Column(Text, nullable=False, default="")
    price = Column(Numeric(14, 2), nullable=False)
    photo_file_id = Column(String(300), nullable=True)
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class CartItem(Base):
    __tablename__ = "cart_items"

    user_id = Column(BigInteger, ForeignKey("users.tg_id", ondelete="CASCADE"), primary_key=True)
    item_id = Column(Integer, ForeignKey("items.id", ondelete="CASCADE"), primary_key=True)
    quantity = Column(Integer, nullable=False, default=1)


class Order(Base):
    __tablename__ = "orders"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("users.tg_id"), nullable=False)
    customer_name = Column(String(200), nullable=False)
    username = Column(String(100), nullable=True)
    phone = Column(String(40), nullable=False)
    address = Column(Text, nullable=False)
    comment = Column(Text, nullable=True)
    items_json = Column(Text, nullable=False)
    total = Column(Numeric(14, 2), nullable=False)
    status = Column(String(30), nullable=False, default="new")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class Setting(Base):
    __tablename__ = "settings"

    key = Column(String(100), primary_key=True)
    value = Column(Text, nullable=False, default="")


engine_args = {"pool_pre_ping": True}
if DATABASE_URL.startswith("sqlite"):
    engine_args["connect_args"] = {"check_same_thread": False}
engine = create_engine(DATABASE_URL, **engine_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_database() -> None:
    Base.metadata.create_all(bind=engine)
    defaults = {
        "owner_name": os.getenv("OWNER_NAME", "Bot egasi"),
        "owner_phone": os.getenv("OWNER_PHONE", ""),
        "owner_username": os.getenv("OWNER_USERNAME", ""),
        "owner_about": os.getenv("OWNER_ABOUT", "Buyurtmalar va xizmatlar bo'yicha murojaat qiling."),
    }
    with SessionLocal() as session:
        for key, value in defaults.items():
            if session.get(Setting, key) is None:
                session.add(Setting(key=key, value=value))
        session.commit()


init_database()


# -----------------------------------------------------------------------------
# Bot va yordamchi funksiyalar
# -----------------------------------------------------------------------------

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML", threaded=True, num_threads=4)
app = Flask(__name__)
webhook_lock = Lock()
webhook_registered = False

# Suhbat holatlari: telefon, manzil, izoh, qidiruv yoki mahsulot rasmi.
user_states: dict[int, dict] = {}

STATUS_LABELS = {
    "new": "🆕 Yangi",
    "accepted": "✅ Tasdiqlandi",
    "processing": "⚙️ Tayyorlanmoqda",
    "shipping": "🚚 Yetkazilmoqda",
    "done": "🏁 Yakunlandi",
    "cancelled": "❌ Bekor qilindi",
}
STATUS_BUTTONS = [
    ("accepted", "✅ Tasdiqlash"),
    ("processing", "⚙️ Jarayonda"),
    ("shipping", "🚚 Yetkazish"),
    ("done", "🏁 Yakunlash"),
    ("cancelled", "❌ Bekor qilish"),
]


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def esc(value: object) -> str:
    return html.escape(str(value or ""), quote=True)


def money(value: object) -> str:
    try:
        amount = int(round(float(value)))
    except (TypeError, ValueError):
        amount = 0
    return f"{amount:,}".replace(",", " ") + f" {CURRENCY}"


def valid_phone(value: str) -> bool:
    digits = re.sub(r"\D", "", value or "")
    return 9 <= len(digits) <= 15


def normalize_phone(value: str) -> str:
    value = (value or "").strip()
    return value if value.startswith("+") else re.sub(r"\s+", "", value)


def ensure_user(tg_user) -> User:
    with SessionLocal() as session:
        user = session.get(User, tg_user.id)
        if user is None:
            user = User(tg_id=tg_user.id)
            session.add(user)
        user.username = tg_user.username
        user.first_name = tg_user.first_name
        user.last_name = tg_user.last_name
        user.language_code = getattr(tg_user, "language_code", None)
        user.updated_at = datetime.utcnow()
        session.commit()
        session.refresh(user)
        # Session yopilganda ham kerakli ustunlar obyekt ichida qoladi.
        return user


def get_owner_profile() -> dict[str, str]:
    with SessionLocal() as session:
        rows = session.query(Setting).all()
        result = {row.key: row.value for row in rows}
    return {
        "name": result.get("owner_name", "Bot egasi"),
        "phone": result.get("owner_phone", ""),
        "username": result.get("owner_username", ""),
        "about": result.get("owner_about", ""),
    }


def set_setting(key: str, value: str) -> None:
    with SessionLocal() as session:
        row = session.get(Setting, key)
        if row is None:
            row = Setting(key=key, value=value)
            session.add(row)
        else:
            row.value = value
        session.commit()


def main_keyboard(user_id: int) -> telebot.types.ReplyKeyboardMarkup:
    keyboard = telebot.types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    keyboard.row("🛍 Katalog", "🛒 Savatcha")
    keyboard.row("👤 Profilim", "📦 Buyurtmalarim")
    keyboard.row("👨‍💼 Sotuvchi haqida", "🔎 Qidirish")
    keyboard.row("☎️ Aloqa")
    if is_admin(user_id):
        keyboard.row("🛠 Admin panel")
    return keyboard


def contact_keyboard() -> telebot.types.ReplyKeyboardMarkup:
    keyboard = telebot.types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
    keyboard.add(telebot.types.KeyboardButton("📱 Raqamimni yuborish", request_contact=True))
    keyboard.add(telebot.types.KeyboardButton("❌ Bekor qilish"))
    return keyboard


def order_note_keyboard() -> telebot.types.ReplyKeyboardMarkup:
    keyboard = telebot.types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
    keyboard.add(telebot.types.KeyboardButton("⏭ O'tkazib yuborish"))
    keyboard.add(telebot.types.KeyboardButton("❌ Bekor qilish"))
    return keyboard


def get_active_items() -> list[Item]:
    with SessionLocal() as session:
        return session.query(Item).filter(Item.active.is_(True)).order_by(Item.category, Item.name).all()


def get_cart_data(user_id: int) -> tuple[list[dict], float]:
    rows: list[dict] = []
    total = 0.0
    with SessionLocal() as session:
        cart_rows = (
            session.query(CartItem, Item)
            .join(Item, Item.id == CartItem.item_id)
            .filter(CartItem.user_id == user_id, Item.active.is_(True))
            .order_by(Item.name)
            .all()
        )
        for cart, item in cart_rows:
            row_total = float(item.price) * cart.quantity
            total += row_total
            rows.append({
                "id": item.id,
                "name": item.name,
                "price": float(item.price),
                "quantity": cart.quantity,
                "row_total": row_total,
            })
    return rows, total


def add_to_cart(user_id: int, item_id: int, delta: int = 1) -> bool:
    with SessionLocal() as session:
        item = session.get(Item, item_id)
        if item is None or not item.active:
            return False
        cart = session.get(CartItem, (user_id, item_id))
        if cart is None and delta > 0:
            session.add(CartItem(user_id=user_id, item_id=item_id, quantity=delta))
        elif cart is not None:
            cart.quantity += delta
            if cart.quantity <= 0:
                session.delete(cart)
        session.commit()
        return True


def clear_cart(user_id: int) -> None:
    with SessionLocal() as session:
        session.query(CartItem).filter(CartItem.user_id == user_id).delete(synchronize_session=False)
        session.commit()


def category_key(category: str) -> str:
    return hashlib.sha256(category.encode("utf-8")).hexdigest()[:12]


def show_catalog(chat_id: int, user_id: int) -> None:
    items = get_active_items()
    if not items:
        bot.send_message(chat_id, "Hozircha katalogga mahsulot yoki xizmat qo'shilmagan.")
        return

    categories = sorted({item.category for item in items}, key=str.casefold)
    markup = telebot.types.InlineKeyboardMarkup(row_width=2)
    for category in categories[:48]:
        markup.add(telebot.types.InlineKeyboardButton(
            f"📂 {category[:45]}", callback_data=f"category:{category_key(category)}"
        ))
    markup.add(telebot.types.InlineKeyboardButton("📋 Barcha mahsulotlar", callback_data="all_items"))
    bot.send_message(
        chat_id,
        "🛍 <b>Katalog</b>\nAvval kategoriya tanlang yoki barcha mahsulotlarni ko'ring:",
        reply_markup=markup,
    )


def show_items_list(chat_id: int, category: Optional[str] = None) -> None:
    items = get_active_items()
    if category is not None:
        items = [item for item in items if item.category == category]
    if not items:
        bot.send_message(chat_id, "Bu kategoriyada hozircha mahsulot yo'q.")
        return
    markup = telebot.types.InlineKeyboardMarkup(row_width=1)
    for item in items[:50]:
        title = f"{item.name[:45]} — {money(item.price)}"
        markup.add(telebot.types.InlineKeyboardButton(title, callback_data=f"item:{item.id}"))
    markup.add(telebot.types.InlineKeyboardButton("↩️ Kategoriyalar", callback_data="catalog"))
    heading = "📋 <b>Barcha mahsulotlar</b>" if category is None else f"📂 <b>{esc(category)}</b>"
    bot.send_message(chat_id, heading + "\nKerakli mahsulotni tanlang:", reply_markup=markup)
    if len(items) > 50:
        bot.send_message(chat_id, "Bu ro'yxatda 50 tadan ko'p mahsulot bor. Qidiruvdan ham foydalanishingiz mumkin.")


def show_item(chat_id: int, item_id: int) -> None:
    with SessionLocal() as session:
        item = session.get(Item, item_id)
        if item is None or not item.active:
            bot.send_message(chat_id, "Bu mahsulot hozir mavjud emas.")
            return
        name = item.name
        category = item.category
        description = item.description
        price = item.price
        photo_id = item.photo_file_id
    markup = telebot.types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        telebot.types.InlineKeyboardButton("➕ Savatchaga", callback_data=f"add:{item_id}"),
        telebot.types.InlineKeyboardButton("🛒 Savatchani ko'rish", callback_data="cart"),
    )
    text = (
        f"<b>{esc(name)}</b>\n"
        f"📂 Kategoriya: {esc(category)}\n"
        f"💰 Narxi: <b>{money(price)}</b>\n\n"
        f"{esc(description) if description else 'Tavsif hozircha kiritilmagan.'}"
    )
    if photo_id:
        if len(text) <= 1000:
            bot.send_photo(chat_id, photo_id, caption=text, reply_markup=markup)
        else:
            short_caption = (
                f"<b>{esc(name)}</b>\n"
                f"📂 Kategoriya: {esc(category)}\n"
                f"💰 Narxi: <b>{money(price)}</b>"
            )
            bot.send_photo(chat_id, photo_id, caption=short_caption, reply_markup=markup)
            bot.send_message(chat_id, esc(description))
    else:
        bot.send_message(chat_id, text, reply_markup=markup)


def render_cart(chat_id: int, user_id: int, edit_message_id: Optional[int] = None) -> None:
    rows, total = get_cart_data(user_id)
    markup = telebot.types.InlineKeyboardMarkup(row_width=3)
    if not rows:
        text = "🛒 <b>Savatchangiz bo'sh.</b>\nKatalogdan mahsulot tanlashingiz mumkin."
        if edit_message_id:
            try:
                bot.edit_message_text(text, chat_id, edit_message_id)
                return
            except Exception:
                pass
        bot.send_message(chat_id, text)
        return

    lines = ["🛒 <b>Savatchangiz</b>"]
    for row in rows:
        lines.append(
            f"• {esc(row['name'])} × {row['quantity']} = <b>{money(row['row_total'])}</b>"
        )
        markup.row(
            telebot.types.InlineKeyboardButton("➖", callback_data=f"minus:{row['id']}"),
            telebot.types.InlineKeyboardButton(str(row["quantity"]), callback_data="noop"),
            telebot.types.InlineKeyboardButton("➕", callback_data=f"plus:{row['id']}"),
        )
    lines.append(f"\n💳 <b>Jami: {money(total)}</b>")
    markup.row(telebot.types.InlineKeyboardButton("✅ Buyurtma berish", callback_data="checkout"))
    markup.row(telebot.types.InlineKeyboardButton("🗑 Savatchani tozalash", callback_data="clear_cart"))

    text = "\n".join(lines)
    if edit_message_id:
        try:
            bot.edit_message_text(text, chat_id, edit_message_id, reply_markup=markup)
            return
        except Exception:
            pass
    bot.send_message(chat_id, text, reply_markup=markup)


def format_owner_profile() -> str:
    profile = get_owner_profile()
    username = profile["username"].strip()
    if username and not username.startswith("@"):
        username = "@" + username
    parts = [
        "👨‍💼 <b>Sotuvchi profili</b>",
        f"👤 Ism: {esc(profile['name'])}",
    ]
    if profile["phone"]:
        parts.append(f"📞 Telefon: {esc(profile['phone'])}")
    if username:
        parts.append(f"🔗 Telegram: {esc(username)}")
    if profile["about"]:
        parts.append(f"\n{esc(profile['about'])}")
    return "\n".join(parts)


def show_customer_profile(chat_id: int, tg_user) -> None:
    user = ensure_user(tg_user)
    name = " ".join(part for part in [user.first_name, user.last_name] if part) or "Ko'rsatilmagan"
    username = f"@{user.username}" if user.username else "Ko'rsatilmagan"
    phone = user.phone or "Hali yuborilmagan"
    address = user.address or "Hali kiritilmagan"
    text = (
        "👤 <b>Sizning profilingiz</b>\n\n"
        f"🆔 Telegram ID: <code>{user.tg_id}</code>\n"
        f"👤 Ism: {esc(name)}\n"
        f"🔗 Username: {esc(username)}\n"
        f"🌐 Til: {esc(user.language_code or 'Noma’lum')}\n"
        f"📞 Telefon: {esc(phone)}\n"
        f"📍 Manzil: {esc(address)}\n\n"
        "Telegram bot telefon raqamingizni faqat o'zingiz ulashganingizdan keyin saqlaydi."
    )
    bot.send_message(chat_id, text)


def show_my_orders(chat_id: int, user_id: int) -> None:
    with SessionLocal() as session:
        orders = (
            session.query(Order)
            .filter(Order.user_id == user_id)
            .order_by(Order.created_at.desc())
            .limit(10)
            .all()
        )
    if not orders:
        bot.send_message(chat_id, "Siz hali buyurtma bermagansiz.")
        return
    lines = ["📦 <b>Oxirgi buyurtmalaringiz</b>"]
    for order in orders:
        lines.append(
            f"\n<b>#{order.id}</b> — {money(order.total)}\n"
            f"Holati: {STATUS_LABELS.get(order.status, order.status)}\n"
            f"Sana: {order.created_at.strftime('%d.%m.%Y %H:%M')}"
        )
    bot.send_message(chat_id, "\n".join(lines))


def order_items_text(items_json: str) -> str:
    try:
        items = json.loads(items_json)
    except (TypeError, json.JSONDecodeError):
        return "Ma'lumotni o'qib bo'lmadi."
    return "\n".join(
        f"• {esc(row.get('name', 'Noma’lum'))} × {int(row.get('quantity', 1))} — {money(row.get('row_total', 0))}"
        for row in items
    ) or "Mahsulotlar topilmadi."


def format_order(order: Order) -> str:
    username = f"@{order.username}" if order.username else "Yo'q"
    return (
        f"📦 <b>Buyurtma #{order.id}</b>\n"
        f"👤 Mijoz: {esc(order.customer_name)}\n"
        f"🔗 Username: {esc(username)}\n"
        f"🆔 Telegram ID: <code>{order.user_id}</code>\n"
        f"📞 Telefon: {esc(order.phone)}\n"
        f"📍 Manzil: {esc(order.address)}\n"
        f"📝 Izoh: {esc(order.comment or 'Yo‘q')}\n\n"
        f"{order_items_text(order.items_json)}\n\n"
        f"💳 <b>Jami: {money(order.total)}</b>\n"
        f"📌 Holati: <b>{STATUS_LABELS.get(order.status, order.status)}</b>\n"
        f"🕒 {order.created_at.strftime('%d.%m.%Y %H:%M')}"
    )


def order_admin_markup(order_id: int) -> telebot.types.InlineKeyboardMarkup:
    markup = telebot.types.InlineKeyboardMarkup(row_width=2)
    buttons = [
        telebot.types.InlineKeyboardButton(label, callback_data=f"ost:{order_id}:{status}")
        for status, label in STATUS_BUTTONS
    ]
    markup.add(*buttons)
    return markup


def notify_admins_about_order(order_id: int) -> None:
    if not ADMIN_IDS:
        logger.error("Buyurtma #%s uchun admin xabari yuborilmadi: ADMIN_IDS sozlanmagan.", order_id)
        return
    with SessionLocal() as session:
        order = session.get(Order, order_id)
        if order is None:
            return
        text = format_order(order)
    for admin_id in ADMIN_IDS:
        try:
            bot.send_message(admin_id, "🔔 <b>Yangi buyurtma!</b>\n\n" + text, reply_markup=order_admin_markup(order_id))
        except Exception:
            logger.exception("Admin %s ga buyurtma xabari yuborilmadi", admin_id)


def finish_checkout(user_id: int, chat_id: int, comment: str = "") -> None:
    with SessionLocal() as session:
        user = session.get(User, user_id)
        if user is None or not user.phone or not user.address:
            bot.send_message(chat_id, "Telefon yoki manzil ma'lumoti yetishmayapti. Buyurtmani qayta boshlang.")
            user_states.pop(user_id, None)
            return

        cart_rows = (
            session.query(CartItem, Item)
            .join(Item, Item.id == CartItem.item_id)
            .filter(CartItem.user_id == user_id, Item.active.is_(True))
            .all()
        )
        if not cart_rows:
            bot.send_message(chat_id, "Savatchangiz bo'sh. Avval katalogdan mahsulot tanlang.")
            user_states.pop(user_id, None)
            return

        items_snapshot = []
        total = 0.0
        for cart, item in cart_rows:
            row_total = float(item.price) * cart.quantity
            total += row_total
            items_snapshot.append({
                "item_id": item.id,
                "name": item.name,
                "price": float(item.price),
                "quantity": cart.quantity,
                "row_total": row_total,
            })

        order = Order(
            user_id=user_id,
            customer_name=" ".join(part for part in [user.first_name, user.last_name] if part) or "Mijoz",
            username=user.username,
            phone=user.phone,
            address=user.address,
            comment=comment,
            items_json=json.dumps(items_snapshot, ensure_ascii=False),
            total=total,
            status="new",
        )
        session.add(order)
        session.flush()
        order_id = order.id
        session.query(CartItem).filter(CartItem.user_id == user_id).delete(synchronize_session=False)
        session.commit()

    user_states.pop(user_id, None)
    bot.send_message(
        chat_id,
        f"🎉 <b>Buyurtmangiz qabul qilindi!</b>\n\n"
        f"Buyurtma raqami: <b>#{order_id}</b>\n"
        f"Jami: <b>{money(total)}</b>\n"
        "Buyurtma holati o'zgarganda sizga xabar beramiz.",
        reply_markup=main_keyboard(user_id),
    )
    notify_admins_about_order(order_id)


def start_checkout(chat_id: int, user_id: int) -> None:
    if not ADMIN_IDS:
        bot.send_message(
            chat_id,
            "⚠️ Bot egasi hali administrator Telegram ID raqamini sozlamagan.\n"
            "Buyurtmalar vaqtincha qabul qilinmaydi. Bot egasi Telegram'da /myid buyrug'i orqali "
            "ID raqamini olib, Render → Environment bo'limidagi ADMIN_IDS qiymatiga kiritishi kerak.",
        )
        return
    rows, _ = get_cart_data(user_id)
    if not rows:
        bot.send_message(chat_id, "Savatchangiz bo'sh. Avval katalogdan mahsulot tanlang.")
        return
    user_states[user_id] = {"step": "phone"}
    with SessionLocal() as session:
        user = session.get(User, user_id)
        saved_phone = user.phone if user else None
    prompt = "📱 Telefon raqamingizni yuboring yoki +998... ko'rinishida yozing."
    if saved_phone:
        prompt += f"\nHozirgi raqamingiz: <b>{esc(saved_phone)}</b>"
    bot.send_message(chat_id, prompt, reply_markup=contact_keyboard())


def admin_help_text() -> str:
    return (
        "🛠 <b>Admin buyruqlari</b>\n\n"
        "<code>/additem kategoriya | nomi | narxi | tavsif</code> — mahsulot qo'shish\n"
        "<code>/delitem ID</code> — mahsulotni o'chirish\n"
        "<code>/items</code> — katalogdagi mahsulotlar\n"
        "<code>/setphoto ID</code> — keyingi yuborilgan rasmni mahsulotga biriktirish\n"
        "<code>/removephoto ID</code> — mahsulot rasmini olib tashlash\n"
        "<code>/orders</code> — oxirgi buyurtmalar\n"
        "<code>/order ID</code> — buyurtma tafsilotlari\n"
        "<code>/stats</code> — statistika\n"
        "<code>/setprofile ism | telefon | username | haqida</code> — sotuvchi profilini sozlash\n"
        "<code>/broadcast xabar</code> — mijozlarga xabar yuborish\n"
        "<code>/myid</code> — Telegram ID ni ko'rish\n"
        "<code>/cancel</code> — joriy amalni bekor qilish"
    )


# -----------------------------------------------------------------------------
# Foydalanuvchi buyruqlari
# -----------------------------------------------------------------------------

@bot.message_handler(commands=["start"])
def handle_start(message):
    ensure_user(message.from_user)
    name = esc(message.from_user.first_name or "do'st")
    bot.send_message(
        message.chat.id,
        f"Assalomu alaykum, <b>{name}</b>! 👋\n\n"
        "Bu bot orqali mahsulot va xizmatlarni ko'rishingiz, savatchaga qo'shishingiz "
        "va buyurtma berishingiz mumkin.\n\nKerakli bo'limni tanlang:",
        reply_markup=main_keyboard(message.from_user.id),
    )


@bot.message_handler(commands=["help"])
def handle_help(message):
    text = (
        "ℹ️ <b>Botdan foydalanish</b>\n\n"
        "Katalogdan mahsulot tanlang, savatchaga qo'shing va «Buyurtma berish» tugmasini bosing.\n"
        "Ma'lumotlaringizni o'chirish uchun /delete_my_data buyrug'idan foydalaning."
    )
    if is_admin(message.from_user.id):
        text += "\n\n" + admin_help_text()
    bot.send_message(message.chat.id, text, reply_markup=main_keyboard(message.from_user.id))


@bot.message_handler(commands=["cancel"])
def handle_cancel(message):
    user_states.pop(message.from_user.id, None)
    bot.send_message(message.chat.id, "Joriy amal bekor qilindi.", reply_markup=main_keyboard(message.from_user.id))


@bot.message_handler(commands=["myid"])
def handle_myid(message):
    ensure_user(message.from_user)
    response = f"Sizning Telegram ID: <code>{message.from_user.id}</code>"
    if not ADMIN_IDS:
        response += (
            "\n\n⚠️ Botda admin ID hali sozlanmagan. Yuqoridagi raqamni nusxalang va "
            "Render → telegram-order-bot → Environment bo'limida ADMIN_IDS kalitiga qiymat qilib kiriting. "
            "So'ng Save Changes / Redeploy qiling."
        )
    elif is_admin(message.from_user.id):
        response += "\n\n✅ Siz bot administratori sifatida sozlangansiz."
    bot.reply_to(message, response)


@bot.message_handler(commands=["delete_my_data"])
def handle_delete_my_data(message):
    user_id = message.from_user.id
    with SessionLocal() as session:
        session.query(CartItem).filter(CartItem.user_id == user_id).delete(synchronize_session=False)
        session.query(Order).filter(Order.user_id == user_id).delete(synchronize_session=False)
        user = session.get(User, user_id)
        if user is not None:
            session.delete(user)
        session.commit()
    user_states.pop(user_id, None)
    bot.send_message(
        message.chat.id,
        "✅ Profilingiz, telefon/manzil ma'lumotlaringiz, savatchangiz va buyurtma tarixingiz o'chirildi. "
        "Yangi buyurtma berish uchun /start ni bosing.",
        reply_markup=telebot.types.ReplyKeyboardRemove(),
    )


@bot.message_handler(commands=["admin"])
def handle_admin(message):
    if not is_admin(message.from_user.id):
        bot.reply_to(message, "Bu bo'lim faqat administrator uchun.")
        return
    bot.send_message(message.chat.id, admin_help_text(), reply_markup=main_keyboard(message.from_user.id))


# -----------------------------------------------------------------------------
# Admin buyruqlari
# -----------------------------------------------------------------------------

def admin_only(message) -> bool:
    if not is_admin(message.from_user.id):
        bot.reply_to(message, "⛔ Bu buyruq faqat administrator uchun.")
        return False
    return True


@bot.message_handler(commands=["additem"])
def handle_additem(message):
    if not admin_only(message):
        return
    raw = message.text.partition(" ")[2].strip()
    parts = [part.strip() for part in raw.split("|", 3)]
    if len(parts) != 4 or not all(parts):
        bot.reply_to(message, "Format:\n<code>/additem Kategoriya | Nomi | Narxi | Tavsif</code>")
        return
    category, name, price_text, description = parts
    try:
        price = float(price_text.replace(" ", "").replace(",", "."))
        if not math.isfinite(price) or price <= 0:
            raise ValueError
    except ValueError:
        bot.reply_to(message, "Narx musbat son bo'lishi kerak. Masalan: <code>150000</code>")
        return
    with SessionLocal() as session:
        item = Item(category=category[:100], name=name[:200], price=price, description=description)
        session.add(item)
        session.commit()
        item_id = item.id
    bot.reply_to(message, f"✅ Mahsulot qo'shildi. ID: <code>{item_id}</code>\nRasm qo'shish: <code>/setphoto {item_id}</code>")


@bot.message_handler(commands=["delitem"])
def handle_delitem(message):
    if not admin_only(message):
        return
    try:
        item_id = int(message.text.partition(" ")[2].strip())
    except ValueError:
        bot.reply_to(message, "Format: <code>/delitem ID</code>")
        return
    with SessionLocal() as session:
        item = session.get(Item, item_id)
        if item is None:
            bot.reply_to(message, "Bunday ID dagi mahsulot topilmadi.")
            return
        item.active = False
        session.query(CartItem).filter(CartItem.item_id == item_id).delete(synchronize_session=False)
        session.commit()
    bot.reply_to(message, f"✅ #{item_id} mahsulot katalogdan olib tashlandi.")


@bot.message_handler(commands=["items"])
def handle_items(message):
    if not admin_only(message):
        return
    items = get_active_items()
    if not items:
        bot.reply_to(message, "Katalog hozircha bo'sh.")
        return
    lines = ["📋 <b>Mahsulotlar</b>"]
    for item in items:
        lines.append(f"#{item.id} — {esc(item.name)} | {money(item.price)} | {esc(item.category)}")
    bot.send_message(message.chat.id, "\n".join(lines))


@bot.message_handler(commands=["setphoto"])
def handle_setphoto(message):
    if not admin_only(message):
        return
    try:
        item_id = int(message.text.partition(" ")[2].strip())
    except ValueError:
        bot.reply_to(message, "Format: <code>/setphoto ID</code>")
        return
    with SessionLocal() as session:
        item = session.get(Item, item_id)
        if item is None:
            bot.reply_to(message, "Mahsulot topilmadi.")
            return
    user_states[message.from_user.id] = {"step": "photo", "item_id": item_id}
    bot.reply_to(message, f"#{item_id} mahsulot uchun rasmni yuboring. Bekor qilish: /cancel")


@bot.message_handler(commands=["removephoto"])
def handle_removephoto(message):
    if not admin_only(message):
        return
    try:
        item_id = int(message.text.partition(" ")[2].strip())
    except ValueError:
        bot.reply_to(message, "Format: <code>/removephoto ID</code>")
        return
    with SessionLocal() as session:
        item = session.get(Item, item_id)
        if item is None:
            bot.reply_to(message, "Mahsulot topilmadi.")
            return
        item.photo_file_id = None
        session.commit()
    bot.reply_to(message, "Mahsulot rasmi olib tashlandi.")


@bot.message_handler(commands=["setprofile"])
def handle_setprofile(message):
    if not admin_only(message):
        return
    raw = message.text.partition(" ")[2].strip()
    parts = [part.strip() for part in raw.split("|", 3)]
    if len(parts) != 4 or not parts[0]:
        bot.reply_to(message, "Format:\n<code>/setprofile Ism | Telefon | username | Biz haqimizda</code>")
        return
    keys = ["owner_name", "owner_phone", "owner_username", "owner_about"]
    for key, value in zip(keys, parts):
        set_setting(key, value)
    bot.reply_to(message, "✅ Sotuvchi profili yangilandi. Endi mijozlar «Sotuvchi haqida» bo'limida ko'rishadi.")


@bot.message_handler(commands=["orders"])
def handle_orders(message):
    if not admin_only(message):
        return
    with SessionLocal() as session:
        orders = session.query(Order).order_by(Order.created_at.desc()).limit(10).all()
    if not orders:
        bot.reply_to(message, "Hozircha buyurtmalar yo'q.")
        return
    markup = telebot.types.InlineKeyboardMarkup(row_width=2)
    for order in orders:
        markup.add(telebot.types.InlineKeyboardButton(
            f"#{order.id} · {money(order.total)} · {STATUS_LABELS.get(order.status, order.status)}",
            callback_data=f"vieworder:{order.id}",
        ))
    bot.send_message(message.chat.id, "📦 <b>Oxirgi 10 ta buyurtma</b>", reply_markup=markup)


@bot.message_handler(commands=["order"])
def handle_order(message):
    if not admin_only(message):
        return
    try:
        order_id = int(message.text.partition(" ")[2].strip())
    except ValueError:
        bot.reply_to(message, "Format: <code>/order ID</code>")
        return
    with SessionLocal() as session:
        order = session.get(Order, order_id)
        if order is None:
            bot.reply_to(message, "Buyurtma topilmadi.")
            return
        text = format_order(order)
    bot.send_message(message.chat.id, text, reply_markup=order_admin_markup(order_id))


@bot.message_handler(commands=["stats"])
def handle_stats(message):
    if not admin_only(message):
        return
    with SessionLocal() as session:
        users_count = session.query(User).count()
        items_count = session.query(Item).filter(Item.active.is_(True)).count()
        orders_count = session.query(Order).count()
        new_count = session.query(Order).filter(Order.status == "new").count()
        revenue = session.query(func.coalesce(func.sum(Order.total), 0)).filter(Order.status == "done").scalar()
    bot.send_message(
        message.chat.id,
        "📊 <b>Bot statistikasi</b>\n\n"
        f"👥 Mijozlar: {users_count}\n"
        f"🛍 Faol mahsulotlar: {items_count}\n"
        f"📦 Jami buyurtmalar: {orders_count}\n"
        f"🆕 Yangi buyurtmalar: {new_count}\n"
        f"💰 Yakunlangan buyurtmalar summasi: {money(revenue)}",
    )


@bot.message_handler(commands=["broadcast"])
def handle_broadcast(message):
    if not admin_only(message):
        return
    text = message.text.partition(" ")[2].strip()
    if not text:
        bot.reply_to(message, "Format: <code>/broadcast Barcha mijozlar uchun xabar matni</code>")
        return
    with SessionLocal() as session:
        user_ids = [row[0] for row in session.query(User.tg_id).all()]
    sent = 0
    failed = 0
    for user_id in user_ids:
        try:
            bot.send_message(user_id, esc(text))
            sent += 1
        except Exception:
            failed += 1
            logger.exception("Broadcast yuborilmadi: user_id=%s", user_id)
        time.sleep(0.04)  # Telegram yuborish tezligi cheklovlariga rioya qilish.
    bot.reply_to(message, f"📣 Xabar yuborish yakunlandi. Yetkazildi: {sent}, xatolik: {failed}.")


# -----------------------------------------------------------------------------
# Callback tugmalari
# -----------------------------------------------------------------------------

@bot.callback_query_handler(func=lambda call: True)
def handle_callback(call):
    data = call.data or ""
    user_id = call.from_user.id
    chat_id = call.message.chat.id if call.message else user_id
    message_id = call.message.message_id if call.message else None

    try:
        if data == "noop":
            bot.answer_callback_query(call.id)
            return

        if data == "catalog":
            bot.answer_callback_query(call.id)
            show_catalog(chat_id, user_id)
            return

        if data == "all_items":
            bot.answer_callback_query(call.id)
            show_items_list(chat_id)
            return

        if data.startswith("category:"):
            category_hash = data.split(":", 1)[1]
            categories = sorted({item.category for item in get_active_items()}, key=str.casefold)
            selected = next((value for value in categories if category_key(value) == category_hash), None)
            bot.answer_callback_query(call.id)
            if selected is None:
                bot.send_message(chat_id, "Kategoriya topilmadi. Katalogni qayta oching.")
            else:
                show_items_list(chat_id, selected)
            return

        if data.startswith("item:"):
            bot.answer_callback_query(call.id)
            show_item(chat_id, int(data.split(":", 1)[1]))
            return

        if data.startswith("add:"):
            item_id = int(data.split(":", 1)[1])
            if add_to_cart(user_id, item_id, 1):
                bot.answer_callback_query(call.id, "Savatchaga qo'shildi ✅")
            else:
                bot.answer_callback_query(call.id, "Mahsulot mavjud emas", show_alert=True)
            return

        if data == "cart":
            bot.answer_callback_query(call.id)
            render_cart(chat_id, user_id)
            return

        if data.startswith("plus:") or data.startswith("minus:"):
            action, item_id_text = data.split(":", 1)
            add_to_cart(user_id, int(item_id_text), 1 if action == "plus" else -1)
            bot.answer_callback_query(call.id)
            render_cart(chat_id, user_id, message_id)
            return

        if data == "clear_cart":
            clear_cart(user_id)
            bot.answer_callback_query(call.id, "Savatcha tozalandi")
            render_cart(chat_id, user_id, message_id)
            return

        if data == "checkout":
            bot.answer_callback_query(call.id)
            start_checkout(chat_id, user_id)
            return

        if data.startswith("vieworder:"):
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "Ruxsat yo'q", show_alert=True)
                return
            order_id = int(data.split(":", 1)[1])
            with SessionLocal() as session:
                order = session.get(Order, order_id)
                if order is None:
                    bot.answer_callback_query(call.id, "Buyurtma topilmadi", show_alert=True)
                    return
                text = format_order(order)
            bot.answer_callback_query(call.id)
            bot.send_message(chat_id, text, reply_markup=order_admin_markup(order_id))
            return

        if data.startswith("ost:"):
            if not is_admin(user_id):
                bot.answer_callback_query(call.id, "Ruxsat yo'q", show_alert=True)
                return
            _, order_id_text, new_status = data.split(":", 2)
            if new_status not in STATUS_LABELS:
                bot.answer_callback_query(call.id, "Noto'g'ri holat", show_alert=True)
                return
            order_id = int(order_id_text)
            with SessionLocal() as session:
                order = session.get(Order, order_id)
                if order is None:
                    bot.answer_callback_query(call.id, "Buyurtma topilmadi", show_alert=True)
                    return
                order.status = new_status
                customer_id = order.user_id
                session.commit()
                refreshed = session.get(Order, order_id)
                order_text = format_order(refreshed)
            bot.answer_callback_query(call.id, "Buyurtma holati yangilandi")
            try:
                bot.send_message(customer_id, f"📦 <b>#{order_id}</b> buyurtmangiz holati yangilandi:\n{STATUS_LABELS[new_status]}")
            except Exception:
                logger.exception("Mijozga status xabari yuborilmadi")
            try:
                bot.edit_message_text(order_text, chat_id, message_id, reply_markup=order_admin_markup(order_id))
            except Exception:
                bot.send_message(chat_id, order_text, reply_markup=order_admin_markup(order_id))
            return

        bot.answer_callback_query(call.id)
    except (ValueError, TypeError):
        logger.exception("Callback ma'lumotini qayta ishlashda xato: %s", data)
        bot.answer_callback_query(call.id, "Amalni bajarib bo'lmadi", show_alert=True)
    except Exception:
        logger.exception("Callback xatosi: %s", data)
        try:
            bot.answer_callback_query(call.id, "Texnik xatolik yuz berdi", show_alert=True)
        except Exception:
            pass


# -----------------------------------------------------------------------------
# Telefon, rasm va oddiy matn xabarlari
# -----------------------------------------------------------------------------

@bot.message_handler(content_types=["contact"])
def handle_contact(message):
    user_id = message.from_user.id
    contact = message.contact
    if contact.user_id and contact.user_id != user_id:
        bot.reply_to(message, "Iltimos, o'zingizning telefon raqamingizni yuboring.")
        return
    phone = normalize_phone(contact.phone_number)
    with SessionLocal() as session:
        user = session.get(User, user_id)
        if user is None:
            user = User(tg_id=user_id)
            session.add(user)
        user.phone = phone
        session.commit()
    state = user_states.get(user_id, {})
    if state.get("step") == "phone":
        state["step"] = "address"
        user_states[user_id] = state
        bot.send_message(message.chat.id, "📍 Yetkazib berish manzilini to'liq yozing:", reply_markup=telebot.types.ReplyKeyboardRemove())
    else:
        bot.reply_to(message, "✅ Telefon raqamingiz profilingizga saqlandi.", reply_markup=main_keyboard(user_id))


@bot.message_handler(content_types=["photo"])
def handle_photo(message):
    user_id = message.from_user.id
    state = user_states.get(user_id, {})
    if state.get("step") != "photo" or not is_admin(user_id):
        return
    item_id = int(state["item_id"])
    photo_file_id = message.photo[-1].file_id
    with SessionLocal() as session:
        item = session.get(Item, item_id)
        if item is None:
            bot.reply_to(message, "Mahsulot topilmadi. Rasm biriktirilmadi.")
        else:
            item.photo_file_id = photo_file_id
            session.commit()
            bot.reply_to(message, f"✅ Rasm #{item_id} mahsulotga biriktirildi.")
    user_states.pop(user_id, None)


@bot.message_handler(content_types=["text"])
def handle_text(message):
    user_id = message.from_user.id
    chat_id = message.chat.id
    text = (message.text or "").strip()
    ensure_user(message.from_user)

    if text == "❌ Bekor qilish":
        user_states.pop(user_id, None)
        bot.send_message(chat_id, "Amal bekor qilindi.", reply_markup=main_keyboard(user_id))
        return

    state = user_states.get(user_id, {})
    step = state.get("step")

    if step == "phone":
        if not valid_phone(text):
            bot.reply_to(message, "Telefon raqam noto'g'ri ko'rinadi. Masalan: +998901234567. Yoki tugma orqali raqamingizni ulashing.", reply_markup=contact_keyboard())
            return
        with SessionLocal() as session:
            user = session.get(User, user_id)
            user.phone = normalize_phone(text)
            session.commit()
        state["step"] = "address"
        user_states[user_id] = state
        bot.send_message(chat_id, "📍 Yetkazib berish manzilini to'liq yozing:", reply_markup=telebot.types.ReplyKeyboardRemove())
        return

    if step == "address":
        if len(text) < 5:
            bot.reply_to(message, "Manzilni biroz batafsilroq kiriting.")
            return
        with SessionLocal() as session:
            user = session.get(User, user_id)
            user.address = text[:1000]
            session.commit()
        state["step"] = "comment"
        user_states[user_id] = state
        bot.send_message(chat_id, "📝 Buyurtmaga izoh qoldiring (masalan, mo'ljal yoki vaqt). Izoh bo'lmasa, o'tkazib yuboring:", reply_markup=order_note_keyboard())
        return

    if step == "comment":
        comment = "" if text == "⏭ O'tkazib yuborish" else text[:1000]
        finish_checkout(user_id, chat_id, comment)
        return

    if step == "search":
        query = text.casefold()
        user_states.pop(user_id, None)
        matches = [item for item in get_active_items() if query in item.name.casefold() or query in item.category.casefold() or query in item.description.casefold()]
        if not matches:
            bot.send_message(chat_id, "🔎 Hech narsa topilmadi. Boshqa so'z bilan qidirib ko'ring.", reply_markup=main_keyboard(user_id))
            return
        markup = telebot.types.InlineKeyboardMarkup(row_width=1)
        for item in matches[:30]:
            markup.add(telebot.types.InlineKeyboardButton(f"{item.name[:45]} — {money(item.price)}", callback_data=f"item:{item.id}"))
        bot.send_message(chat_id, f"🔎 <b>Qidiruv natijalari:</b> {len(matches)} ta", reply_markup=markup)
        return

    if step == "photo" and is_admin(user_id):
        bot.reply_to(message, "Iltimos, mahsulot rasmini foto ko'rinishida yuboring yoki /cancel yozing.")
        return

    if text == "🛍 Katalog":
        show_catalog(chat_id, user_id)
    elif text == "🛒 Savatcha":
        render_cart(chat_id, user_id)
    elif text == "👤 Profilim":
        show_customer_profile(chat_id, message.from_user)
    elif text == "📦 Buyurtmalarim":
        show_my_orders(chat_id, user_id)
    elif text == "👨‍💼 Sotuvchi haqida":
        bot.send_message(chat_id, format_owner_profile())
    elif text == "☎️ Aloqa":
        profile = get_owner_profile()
        markup = telebot.types.InlineKeyboardMarkup()
        username = profile["username"].strip().lstrip("@")
        if username:
            markup.add(telebot.types.InlineKeyboardButton("Telegram orqali yozish", url=f"https://t.me/{username}"))
        bot.send_message(chat_id, format_owner_profile(), reply_markup=markup if markup.keyboard else None)
    elif text == "🔎 Qidirish":
        user_states[user_id] = {"step": "search"}
        bot.send_message(chat_id, "Qidirayotgan mahsulot yoki xizmat nomini yozing:")
    elif text == "🛠 Admin panel" and is_admin(user_id):
        bot.send_message(chat_id, admin_help_text())
    elif text.startswith("/"):
        # Noma'lum buyruq.
        bot.send_message(chat_id, "Buyruq topilmadi. /help orqali yordamni ko'ring.")
    else:
        bot.send_message(chat_id, "Kerakli bo'limni menyudan tanlang yoki /help buyrug'ini yuboring.", reply_markup=main_keyboard(user_id))


# -----------------------------------------------------------------------------
# Render webhook va lokal ishga tushirish
# -----------------------------------------------------------------------------

@app.get("/")
def index():
    return "Telegram order bot is running.", 200


@app.get("/health")
def health():
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1")
        return jsonify({
            "status": "ok",
            "database": "connected",
            "admin_configured": bool(ADMIN_IDS),
        }), 200
    except Exception:
        logger.exception("Health check: database ulanmadi")
        return jsonify({"status": "error", "database": "unavailable"}), 503


@app.post("/telegram")
def telegram_webhook():
    supplied_secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not secrets.compare_digest(supplied_secret, WEBHOOK_SECRET):
        abort(403)
    update_json = request.get_json(silent=True)
    if not isinstance(update_json, dict):
        abort(400)
    try:
        update = telebot.types.Update.de_json(update_json)
        bot.process_new_updates([update])
    except Exception:
        logger.exception("Webhook update qayta ishlanmadi")
        # Telegram xatolik javobini olmasligi uchun 200 qaytaramiz; xato logda saqlanadi.
    return "ok", 200


def register_webhook() -> None:
    global webhook_registered
    if not RENDER_EXTERNAL_URL:
        return
    with webhook_lock:
        if webhook_registered:
            return
        webhook_url = f"{RENDER_EXTERNAL_URL}/telegram"
        bot.set_webhook(
            url=webhook_url,
            secret_token=WEBHOOK_SECRET,
            max_connections=10,
            allowed_updates=["message", "callback_query"],
        )
        webhook_registered = True
        logger.info("Telegram webhook sozlandi: %s", webhook_url)


if RENDER_EXTERNAL_URL:
    # Gunicorn app modulini yuklaganda webhook avtomatik ro'yxatdan o'tadi.
    register_webhook()
else:
    logger.info("RENDER_EXTERNAL_URL yo'q: lokal polling rejimi tayyor.")


if __name__ == "__main__":
    if RENDER_EXTERNAL_URL:
        port = int(os.getenv("PORT", "10000"))
        app.run(host="0.0.0.0", port=port)
    else:
        logger.info("Bot polling rejimida ishga tushmoqda...")
        bot.remove_webhook()
        bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)
