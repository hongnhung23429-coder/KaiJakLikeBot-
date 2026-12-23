# Kai- (KaiJakLike SMM Bot) — v12

## Premium Emoji

- បានជួសជុល `_emojify`: ❤️ ⚙️ 🛠️ ✏️ ⚠️… ត្រូវបានរុំ `<tg-emoji>` ២ជាន់ → Telegram បដិសេធ → សារទាំងមូលធ្លាក់ទៅ emoji ធម្មតា។
- Render **free plan គ្មាន Disk** → `smm_emoji.json` បាត់រាល់ Redeploy។ ដំណោះស្រាយ៖ Admin វាយ `/emojiexport` → ចម្លង JSON ទៅ Render env **`PREMIUM_EMOJI_JSON`** (ឬបន្ថែម Disk + `DATA_DIR`)។
- Button ដែលលុប/Reject/Ban/បិទ ឥឡូវមានពណ៌ក្រហម (`danger`)។

## Admin ↔ User

Admin ចុច **👤 ប្តូរទៅ User** ក្នុងម៉ឺនុយ Admin → ឃើញ/ប្រើ Bot ដូច User ធម្មតា (សាកល្បង Top Up, Order, ណែនាំមិត្ត…)។
ចុច **🛠 ត្រឡប់ទៅ Admin** ឬ `/start` ដើម្បីត្រឡប់មកវិញ។

## ណែនាំមិត្ត (Referral) — Bot master ប៉ុណ្ណោះ

- ម៉ឺនុយ **🎁 ណែនាំមិត្ត** → ទទួលតំណ `t.me/<bot>?start=ref<uid>` + ប៊ូតុងចែករំលែក
- មិត្តត្រូវជា **អ្នកប្រើថ្មី** (ចូល Bot លើកដំបូង) ហើយចូលតាមតំណ; អ្នកប្រើចាស់ bind មិនបាន។ ពេលដាក់លុយ **ដាក់លុយចាប់ពី $1 ឡើង** → អ្នកណែនាំទទួល **5%** ភ្លាមៗ ចូល Balance
- ដាក់ក្រោម $1 = គ្មានកម្រៃ · ភ្ជាប់បានតែម្តង · ណែនាំខ្លួនឯងមិនបាន
- Env (ជម្រើស): `REFERRAL_RATE` (default 0.05), `REFERRAL_MIN_DEPOSIT` (default 1)

## v12: Multi SMM API (ភ្ជាប់ Website API បានច្រើន)

Admin → **⚙️ កំណត់ SMM API**
- ➕ បន្ថែម Website API (URL + Key) បានគ្មានកំណត់
- ចុចលើ Website នីមួយៗ → 🔌 សាកល្បង/Balance · ✏️ កែ · 🏷️ ប្តូរឈ្មោះ · ⭐ Default · 🔴/🟢 បិទ/បើក · 🗑️ លុប
- **➕ បន្ថែម SMM** → ជ្រើស Category → Platform → **ជ្រើស Website** → ដាក់ Service IDs
- **💰 ឆែកលុយ API** → បង្ហាញ Balance គ្រប់ Website ម្តង
- Order / Status / Refill ទៅតាម Website របស់ Service នោះ (ច្រលំគ្នាមិនបាន)
- បើ SMM API ខ្វះសមតុល្យ Order នឹងរក្សាទុកក្នុង Queue ក្រោយកាត់លុយពី User ហើយ Auto-submit ម្តងទៀតរៀងរាល់ ~30 វិនាទី (`SMM_QUEUE_POLL_INTERVAL`) ពេល balance panel គ្រប់ — បើ panel បដិសេធ ៣ដងដោយមូលហេតុផ្សេង (link ខុស…) លុយ User ត្រូវសងវិញស្វ័យប្រវត្តិ
- Website 1 ចាស់ត្រូវ migrate ស្វ័យប្រវត្តិទៅជា `p1` (Service + Order ចាស់នៅដដែល)

Data ថ្មី: `smm_providers.json` (មាន API Key — ត្រូវបាន ignore ក្នុង `.gitignore`)

## Env vars
BOT_TOKEN, ADMIN_ID, CAMRAPID_API_KEY, ... (មើល `render.yaml`)

## 🎟️ TikTok Khmer Promo Code (បញ្ចុះតម្លៃពេលទិញ)
- Admin: `/tkpromo` → ➕ បង្កើត: `CODE VALUE pct|fix USES [DAYS]` (ឧ. `KH10 10 pct 100`, `NEWYEAR 0.50 fix 50 7`)
- User: ជ្រើស Package TikTok Khmer → ចុច **🎟️ មាន Promo Code?** → វាយ Code → ផ្ញើ Link
- 1 User ប្រើបាន 1 ដង/Code · សិទ្ធិត្រូវបានដកត្រឡប់ បើ Balance មិនគ្រប់ ឬ Order បរាជ័យ (សងលុយ) · ទិន្នន័យ `smm_tk_promos.json`

### SMM recovery (`/smmfix`, admin only)
Orders left stuck or refunded because the SMM panel had no funds (before the queue existed) can be recovered:
`/smmfix` shows counts, `/smmfix run` queues stuck (unrefunded) orders, `/smmfix revive` also revives refunded ones by charging the user again **only if their balance covers it**, and notifies them. Stuck orders are also re-queued automatically on bot start.

### Wrong SMM service ID alerts
The bot checks every API service against its panel (at start + every 6h, `SVC_CHECK_INTERVAL` env seconds, and on `/smmcheck`). It also alerts when an order fails with "Service not found / inactive". Each alert goes to the admin with buttons: **🔢 ដាក់ ID ថ្មី** (type the new ID) and **🔍 ស្នើ ID ស្រដៀង** (top-5 panel services by name, tap **✅ ប្រើ** to apply). The bot updates `api_id` (+ min/max) only; it never changes prices.

### Profit check (`/smmmargin`)
Compares each API service's panel rate with the selling rate vs the global profit %. Flags losses, stale `cost_rate`, and custom prices far from target; a button syncs `cost_rate` to the panel (selling price then follows cost × (1+profit%)). When a service ID is changed through the alert buttons, `cost_rate` is updated automatically for %-priced services (flat/custom prices are left alone and the real margin is shown).

### Auto-price (`/autoprice`)
Every `AUTOPRICE_INTERVAL` seconds (default 3600) the bot reads each API service's rate from its panel and sets `cost_rate` to it, so the selling price = panel cost × (1 + Profit %) follows the panel automatically. Only %-priced services are touched (not flat / custom / Fox / manual). Admin gets a summary of each change. `/autoprice on|off|up|both|now|status` (`up` = only raise prices, never lower).
