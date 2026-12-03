# Telegram buyurtma boti

Ushbu loyiha Telegram orqali mahsulot yoki xizmatlarni ko'rsatish, mijoz ma'lumotlarini (mijoz roziligi bilan) saqlash va buyurtmalarni qabul qilish uchun tayyorlangan. Lokal kompyuterda SQLite, Render serverida esa PostgreSQL bilan ishlaydi.

## Bot funksiyalari

### Mijozlar uchun
- `/start` orqali ro'yxatdan o'tish va qulay menyu.
- Katalog, kategoriyalar, mahsulot tavsifi, narxi va rasmi.
- Mahsulot nomi, kategoriya yoki tavsif bo'yicha qidiruv.
- Savatchaga mahsulot qo'shish, miqdorni oshirish/kamaytirish va savatchani tozalash.
- Buyurtma berish: telefon raqamini ulashish yoki yozish, manzil va izoh kiritish.
- Shaxsiy profil: Telegram ID, ism, username, til, ulashilgan telefon va kiritilgan manzil.
- Buyurtmalar tarixi va buyurtma holati.
- Sotuvchi profili va Telegram orqali bog'lanish.
- `/delete_my_data` — profil, telefon/manzil, savatcha va buyurtma tarixini o'chirish.

### Administrator uchun
- Mahsulot qo'shish/o'chirish va mahsulot rasm biriktirish.
- Kategoriyalar mahsulotlar bo'yicha avtomatik shakllanadi.
- Yangi buyurtma kelganda admin Telegramiga xabar va boshqaruv tugmalari.
- Buyurtma holatini tasdiqlash, tayyorlash, yetkazish, yakunlash yoki bekor qilish.
- Buyurtmalar ro'yxati, buyurtma tafsilotlari va statistika.
- Sotuvchi profilini bot ichidan o'zgartirish.
- Mijozlarga e'lon/xabar yuborish.

> Bu loyiha onlayn to'lovni amalga oshirmaydi. Bot buyurtmani qabul qiladi, admin esa mijoz bilan bog'lanib to'lov va yetkazib berishni kelishadi.

## Telegram nimalarni ko'ra oladi?

Bot foydalanuvchi Telegramda botga yozganda Telegram API orqali taqdim etadigan ism, username, Telegram ID va til kodini ko'rsatadi. Telefon raqami va manzil avtomatik olinmaydi: mijoz telefonini o'zi ulashadi, manzilini esa o'zi kiritadi. Bot yopiq profil ma'lumotlari, parollar yoki foydalanuvchi yozishmalarini o'qiy olmaydi.

Sotuvchi (bot egasi) profili `OWNER_NAME`, `OWNER_PHONE`, `OWNER_USERNAME`, `OWNER_ABOUT` sozlamalari orqali beriladi yoki admin `/setprofile` buyrug'i bilan o'zgartiradi.

---

## 1. BotFather orqali bot ochish

1. Telegramda [@BotFather](https://t.me/BotFather) ga kiring.
2. `/newbot` buyrug'ini yuboring va bot nomi hamda username tanlang.
3. BotFather bergan tokenni saqlab qo'ying. Uni hech kimga yubormang va GitHub'ga joylamang.
4. Telegram ID raqamingizni bilish uchun Telegramdagi ID ko'rsatuvchi botdan foydalanishingiz mumkin (masalan, `@userinfobot`). ID raqam faqat sonlardan iborat bo'ladi.

## 2. Lokal kompyuterda ishga tushirish (Windows)

1. ZIP faylni oching.
2. Python 3.10 yoki undan yangiroq versiyasini o'rnating.
3. Loyiha papkasida CMD/Terminal oching.
4. Quyidagi buyruqlarni ketma-ket bajaring:

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

5. `.env.example` faylidan nusxa olib, nusxasining nomini `.env` qiling.
6. `.env` ichida kamida quyidagilarni to'ldiring:

```env
BOT_TOKEN=BotFather_tokeni
ADMIN_IDS=telegram_id_raqamingiz
OWNER_NAME=Ism Familiya
OWNER_PHONE=+998901234567
OWNER_USERNAME=telegram_username
OWNER_ABOUT=Mahsulot va xizmatlar haqida ma'lumot.
CURRENCY=so'm
```

7. Botni ishga tushiring:

```bash
python app.py
```

Lokal ishga tushganda ma'lumotlar `bot.db` faylida saqlanadi. `.env` va `bot.db` GitHub'ga yuklanmasligi uchun `.gitignore` qo'shilgan.

## 3. GitHub'ga joylash

1. GitHub'da yangi repository yarating. Shaxsiy ma'lumotlar va token bilan ishlaydigan loyiha uchun `Private` repository tanlash ma'qul.
2. ZIP ichidagi loyiha fayllarini repository'ga yuklang.
3. `.env` faylini, bot tokenini va `bot.db` faylini yuklamang.
4. `app.py`, `requirements.txt`, `render.yaml`, `README.md` va qolgan loyiha fayllari repository'da bo'lishi kerak.

## 4. Render'ga joylash

Loyihada `render.yaml` mavjud. Render Blueprint orqali shu faylga qarab Web Service yaratish mumkin.

1. [Render](https://render.com/) hisobingizga kiring va GitHub profilingizni ulang.
2. `New` → `Blueprint` ni tanlang va GitHub repository'ingizni ko'rsating. Yoki `New` → `Web Service` orqali repository'ni tanlang.
3. Build command:

```bash
pip install -r requirements.txt
```

4. Start command:

```bash
gunicorn app:app --workers 1 --threads 4 --timeout 120
```

5. Birinchi deploy vaqtida `ADMIN_IDS` qiymatini hali bilmasangiz, uni hozircha bo'sh qoldiring. Yangilangan kod bunday holatda ham ishga tushadi. Deploy tugagach, Telegram'da o'z botingizga shaxsiy akkauntingizdan `/myid` yuboring va chiqqan raqamni nusxalang.
6. Render Dashboard → Web Service (`telegram-order-bot`) → `Environment` bo'limida `ADMIN_IDS` kalitini yarating yoki tahrirlang. `Value` maydoniga faqat raqamni kiriting, masalan `123456789`. Bir nechta admin uchun vergul bilan ajrating: `123456789,987654321`. `@username`, `https://t.me/...` yoki qo'shtirnoq ishlatmang. `Save Changes` bosilgach, Render qayta deploy qiladi.

**Muhim:** `ADMIN_IDS` bo'sh bo'lsa, bot ishga tushadi va `/myid` javob beradi, lekin xavfsizlik uchun mijozlardan buyurtma qabul qilish vaqtincha bloklanadi. Admin ID kiritilib, deploy tugagach buyurtma berish faollashadi.

7. Quyidagi `Environment` sozlamalarini ham tekshiring:

| Kalit | Qiymat |
|---|---|
| `BOT_TOKEN` | BotFather bergan token |
| `ADMIN_IDS` | Admin Telegram ID raqamlari, bir nechta bo'lsa vergul bilan (faqat raqamlar) |
| `OWNER_NAME` | Sotuvchi ismi yoki kompaniya nomi |
| `OWNER_PHONE` | Sotuvchi telefon raqami |
| `OWNER_USERNAME` | Telegram username, `@` belgisiz |
| `OWNER_ABOUT` | Sotuvchi haqida matn |
| `CURRENCY` | Masalan, `so'm` |
| `DATABASE_URL` | PostgreSQL ulanish manzili |
| `WEBHOOK_SECRET` | Render `render.yaml` orqali avtomatik yaratadi; qo'lda yaratsangiz harf, raqam, `_` yoki `-` ishlating |

`RENDER_EXTERNAL_URL` qiymatini Render o'zi beradi. Bot shu manzilni aniqlab, Telegram webhook'ini o'zi sozlaydi. Alohida webhook URL qo'lda kiritish shart emas.

### Muhim: ma'lumotlar bazasi

Render Free Web Service fayl tizimi doimiy emas. Shu sabab Render'da SQLite (`bot.db`) ishlatmang — qayta deploy, restart yoki uyqu rejimidan keyin ma'lumotlar yo'qolishi mumkin.

Doimiyroq ishlatish uchun PostgreSQL kerak:

1. Render'da `New` → `PostgreSQL` orqali baza yarating yoki boshqa PostgreSQL provayderidan foydalaning.
2. Render PostgreSQL bazasining connection string / internal database URL qiymatini oling.
3. Uni Web Service'ning `DATABASE_URL` environment qiymatiga qo'ying.
4. Web Service va baza bir xil Render region'da bo'lsa, Render bergan Internal URL'dan foydalaning.

**Render Free PostgreSQL cheklovi:** bepul baza 30 kundan keyin tugaydi va undagi ma'lumotlar yo'qolishi mumkin. Uzoq muddatli buyurtmalar uchun muddati tugamaydigan PostgreSQL rejasini yoki alohida ishonchli PostgreSQL xizmatini tanlang. Render Free Web Service esa 15 daqiqa kiruvchi trafik bo'lmasa uxlaydi; uyg'onishi bir oz vaqt olishi mumkin. 24/7 tezkor ishlash uchun doimiy ishlaydigan pullik xizmat kerak bo'lishi mumkin.

## 5. Botni ishga tushirib tekshirish

1. Render deploy muvaffaqiyatli tugagach, Render bergan sayt manzilida `/health` sahifasini oching. JSON javobida `status: ok` va `database: connected` bo'lishi kerak.
2. Telegramda botingizni ochib `/start` yuboring.
3. Admin akkauntidan ham botga `/start` yuboring. Telegram botlari foydalanuvchi avval botga yozmagan bo'lsa, odatda unga birinchi bo'lib shaxsiy xabar yubora olmaydi.
4. Admin sifatida mahsulot qo'shing:

```text
/additem Elektronika | Bluetooth quloqchin | 150000 | Simsiz quloqchin, mikrofon bilan.
```

5. Mahsulotga rasm qo'shish uchun:

```text
/setphoto 1
```

Keyin botga rasm yuboring (bu yerda `1` — mahsulot ID raqami).

6. Sotuvchi profilini sozlash:

```text
/setprofile Ism Familiya | +998901234567 | telegram_username | Buyurtma va xizmatlar bo'yicha murojaat qiling.
```

7. Admin paneli buyruqlarini ko'rish uchun `/admin` yuboring.

## Admin buyruqlari

| Buyruq | Vazifasi |
|---|---|
| `/admin` | Admin qo'llanmasi |
| `/myid` | Telegram ID ni ko'rsatadi |
| `/additem kategoriya \| nomi \| narxi \| tavsif` | Katalogga mahsulot qo'shadi |
| `/delitem ID` | Mahsulotni katalogdan yashiradi |
| `/items` | Mahsulotlar ro'yxati |
| `/setphoto ID` | Mahsulotga rasm biriktiradi |
| `/removephoto ID` | Mahsulot rasmini olib tashlaydi |
| `/orders` | Oxirgi 10 ta buyurtma |
| `/order ID` | Bitta buyurtma tafsilotlari |
| `/stats` | Bot statistikasi |
| `/setprofile ism \| telefon \| username \| haqida` | Sotuvchi profilini yangilaydi |
| `/broadcast matn` | Ro'yxatdan o'tgan mijozlarga matn yuboradi |
| `/cancel` | Joriy amalni bekor qiladi |

## Xavfsizlik va muhim eslatmalar

- Bot tokeni maxfiy kalit hisoblanadi. Uni GitHub'ga, skrinshotga yoki begonalarga bermang.
- `ADMIN_IDS` ga faqat ishonchli administratorlarning Telegram ID raqamlarini kiriting.
- `/broadcast` barcha ro'yxatdan o'tgan mijozlarga yuboradi. Faqat zarur va rozilikka mos xabar yuboring.
- Telefon va manzil faqat buyurtmani bajarish uchun ishlatilishi kerak. Mijoz `/delete_my_data` orqali o'z ma'lumotlarini o'chira oladi.
- Botning buyurtmalarni qabul qilishi va saqlashi tekshirish uchun tayyorlangan; haqiqiy savdoga o'tishdan oldin o'zingizning yetkazib berish, qaytarish, maxfiylik va to'lov qoidalarini qo'shing.
- Bir xil bot tokeni bilan lokal polling va Render webhook'ini bir vaqtda ishlatmang. Render'ga o'tgach lokal botni to'xtating.

## Texnologiyalar

- Python
- pyTelegramBotAPI
- Flask + Gunicorn (Render webhook)
- SQLAlchemy
- SQLite (lokal) / PostgreSQL (server)
