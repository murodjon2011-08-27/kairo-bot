Gemini Telegram bot
Tuzilma
config.py — sozlamalar (.env)
gemini_service.py — Gemini so'rovlari, JSON sxema, tarix, retry
handlers.py — Telegram handlerlari, STICKERS_MAP
main.py — ishga tushirish
O'rnatish
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # Windows: copy .env.example .env
Ishga tushirish
@BotFather'dan BOT_TOKEN, AI Studio'dan GEMINI_API_KEY oling.
.env ni to'ldiring.
python main.py

Ba'zi modellar (ayniqsa Pro va rasm modellari) billing yoqilgan kalit talab qilishi mumkin.

Stikerlarni sozlash
Botga /id yuboring, chiqqan raqamni .env dagi ADMIN_IDS ga yozing va botni qayta ishga tushiring.
Botga kerakli stikerni yuboring, u file_id qaytaradi.
handlers.py dagi STICKERS_MAP ga qo'ying:
STICKERS_MAP = {"happy": "CAACAgIA...", "thinking": "CAACAgIA...", ...}
Botni qayta ishga tushiring. file_id faqat uni bergan botda ishlaydi.
Productionda (Linux, systemd)

/etc/systemd/system/gemini-bot.service:

[Unit]
Description=Gemini Telegram bot
After=network-online.target
Wants=network-online.target

[Service]
User=botuser
WorkingDirectory=/opt/gemini_bot
ExecStart=/opt/gemini_bot/.venv/bin/python main.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target

Keyin: sudo systemctl enable --now gemini-bot

Kengaytirish

Tarix, limitlar va band foydalanuvchilar ro'yxati bitta jarayon xotirasida turadi. Bot qayta ishga tushsa ular nolga tushadi. Bir nechta nusxa ishlatish uchun: webhook'ga o'ting, HistoryStore ning Redis variantini yozing, limit va qulflarni ham Redis'ga ko'chiring.