# -*- coding: utf-8 -*-
"""Premium Account shop (CapCut Pro, Netflix, YouTube Premium, ...) inside KaiJakLikeBot.

Kept fully separate from SMM services:
  * own main-menu button  "🛍️ · ទិញ Premium Account"
  * own data file         DATA_DIR/digishop.json  (never touches smm_orders.json)
  * own callback prefix   "ds:"
Payment reuses the bot's existing wallet (smm_wallets.json via bal/try_ded_bal/add_bal)
and the bot's existing Top Up flow (💸 · ដាក់លុយ).
"""
import copy
import html
import json
import os
import threading
import time
from datetime import datetime, timezone, timedelta

ICT = timezone(timedelta(hours=7))
PREFIX = "ds:"
MENU_KH = "🛍️ · ទិញ Premium Account"
MENU_EN = "🛍️ · Buy Premium Account"
ADMIN_MENU_TEXTS = {
    "🛍️ · ហាង Premium", "🛍️ · Premium Shop", "· ហាង Premium", "ហាង Premium", "🛍 · ហាង Premium",
    "· Premium Shop", "Premium Shop", "🛍 · Premium Shop",
}
MENU_TEXTS = ADMIN_MENU_TEXTS | {
    "🛍️ Premium", "Premium", "🛍 Premium",
    # previous labels, for users whose keyboard has not refreshed yet
    "🛍️ · ទិញ Premium Account", "🛍️ · Buy Premium Account", "🛍️ · Premium Account", "· ទិញ Premium Account", "ទិញ Premium Account",
    "· Buy Premium Account", "Buy Premium Account", "🛍️ ទិញ Premium Account", "🛍️ Buy Premium Account",
}
ADMIN_CMDS = ("/premium", "/shop_admin", "/dsaddstock", "/dsdeliver", "/dsprice", "/dsstock", "/dspending")

ST_REVIEW = "payment_review"
ST_MANUAL = "paid_manual"
ST_DELIVERED = "delivered"
ST_REJECTED = "rejected"
ST_CANCELLED = "cancelled"
ST_REFUNDED = "refunded"

STATUS = {
    "kh": {
        ST_REVIEW: "🔎 រង់ចាំពិនិត្យការបង់ប្រាក់",
        ST_MANUAL: "🧑‍💻 បានបង់ · រង់ចាំ Admin ផ្ញើ",
        ST_DELIVERED: "✅ បានប្រគល់",
        ST_REJECTED: "❌ បដិសេធ",
        ST_CANCELLED: "🚫 បានបោះបង់",
        ST_REFUNDED: "↩️ បានសងប្រាក់វិញ",
    },
    "en": {
        ST_REVIEW: "🔎 Checking payment",
        ST_MANUAL: "🧑‍💻 Paid · waiting for admin",
        ST_DELIVERED: "✅ Delivered",
        ST_REJECTED: "❌ Rejected",
        ST_CANCELLED: "🚫 Cancelled",
        ST_REFUNDED: "↩️ Refunded",
    },
}

# Example catalog. Prices are PLACEHOLDERS for the admin to edit.
SEED = [
    ("🎬", "ភាពយន្ត និងតន្ត្រី", "Streaming & Music", [
        ("🔴", "Netflix", [("១ ខែ · Profile រួម", "1 month · Shared profile", 2.50, 30),
                           ("១ ខែ · Profile ផ្ទាល់ខ្លួន", "1 month · Private profile", 4.50, 30),
                           ("៣ ខែ · Profile ផ្ទាល់ខ្លួន", "3 months · Private profile", 12.00, 90)]),
        ("▶️", "YouTube Premium", [("១ ខែ", "1 month", 2.00, 30), ("៣ ខែ", "3 months", 5.50, 90)]),
        ("💚", "Spotify Premium", [("១ ខែ", "1 month", 2.00, 30), ("៣ ខែ", "3 months", 5.50, 90)]),
    ]),
    ("✂️", "កែរូប និងវីដេអូ", "Photo & Video Editing", [
        ("⚫", "CapCut Pro", [("១ ខែ", "1 month", 3.00, 30), ("១ ឆ្នាំ", "1 year", 15.00, 365)]),
        ("🎨", "Canva Pro", [("១ ខែ", "1 month", 2.50, 30), ("១ ឆ្នាំ", "1 year", 12.00, 365)]),
    ]),
    ("🤖", "AI និងការងារ", "AI & Productivity", [
        ("💬", "ChatGPT Plus", [("១ ខែ", "1 month", 8.00, 30)]),
    ]),
]


def parse_account(line):
    """Split email:pass on the first colon only. Returns ((email, password), error)."""
    line = (line or "").strip()
    if ":" not in line:
        return None, "no_colon"
    email, _, password = line.partition(":")
    email, password = email.strip(), password.strip()
    if not email:
        return None, "no_email"
    if not password:
        return None, "no_password"
    return (email, password), None


def _account_key(account):
    return (account[0].lower(), account[1])


def _now():
    return datetime.now(ICT).isoformat(timespec="seconds")


def _esc(s):
    return html.escape(str(s if s is not None else ""))


def _seed():
    d = {"version": 1, "seq": {"cat": 0, "prod": 0, "plan": 0, "stock": 0, "order": 0, "war": 0},
         "settings": {"khr_rate": 4100, "placeholder_prices": True, "enabled": True},
         "categories": [], "products": [], "plans": [], "stock": [], "orders": [], "warranty": []}
    for ci, (ce, ckm, cen, prods) in enumerate(SEED):
        d["seq"]["cat"] += 1
        cid = d["seq"]["cat"]
        d["categories"].append({"id": cid, "emoji": ce, "name_kh": ckm, "name_en": cen, "sort": ci, "active": True})
        for pi, (pe, pn, plans) in enumerate(prods):
            d["seq"]["prod"] += 1
            pid = d["seq"]["prod"]
            d["products"].append({"id": pid, "cat": cid, "emoji": pe, "name": pn, "sort": pi, "active": True})
            for li, (lkh, len_, price, wd) in enumerate(plans):
                d["seq"]["plan"] += 1
                d["plans"].append({"id": d["seq"]["plan"], "prod": pid, "name_kh": lkh, "name_en": len_,
                                   "price": price, "warranty_days": wd, "sort": li, "active": True})
    return d


class Shop:
    """JSON-backed store with one lock; every write is atomic (tmp + os.replace)."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.d = None
        self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                self.d = json.load(f)
        except FileNotFoundError:
            self.d = _seed()
            self.save()
        except Exception:
            # keep a copy of a corrupt file instead of silently overwriting it
            try:
                os.replace(self.path, self.path + ".corrupt-%d" % int(time.time()))
            except Exception:
                pass
            self.d = _seed()
            self.save()
        base = _seed()
        for k, v in base.items():
            self.d.setdefault(k, copy.deepcopy(v))
        for k, v in base["settings"].items():
            self.d["settings"].setdefault(k, v)

    def save(self):
        with self.lock:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.d, f, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp, self.path)

    # ── lookups ──
    def _find(self, key, _id):
        try:
            _id = int(_id)
        except Exception:
            return None
        for x in self.d[key]:
            if x["id"] == _id:
                return x
        return None

    def cat(self, i): return self._find("categories", i)
    def prod(self, i): return self._find("products", i)
    def plan(self, i): return self._find("plans", i)

    def order(self, i): return self._find("orders", i)

    def order_by_code(self, code):
        code = str(code or "").strip().upper().lstrip("#")
        for o in self.d["orders"]:
            if o["code"] == code:
                return o
        return None

    def default_cat(self):
        """A single catch-all category so admins never have to think about categories."""
        with self.lock:
            for c in self.d["categories"]:
                if c.get("active", True):
                    return c["id"]
            if self.d["categories"]:
                return self.d["categories"][0]["id"]
            self.d["seq"]["cat"] += 1
            cid = self.d["seq"]["cat"]
            self.d["categories"].append({"id": cid, "emoji": "📦", "name_kh": "ទូទៅ", "name_en": "General",
                                         "sort": 0, "active": True})
            self.save()
            return cid

    def cats(self, all_=False):
        return sorted([c for c in self.d["categories"] if all_ or c.get("active", True)], key=lambda c: (c.get("sort", 0), c["id"]))

    def prods(self, cid=None, all_=False):
        return sorted([p for p in self.d["products"] if (cid is None or p["cat"] == int(cid)) and (all_ or p.get("active", True))],
                      key=lambda p: (p.get("sort", 0), p["id"]))

    def plans(self, pid, all_=False):
        return sorted([p for p in self.d["plans"] if p["prod"] == int(pid) and (all_ or p.get("active", True))],
                      key=lambda p: (p.get("sort", 0), p["id"]))

    def stock_count(self, plan_id):
        return sum(1 for s in self.d["stock"] if s["plan"] == int(plan_id) and s["status"] == "available")

    def rate(self):
        try:
            return int(self.d["settings"].get("khr_rate") or 4100)
        except Exception:
            return 4100

    def khr(self, usd):
        return int(round(float(usd) * self.rate() / 100.0)) * 100

    def price_txt(self, usd):
        return "$%.2f" % float(usd)

    def user_orders(self, uid, limit=10):
        return sorted([o for o in self.d["orders"] if str(o["uid"]) == str(uid)], key=lambda o: o["id"], reverse=True)[:limit]

    # ── stock ──
    def add_stock_report(self, plan_id, lines):
        """Add email:pass accounts. Returns counts plus rejected and duplicate lines."""
        report = {"added": 0, "rejected": [], "duplicates": []}
        with self.lock:
            if not self.plan(plan_id):
                return report
            # Include sold items so an account already given to a buyer is not sold again.
            seen = set()
            for st in self.d["stock"]:
                if st["plan"] == int(plan_id):
                    old, _ = parse_account(st.get("content"))
                    if old:
                        seen.add(_account_key(old))
            for no, ln in enumerate(lines, 1):
                ln = (ln or "").strip()
                if not ln:
                    continue
                acc, err = parse_account(ln)
                if err:
                    report["rejected"].append({"line": no, "text": ln, "error": err})
                    continue
                key = _account_key(acc)
                if key in seen:
                    report["duplicates"].append({"line": no, "email": acc[0]})
                    continue
                seen.add(key)
                email, password = acc
                self.d["seq"]["stock"] += 1
                self.d["stock"].append({"id": self.d["seq"]["stock"], "plan": int(plan_id),
                                        "content": email + ":" + password, "email": email, "password": password,
                                        "status": "available", "order": None, "created": _now()})
                report["added"] += 1
            self.save()
        return report

    def add_stock(self, plan_id, lines):
        return self.add_stock_report(plan_id, lines)["added"]

    def _take_stock(self, plan_id, order_id):
        """Caller holds lock."""
        for s in self.d["stock"]:
            if s["plan"] == int(plan_id) and s["status"] == "available":
                s["status"] = "sold"
                s["order"] = order_id
                s["sold"] = _now()
                return s
        return None

    # ── orders ──
    def _new_order(self, uid, plan, method, status, proof=None):
        """Caller holds lock."""
        self.d["seq"]["order"] += 1
        n = self.d["seq"]["order"]
        prod = self.prod(plan["prod"]) or {}
        o = {"id": n, "code": "PA%d" % (1000 + n), "uid": str(uid), "plan": plan["id"],
             "product": prod.get("name", "?"), "plan_kh": plan["name_kh"], "plan_en": plan.get("name_en") or plan["name_kh"],
             "price": round(float(plan["price"]), 2), "price_khr": self.khr(plan["price"]),
             "status": status, "method": method, "proof": proof, "stock_id": None, "content": None,
             "reason": "", "created": _now(), "updated": _now(), "delivered": None, "kind": "premium_account"}
        self.d["orders"].append(o)
        return o

    def _deliver_locked(self, o):
        s = self._take_stock(o["plan"], o["id"])
        if s:
            o.update(status=ST_DELIVERED, stock_id=s["id"], content=s["content"], delivered=_now(), updated=_now())
            return "delivered"
        o.update(status=ST_MANUAL, updated=_now())
        return "manual"

    def buy_with_balance(self, uid, plan_id, try_deduct):
        """Atomically check plan, debit wallet, create order and deliver. Returns (result, order)."""
        with self.lock:
            plan = self.plan(plan_id)
            prod = self.prod(plan["prod"]) if plan else None
            if not plan or not plan.get("active", True) or not prod or not prod.get("active", True):
                return "unavailable", None
            price = round(float(plan["price"]), 2)
            if not try_deduct(uid, price):
                return "insufficient", None
            o = self._new_order(uid, plan, "balance", ST_REVIEW)
            res = self._deliver_locked(o)
            self.save()
            return res, dict(o)

    def create_khqr_order(self, uid, plan_id, proof):
        with self.lock:
            plan = self.plan(plan_id)
            if not plan or not plan.get("active", True):
                return None
            o = self._new_order(uid, plan, "khqr", ST_REVIEW, proof)
            self.save()
            return dict(o)

    def approve(self, order_id):
        """Admin approves a KHQR payment. Idempotent: never delivers twice."""
        with self.lock:
            o = self.order(order_id)
            if not o:
                return "not_found", None
            if o["status"] in (ST_DELIVERED, ST_MANUAL):
                return "already", dict(o)
            if o["status"] != ST_REVIEW:
                return "bad_status", dict(o)
            res = self._deliver_locked(o)
            self.save()
            return res, dict(o)

    def reject(self, order_id, reason=""):
        """Reject a KHQR order still in review. Returns (result, order)."""
        with self.lock:
            o = self.order(order_id)
            if not o:
                return "not_found", None
            if o["status"] != ST_REVIEW or o["method"] != "khqr":
                return "bad_status", dict(o)
            o.update(status=ST_REJECTED, reason=reason or "", updated=_now())
            self.save()
            return "rejected", dict(o)

    def cancel(self, order_id, uid):
        with self.lock:
            o = self.order(order_id)
            if not o or str(o["uid"]) != str(uid) or o["status"] != ST_REVIEW or o["method"] != "khqr":
                return False
            o.update(status=ST_CANCELLED, updated=_now())
            self.save()
            return True

    def refund_manual(self, order_id):
        """Admin refunds a paid manual order (wallet orders get money back via caller)."""
        with self.lock:
            o = self.order(order_id)
            if not o or o["status"] != ST_MANUAL:
                return None
            o.update(status=ST_REFUNDED, updated=_now())
            self.save()
            return dict(o)

    def manual_deliver(self, order_id, content):
        content = (content or "").strip()
        if not content:
            return "empty", None
        with self.lock:
            o = self.order(order_id)
            if not o:
                return "not_found", None
            if o["status"] not in (ST_MANUAL, ST_DELIVERED):
                return "bad_status", dict(o)
            res = "replaced" if o["status"] == ST_DELIVERED else "delivered"
            o.update(status=ST_DELIVERED, content=content, delivered=_now(), updated=_now())
            for w in self.d["warranty"]:
                if w["order"] == o["id"] and w["status"] == "open":
                    w["status"] = "resolved"
            self.save()
            return res, dict(o)

    def fulfill_manual(self, plan_id):
        done = []
        with self.lock:
            for o in sorted([o for o in self.d["orders"] if o["plan"] == int(plan_id) and o["status"] == ST_MANUAL],
                            key=lambda o: o["id"]):
                s = self._take_stock(plan_id, o["id"])
                if not s:
                    break
                o.update(status=ST_DELIVERED, stock_id=s["id"], content=s["content"], delivered=_now(), updated=_now())
                done.append(o["id"])
            if done:
                self.save()
        return done

    def request_warranty(self, order_id, uid, msg):
        with self.lock:
            o = self.order(order_id)
            if not o or str(o["uid"]) != str(uid) or o["status"] != ST_DELIVERED:
                return None, False
            for w in self.d["warranty"]:
                if w["order"] == o["id"] and w["status"] == "open":
                    return w["id"], False
            self.d["seq"]["war"] += 1
            self.d["warranty"].append({"id": self.d["seq"]["war"], "order": o["id"], "uid": str(uid),
                                       "msg": msg, "status": "open", "created": _now()})
            self.save()
            return self.d["seq"]["war"], True

    # ── admin catalog edits ──
    def set_price(self, plan_id, price):
        with self.lock:
            p = self.plan(plan_id)
            if not p or price < 0:
                return False
            p["price"] = round(float(price), 2)
            self.d["settings"]["placeholder_prices"] = False
            self.save()
            return True

    def delete_plan(self, plid):
        with self.lock:
            plid = int(plid)
            pl = self._find("plans", plid)
            if not pl:
                return None
            self.d["plans"] = [p for p in self.d["plans"] if p["id"] != plid]
            self.d["stock"] = [s for s in self.d["stock"] if s["plan"] != plid]
            self.save()
            return pl

    def delete_product(self, pid):
        with self.lock:
            pid = int(pid)
            p = self._find("products", pid)
            if not p:
                return None
            plan_ids = [pl["id"] for pl in self.d["plans"] if pl["prod"] == pid]
            self.d["products"] = [x for x in self.d["products"] if x["id"] != pid]
            self.d["plans"] = [pl for pl in self.d["plans"] if pl["prod"] != pid]
            self.d["stock"] = [s for s in self.d["stock"] if s["plan"] not in plan_ids]
            self.save()
            return p

    def toggle(self, key, _id):
        with self.lock:
            x = self._find(key, _id)
            if not x:
                return None
            x["active"] = not x.get("active", True)
            self.save()
            return x["active"]

    def add(self, key, **fields):
        seq = {"categories": "cat", "products": "prod", "plans": "plan"}[key]
        with self.lock:
            self.d["seq"][seq] += 1
            fields["id"] = self.d["seq"][seq]
            fields.setdefault("active", True)
            self.d[key].append(fields)
            self.save()
            return fields["id"]

    def stats(self):
        os_ = self.d["orders"]
        return {
            "orders": len(os_),
            "review": sum(1 for o in os_ if o["status"] == ST_REVIEW),
            "manual": sum(1 for o in os_ if o["status"] == ST_MANUAL),
            "delivered": sum(1 for o in os_ if o["status"] == ST_DELIVERED),
            "revenue": sum(o["price"] for o in os_ if o["status"] in (ST_DELIVERED, ST_MANUAL)),
            "stock": sum(1 for s in self.d["stock"] if s["status"] == "available"),
            "warranty": sum(1 for w in self.d["warranty"] if w["status"] == "open"),
        }


# ═══════════════════════════ Telegram glue ═══════════════════════════
K = None          # kaijaklike_bot module
shop = None       # Shop
STATE = {}        # uid -> dict (shop input state, separate from K.waiting)


def _types():
    from telebot import types
    return types


def _btn_label(txt):
    """Format a shop button like the main menu: "emoji · text"."""
    txt = " ".join(str(txt or "").split())
    if not txt:
        return txt
    back = {
        "⬅️ ត្រឡប់": "ត្រឡប់",
        "⬅️ Back": "Back",
        "⬅️ Admin": "ត្រឡប់ទៅ Admin",
    }
    if txt in back:
        return "🔙 · " + back[txt]
    icon, sep, rest = txt.partition(" ")
    c = icon[0]
    keycap = len(icon) > 1 and "\u20e3" in icon
    if not keycap and (c.isalnum() or "\u1780" <= c <= "\u17ff" or c in "#$("):
        return "📦 · " + txt
    rest = rest.lstrip()
    if rest.startswith("·"):
        rest = rest[1:].lstrip()
    return "%s · %s" % (icon, rest) if rest else icon


def _kb(rows):
    T = _types()
    # Same button class as the rest of the bot: colors and premium emoji icons.
    B = getattr(K, "InlineKeyboardButton", None) or T.InlineKeyboardButton
    m = T.InlineKeyboardMarkup()
    for r in rows:
        btns = []
        for item in r:
            raw, data = str(item[0]), item[1]
            txt = _btn_label(raw)
            color = item[2] if len(item) > 2 else "active"
            if raw.startswith(("⬅️", "🔙")):
                color = "inactive"   # same as the bot's existing back buttons
            if data.startswith("http"):
                btns.append(B(txt, url=data))
            elif B is T.InlineKeyboardButton:
                btns.append(B(txt, callback_data=data))
            else:
                btns.append(B(txt, callback_data=data, color=color))
        m.row(*btns)
    return m


def _lang(uid):
    try:
        return "en" if K.get_lang(uid) == "en" else "kh"
    except Exception:
        return "kh"


def _t(uid, kh, en):
    return en if _lang(uid) == "en" else kh


def _adm(uid):
    try:
        return bool(K.is_admin(uid))
    except Exception:
        return False


def _send(uid, text, kb=None):
    return K.bot.send_message(uid, text, parse_mode="HTML", reply_markup=kb, disable_web_page_preview=True)


def _edit(call, text, kb=None):
    try:
        if call.message.content_type == "text":
            K.bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode="HTML",
                                    reply_markup=kb, disable_web_page_preview=True)
            return
    except Exception as e:
        if "not modified" in str(e):
            return
    _send(call.message.chat.id, text, kb)


def _safe(uid, text, kb=None):
    try:
        return _send(uid, text, kb)
    except Exception as e:
        K.logger.warning("[digishop] send to %s failed: %s", uid, e)


def _admins():
    ids = []
    try:
        ids.append(int(K.ADMIN_ID))
    except Exception:
        pass
    for a in (getattr(K, "sub_admins", None) or []):
        try:
            ids.append(int(a))
        except Exception:
            pass
    return list(dict.fromkeys(ids))


def _notify_admins(text, kb=None, photo=None):
    for aid in _admins():
        try:
            if photo:
                K.bot.send_photo(aid, photo, caption=text, parse_mode="HTML", reply_markup=kb)
            else:
                K.bot.send_message(aid, text, parse_mode="HTML", reply_markup=kb)
        except Exception as e:
            K.logger.warning("[digishop] admin notify %s failed: %s", aid, e)


def _ulabel(uid):
    u = (getattr(K, "users_db", {}) or {}).get(str(uid), {}) or {}
    un = ("@" + u["username"]) if u.get("username") else ""
    return ("%s %s (<code>%s</code>)" % (_esc(u.get("name") or ""), un, uid)).strip()


def _pl_name(p, lang):
    return p.get("name_en") if lang == "en" and p.get("name_en") else p.get("name_kh")


def _o_plan(o, lang):
    return o.get("plan_en") if lang == "en" else o.get("plan_kh")


def _khqr_path():
    env = os.getenv("DIGISHOP_KHQR_IMAGE", "").strip()
    if env and os.path.exists(env):
        return env
    # admin-configured static manual QR of this bot, if any
    try:
        pp = (getattr(K, "manual_qr_cfg", {}) or {}).get("photo_path") or ""
        full = K._dpath(pp) if pp else ""
        if full and os.path.exists(full):
            return full
    except Exception:
        pass
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "khqr-card.png")
    return p if os.path.exists(p) else None


# ───────── user screens ─────────
def home(uid):
    """Show every active product directly — no category step."""
    lang = _lang(uid)
    if not shop.d["settings"].get("enabled", True) and not _adm(uid):
        return _t(uid, "🛍️ ហាង Premium Account បិទបណ្តោះអាសន្ន 🙏", "🛍️ Premium Account shop is temporarily closed 🙏"), None
    prods = [p for p in shop.prods(None) if shop.plans(p["id"])]  # hide products with no plans yet (nothing to buy)
    rows = []
    for p in prods:
        pls = shop.plans(p["id"])
        lo = min((x["price"] for x in pls), default=None)
        n = sum(shop.stock_count(pl["id"]) for pl in pls)
        flag = "" if n > 0 else (" ❌ " + _t(uid, "អស់ស្តុក", "Out of stock"))
        tail = (" · %s $%.2f" % (_t(uid, "ចាប់ពី", "From"), lo)) if lo is not None else ""
        rows.append([("%s %s%s%s" % (p["emoji"], p["name"], tail, flag), "ds:p:%d" % p["id"])])
    rows.append([("📋 " + _t(uid, "ប្រវត្តិ Premium", "Premium History"), "ds:my")])
    txt = _t(uid,
             "🛍️ <b>Premium Account</b>\n━━━━━━━━━━━━━━━━━━\n"
             "🎬 Netflix · ✂️ CapCut Pro · ▶️ YouTube Premium\n🎨 Canva Pro · 💚 Spotify · 🤖 ChatGPT Plus\n\n"
             "👛 បង់ដោយ Balance របស់អ្នក ឬ KHQR\n⚡ ទទួលគណនីភ្លាមៗ · 🛡️ មានការធានា\n\n👇 ជ្រើសរើសផលិតផល៖",
             "🛍️ <b>Premium Account</b>\n━━━━━━━━━━━━━━━━━━\n"
             "🎬 Netflix · ✂️ CapCut Pro · ▶️ YouTube Premium\n🎨 Canva Pro · 💚 Spotify · 🤖 ChatGPT Plus\n\n"
             "👛 Pay with your Balance or KHQR\n⚡ Instant delivery · 🛡️ Warranty\n\n👇 Choose a product:")
    if not prods:
        txt += _t(uid, "\n😢 មិនទាន់មានផលិតផលទេ", "\n😢 No products yet")
    return txt, _kb(rows)


def cat_screen(uid, cid):
    lang = _lang(uid)
    c = shop.cat(cid)
    if not c:
        return home(uid)
    rows = []
    for p in shop.prods(cid):
        pls = shop.plans(p["id"])
        lo = min((x["price"] for x in pls), default=None)
        tail = (" · %s $%.2f" % (_t(uid, "ចាប់ពី", "From"), lo)) if lo is not None else ""
        rows.append([("%s %s%s" % (p["emoji"], p["name"], tail), "ds:p:%d" % p["id"])])
    rows.append([("⬅️ " + _t(uid, "ត្រឡប់", "Back"), "ds:home")])
    return "%s <b>%s</b>\n\n%s" % (c["emoji"], _esc(c["name_en"] if lang == "en" else c["name_kh"]),
                                  _t(uid, "ជ្រើសរើសផលិតផល 👇", "Choose a product 👇")), _kb(rows)


def prod_screen(uid, pid):
    lang = _lang(uid)
    p = shop.prod(pid)
    if not p or not p.get("active", True):
        return home(uid)
    lines = ["%s <b>%s</b>" % (p["emoji"], _esc(p["name"])), ""]
    rows = []
    for pl in shop.plans(pid):
        n = shop.stock_count(pl["id"])
        st = ("✅ " + _t(uid, "មាន %d" % n, "%d in stock" % n)) if n else ("❌ " + _t(uid, "អស់ស្តុក", "Out of stock"))
        lines.append("💎 %s\n     💵 %s · %s" % (_esc(_pl_name(pl, lang)), shop.price_txt(pl["price"]), st))
        rows.append([("💎 %s · $%.2f" % (_pl_name(pl, lang), pl["price"]), "ds:pl:%d" % pl["id"])])
    lines += ["", _t(uid, "👇 ចុចកញ្ចប់ដែលចង់ទិញ", "👇 Tap a plan")]
    rows.append([("⬅️ " + _t(uid, "ត្រឡប់", "Back"), "ds:home")])
    return "\n".join(lines), _kb(rows)


def plan_screen(uid, plid):
    lang = _lang(uid)
    pl = shop.plan(plid)
    p = shop.prod(pl["prod"]) if pl else None
    if not pl or not pl.get("active", True) or not p or not p.get("active", True):
        return home(uid)
    n = shop.stock_count(plid)
    b = K.bal(uid)
    st = _t(uid, "✅ មានក្នុងស្តុក %d" % n, "✅ %d in stock" % n) if n else _t(uid, "❌ អស់ស្តុក (Admin នឹងផ្ញើក្រោយបង់ប្រាក់)", "❌ Out of stock (admin will deliver after payment)")
    war = ("\n🛡️ " + _t(uid, "ធានា %d ថ្ងៃ" % pl["warranty_days"], "Warranty %d days" % pl["warranty_days"])) if pl.get("warranty_days") else ""
    txt = ("%s <b>%s</b>\n💎 %s\n\n💵 %s: <b>%s</b>\n👛 %s: <b>$%.2f</b>\n%s%s" % (
        p["emoji"], _esc(p["name"]), _esc(_pl_name(pl, lang)), _t(uid, "តម្លៃ", "Price"), shop.price_txt(pl["price"]),
        _t(uid, "Balance របស់អ្នក", "Your balance"), b, st, war))
    rows = []
    if b + 1e-9 >= pl["price"]:
        rows.append([("👛 " + _t(uid, "ទិញដោយ Balance ($%.2f)" % pl["price"], "Buy with Balance ($%.2f)" % pl["price"]), "ds:bb:%d" % plid, "progress")])
    else:
        txt += "\n\n⚠️ " + _t(uid, "Balance មិនគ្រប់ — សូមដាក់លុយសិន ឬបង់តាម KHQR", "Not enough balance — top up first or pay by KHQR")
        rows.append([("💸 " + _t(uid, "ដាក់លុយ", "Top Up"), "ds:topup", "progress")])
    if _khqr_path() or (getattr(K, "manual_qr_cfg", {}) or {}).get("photo_id"):
        rows.append([("🏦 " + _t(uid, "បង់ផ្ទាល់តាម KHQR + ផ្ញើរូប", "Pay by KHQR + Send Screenshot"), "ds:kq:%d" % plid)])
    rows.append([("⬅️ " + _t(uid, "ត្រឡប់", "Back"), "ds:p:%d" % p["id"])])
    return txt, _kb(rows)


def account_text(uid, content):
    acc, err = parse_account(content)
    if err:  # legacy delivery that was not an email:pass account
        return "<code>%s</code>" % _esc(content)
    email, password = acc
    return ("📧 Email: <code>%s</code>\n🔑 Password: <code>%s</code>\n\n👆 %s\n⚠️ %s" % (
        _esc(email), _esc(password),
        _t(uid, "ចុចលើ Email ឬ Password ដើម្បី Copy", "Tap the email or password to copy"),
        _t(uid, "សូមកុំផ្លាស់ប្តូរលេខសម្ងាត់។", "Please don't change the password.")))


def delivered_text(uid, o, replaced=False):
    lang = _lang(uid)
    title = ("🔁 " + _t(uid, "<b>គណនីថ្មីជំនួស</b>", "<b>Replacement account</b>")) if replaced else \
        ("🎉 " + _t(uid, "<b>ទិញ Premium Account បានជោគជ័យ!</b>", "<b>Premium Account purchase successful!</b>"))
    return "%s\n\n🧾 %s: <code>#%s</code>\n🎁 %s · %s\n\n%s" % (
        title, _t(uid, "លេខ", "Order"), o["code"], _esc(o["product"]), _esc(_o_plan(o, lang)),
        account_text(uid, o["content"]))


def delivered_kb(uid, o):
    return _kb([[("🛡️ " + _t(uid, "ស្នើធានា / ប្តូរ", "Warranty / Replace"), "ds:w:%d" % o["id"])],
                [("📋 " + _t(uid, "ប្រវត្តិ Premium", "Premium History"), "ds:my")]])


def my_orders(uid):
    lang = _lang(uid)
    os_ = shop.user_orders(uid, 10)
    if not os_:
        return "📦 <b>%s</b>\n\n%s" % (_t(uid, "ការបញ្ជាទិញ Premium របស់ខ្ញុំ", "My Premium orders"),
                                      _t(uid, "មិនទាន់មានការបញ្ជាទិញទេ 🌸", "No orders yet 🌸")), \
            _kb([[(_t(uid, "🛍️ · ហាង Premium", "🛍️ · Premium Shop"), "ds:home")]])
    lines = ["📦 <b>%s</b>" % _t(uid, "ការបញ្ជាទិញ Premium របស់ខ្ញុំ", "My Premium orders"),
             "<i>%s</i>" % _t(uid, "(ដាច់ដោយឡែកពីការបញ្ជា SMM)", "(separate from SMM orders)"), ""]
    rows = []
    for o in os_:
        lines.append("<code>#%s</code> · %s · %s\n     💵 $%.2f · %s" % (
            o["code"], _esc(o["product"]), _esc(_o_plan(o, lang)), o["price"], STATUS[lang].get(o["status"], o["status"])))
        rows.append([("🔎 #%s · %s" % (o["code"], o["product"]), "ds:o:%d" % o["id"])])
    rows.append([(_t(uid, "🛍️ · ហាង Premium", "🛍️ · Premium Shop"), "ds:home")])
    return "\n".join(lines), _kb(rows)


def history_block(uid):
    """Short block appended to the bot's 📋 · ប្រវត្តិ message. Returns (text, rows) or None."""
    os_ = shop.user_orders(uid, 5)
    if not os_:
        return None
    lang = _lang(uid)
    lines = ["", "🛍️ <b>%s</b>" % _t(uid, "Premium Account (ដាច់ដោយឡែកពី SMM)", "Premium Account (separate from SMM)"), "━━━━━━━━━━━━━━━━━━"]
    for o in os_:
        lines.append("🛍️ <code>#%s</code> | %s · %s | $%.2f | %s" % (
            o["code"], _esc(o["product"]), _esc(_o_plan(o, lang)), o["price"], STATUS[lang].get(o["status"], o["status"])))
    return "\n".join(lines), [[("📋 " + _t(uid, "ប្រវត្តិ Premium", "Premium History"), "ds:my")]]


def order_detail(uid, oid):
    lang = _lang(uid)
    o = shop.order(oid)
    if not o or (str(o["uid"]) != str(uid) and not _adm(uid)):
        return "❌ " + _t(uid, "រកមិនឃើញ", "Not found"), None
    txt = "🧾 <b>#%s</b>\n🎁 %s · %s\n💵 %s\n📌 %s\n🕒 %s" % (
        o["code"], _esc(o["product"]), _esc(_o_plan(o, lang)), shop.price_txt(o["price"]),
        STATUS[lang].get(o["status"], o["status"]), _esc((o.get("created") or "")[:16].replace("T", " ")))
    rows = []
    if o["status"] == ST_DELIVERED:
        txt += "\n\n" + account_text(uid, o["content"])
        rows.append([("🛡️ " + _t(uid, "ស្នើធានា / ប្តូរ", "Warranty / Replace"), "ds:w:%d" % o["id"])])
    elif o["status"] == ST_REJECTED and o.get("reason"):
        txt += "\n📝 " + _esc(o["reason"])
    elif o["status"] == ST_REVIEW and o["method"] == "khqr" and str(o["uid"]) == str(uid):
        rows.append([("🚫 " + _t(uid, "បោះបង់", "Cancel"), "ds:cx:%d" % o["id"], "danger")])
    rows.append([("⬅️ " + _t(uid, "ត្រឡប់", "Back"), "ds:my")])
    return txt, _kb(rows)


def _after_paid(res, o):
    uid = int(o["uid"])
    if res == "delivered":
        _safe(uid, delivered_text(uid, o), delivered_kb(uid, o))
    elif res == "manual":
        _safe(uid, _t(uid, "✅ ការបង់ប្រាក់ <code>#%s</code> បានជោគជ័យ!\n🧑‍💻 គណនីកំពុងរៀបចំ Admin នឹងផ្ញើឱ្យអ្នកឆាប់ៗ 💖" % o["code"],
                      "✅ Payment for <code>#%s</code> successful!\n🧑‍💻 Your account is being prepared; admin will send it soon 💖" % o["code"]))
        _notify_admins("🧑‍💻 <b>Premium #%s ស្តុកអស់ — ត្រូវផ្ញើដោយដៃ</b>\n%s" % (o["code"], _admin_caption(o)),
                       _kb([[("📨 ផ្ញើគណនី", "ds:a:dl:%d" % o["id"])]]))


def _admin_caption(o):
    return ("🛍️ <b>Premium Account #%s</b>\n👤 %s\n🎁 %s · %s\n💵 <b>%s</b>\n💳 %s\n📦 ស្តុកនៅសល់: %d\n📌 %s" % (
        o["code"], _ulabel(o["uid"]), _esc(o["product"]), _esc(o["plan_kh"]), shop.price_txt(o["price"]),
        "👛 Balance" if o["method"] == "balance" else "🏦 KHQR", shop.stock_count(o["plan"]),
        STATUS["kh"].get(o["status"], o["status"])))


def _send_khqr(uid, plid):
    lang = _lang(uid)
    pl = shop.plan(plid)
    p = shop.prod(pl["prod"]) if pl else None
    if not pl or not p:
        return
    cap = _t(uid,
             "🏦 <b>បង់ប្រាក់ Premium Account</b>\n🎁 %s · %s\n💵 ត្រូវបង់: <b>$%.2f</b>\n\n"
             "1️⃣ ស្កេន QR ខាងលើ\n2️⃣ បង់ចំនួន <b>$%.2f</b>\n3️⃣ ផ្ញើ <b>Screenshot ភស្តុតាង</b> មកទីនេះ\n\n⏳ Admin ពិនិត្យ ហើយផ្ញើគណនីឱ្យអ្នក",
             "🏦 <b>Pay for Premium Account</b>\n🎁 %s · %s\n💵 Amount: <b>$%.2f</b>\n\n"
             "1️⃣ Scan the QR above\n2️⃣ Pay <b>$%.2f</b>\n3️⃣ Send the <b>payment screenshot</b> here\n\n⏳ Admin checks and delivers your account") % (
        _esc(p["name"]), _esc(_pl_name(pl, lang)), pl["price"], pl["price"])
    STATE[uid] = {"a": "proof", "plan": plid}
    kb = _kb([[("🚫 " + _t(uid, "បោះបង់", "Cancel"), "ds:pl:%d" % plid, "danger")]])
    path = _khqr_path()
    try:
        if path:
            with open(path, "rb") as f:
                K.bot.send_photo(uid, f, caption=cap, parse_mode="HTML", reply_markup=kb)
            return
        pid = (getattr(K, "manual_qr_cfg", {}) or {}).get("photo_id")
        if pid:
            K.bot.send_photo(uid, pid, caption=cap, parse_mode="HTML", reply_markup=kb)
            return
    except Exception as e:
        K.logger.warning("[digishop] khqr send failed: %s", e)
    _send(uid, cap, kb)


# ───────── admin screens ─────────
def adm_home():
    s = shop.stats()
    txt = ("🛍️ <b>Premium Account — Admin</b>\n━━━━━━━━━━━━━━━━━━\n"
           "🧾 ការបញ្ជាទិញ: %d · ✅ ប្រគល់: %d\n🔎 រង់ចាំពិនិត្យ KHQR: %d · 🧑‍💻 រង់ចាំផ្ញើដោយដៃ: %d\n"
           "🛡️ សំណើធានា: %d · 📦 ស្តុកនៅសល់: %d\n💰 ចំណូល: $%.2f\n📌 ហាង: %s" % (
               s["orders"], s["delivered"], s["review"], s["manual"], s["warranty"], s["stock"], s["revenue"],
               "🟢 បើក" if shop.d["settings"].get("enabled", True) else "🔴 បិទ"))
    if shop.d["settings"].get("placeholder_prices", True):
        txt += "\n\n⚠️ <i>តម្លៃបច្ចុប្បន្នជាតម្លៃឧទាហរណ៍ សូមកែជាតម្លៃពិត</i>"
    txt += "\n\n/premium — ម៉ឺនុយនេះ · /dsaddstock &lt;plan_id&gt; · /dsdeliver &lt;code&gt; &lt;គណនី&gt;"
    rows = [[("🔎 រង់ចាំពិនិត្យ (%d)" % s["review"], "ds:a:pend"), ("🧑‍💻 រង់ចាំផ្ញើ (%d)" % s["manual"], "ds:a:man")],
            [("🏷️ ផលិតផល និងតម្លៃ", "ds:a:cat"), ("📦 ស្តុក", "ds:a:stock")],
            [("🛡️ សំណើធានា (%d)" % s["warranty"], "ds:a:war"),
             ("🔴 បិទហាង" if shop.d["settings"].get("enabled", True) else "🟢 បើកហាង", "ds:a:toggle")]]
    return txt, _kb(rows)


def adm_products_flat():
    """One flat list of every plan — tap to edit price/stock directly, no category digging.
    A product with no plans yet (e.g. created by mistake) still gets its own row here,
    with its own 🗑️, since it would otherwise be invisible and undeletable."""
    rows = []
    for p in shop.prods(None, True):
        pls = shop.plans(p["id"], True)
        if not pls:
            flag = "" if p.get("active", True) else " 🚫"
            rows.append([("%s %s%s (0 កញ្ចប់)" % (p["emoji"], p["name"], flag), "ds:a:p:%d" % p["id"]),
                         ("🗑️", "ds:a:delp:%d" % p["id"])])
            continue
        for pl in pls:
            flag = "" if pl.get("active", True) else " 🚫"
            oos = "" if shop.stock_count(pl["id"]) > 0 else " ❌"
            rows.append([("%s %s · %s · $%.2f · 📦%d%s%s" % (
                p["emoji"], p["name"], pl["name_kh"], pl["price"], shop.stock_count(pl["id"]), flag, oos),
                "ds:a:pl:%d" % pl["id"]),
                ("🗑️", "ds:a:delpl:%d" % pl["id"])])
    rows.append([("➕ បន្ថែមផលិតផលថ្មី", "ds:a:addp2")])
    rows.append([("⬅️ Admin", "ds:a:home")])
    txt = "🏷️ <b>ផលិតផល និងតម្លៃ</b>\n\nចុចលើមួយណាដើម្បីកែតម្លៃ/ស្តុក៖"
    if not rows[:-2]:
        txt += "\n\n😢 មិនទាន់មានផលិតផលទេ — ចុច \"➕ បន្ថែម\" ខាងក្រោម"
    return txt, _kb(rows)


def adm_cats():
    rows = [[("%s %s%s" % (c["emoji"], c["name_kh"], "" if c.get("active", True) else " 🚫"), "ds:a:c:%d" % c["id"])] for c in shop.cats(True)]
    rows.append([("➕ បន្ថែមប្រភេទ", "ds:a:addc")])
    rows.append([("⬅️ ត្រឡប់", "ds:a:cat")])
    return "🏷️ <b>រចនាសម្ព័ន្ធ ប្រភេទ/ផលិតផល</b>\n\nជ្រើសរើសប្រភេទ៖", _kb(rows)


def adm_cat(cid):
    c = shop.cat(cid)
    if not c:
        return adm_cats()
    rows = [[("%s %s%s" % (p["emoji"], p["name"], "" if p.get("active", True) else " 🚫"), "ds:a:p:%d" % p["id"])] for p in shop.prods(cid, True)]
    rows.append([("➕ បន្ថែមផលិតផល", "ds:a:addp:%d" % cid)])
    rows.append([("🚫 បិទប្រភេទ" if c.get("active", True) else "🟢 បើកប្រភេទ", "ds:a:tc:%d" % cid)])
    rows.append([("⬅️ ត្រឡប់", "ds:a:cat2")])
    return "%s <b>%s</b>" % (c["emoji"], _esc(c["name_kh"])), _kb(rows)


def adm_prod(pid):
    p = shop.prod(pid)
    if not p:
        return adm_products_flat()
    lines = ["%s <b>%s</b>" % (p["emoji"], _esc(p["name"])), ""]
    rows = []
    for pl in shop.plans(pid, True):
        flag = "" if pl.get("active", True) else " 🚫"
        lines.append("💎 #%d %s · %s · 📦 %d%s" % (pl["id"], _esc(pl["name_kh"]), shop.price_txt(pl["price"]), shop.stock_count(pl["id"]), flag))
        rows.append([("💎 #%d %s · $%.2f%s" % (pl["id"], pl["name_kh"], pl["price"], flag), "ds:a:pl:%d" % pl["id"])])
    rows.append([("➕ បន្ថែមកញ្ចប់", "ds:a:addpl:%d" % pid)])
    rows.append([("🚫 បិទផលិតផល" if p.get("active", True) else "🟢 បើកផលិតផល", "ds:a:tp:%d" % pid)])
    rows.append([("🗑️ លុបផលិតផលនេះ", "ds:a:delp:%d" % pid)])
    rows.append([("⬅️ ត្រឡប់", "ds:a:cat")])
    return "\n".join(lines), _kb(rows)


def adm_del_prod_confirm(pid):
    p = shop.prod(pid)
    if not p:
        return adm_products_flat()
    n = len(shop.plans(pid, True))
    txt = ("⚠️ <b>លុបផលិតផល %s</b>\n\nផលិតផលនេះមានកញ្ចប់ %d ហើយស្តុកដែលនៅសល់ទាំងអស់នឹងត្រូវលុបរួមផងដែរ។\n"
           "ប្រវត្តិការបញ្ជាទិញចាស់មិនរងផលប៉ះពាល់ទេ។\n\n<b>លុបមិនអាចត្រឡប់វិញបានទេ។ ប្រាកដទេ?</b>" % (_esc(p["name"]), n))
    rows = [[("✅ បាទ/ចាស លុបចោល", "ds:a:delp2:%d" % pid, "danger")],
            [("⬅️ ទេ ត្រឡប់", "ds:a:p:%d" % pid)]]
    return txt, _kb(rows)


def adm_plan(plid):
    pl = shop.plan(plid)
    if not pl:
        return adm_products_flat()
    p = shop.prod(pl["prod"]) or {}
    txt = ("%s <b>%s</b>\n💎 #%d %s / %s\n💵 %s\n🛡️ ធានា %d ថ្ងៃ\n📦 ស្តុកនៅសល់: %d\n📌 %s" % (
        p.get("emoji", ""), _esc(p.get("name", "")), pl["id"], _esc(pl["name_kh"]), _esc(pl.get("name_en")),
        shop.price_txt(pl["price"]), pl.get("warranty_days", 0), shop.stock_count(plid),
        "🟢 កំពុងលក់" if pl.get("active", True) else "🚫 បានបិទ"))
    rows = [[("💵 កែតម្លៃ", "ds:a:price:%d" % plid), ("✏️ កែឈ្មោះ", "ds:a:ren:%d" % plid)],
            [("➕ បន្ថែមស្តុក", "ds:a:as:%d" % plid), ("👀 មើលស្តុក", "ds:a:vs:%d" % plid)],
            [("🚫 បិទកញ្ចប់" if pl.get("active", True) else "🟢 បើកកញ្ចប់", "ds:a:tpl:%d" % plid)],
            [("🗑️ លុបកញ្ចប់នេះ", "ds:a:delpl:%d" % plid)],
            [("⬅️ ត្រឡប់", "ds:a:p:%d" % pl["prod"])]]
    return txt, _kb(rows)


def adm_del_plan_confirm(plid):
    pl = shop.plan(plid)
    if not pl:
        return adm_products_flat()
    txt = ("⚠️ <b>លុបកញ្ចប់ %s</b>\n\nស្តុកដែលនៅសល់ក្នុងកញ្ចប់នេះនឹងត្រូវលុបផងដែរ។\nប្រវត្តិការបញ្ជាទិញចាស់មិនរងផលប៉ះពាល់ទេ។\n\n"
           "<b>លុបមិនអាចត្រឡប់វិញបានទេ។ ប្រាកដទេ?</b>" % _esc(pl["name_kh"]))
    rows = [[("✅ បាទ/ចាស លុបចោល", "ds:a:delpl2:%d" % plid, "danger")],
            [("⬅️ ទេ ត្រឡប់", "ds:a:pl:%d" % plid)]]
    return txt, _kb(rows)


def adm_stock():
    lines = ["📦 <b>ស្តុក Premium Account</b>", ""]
    rows = []
    for p in shop.d["products"]:
        for pl in shop.plans(p["id"], True):
            n = shop.stock_count(pl["id"])
            icon = "🟢" if n > 3 else ("🟡" if n else "🔴")
            lines.append("%s %s · %s: <b>%d</b>" % (icon, _esc(p["name"]), _esc(pl["name_kh"]), n))
            rows.append([("➕ %s · %s (%d)" % (p["name"], pl["name_kh"], n), "ds:a:as:%d" % pl["id"])])
    lines.append("\n👇 ចុចកញ្ចប់ដើម្បីបន្ថែមស្តុក (<code>email:pass</code> មួយបន្ទាត់ក្នុងមួយគណនី)")
    rows.append([("⬅️ Admin", "ds:a:home")])
    return "\n".join(lines), _kb(rows)


def adm_list(status, title):
    os_ = sorted([o for o in shop.d["orders"] if o["status"] == status], key=lambda o: o["id"], reverse=True)[:20]
    lines = [title, ""]
    rows = []
    for o in os_:
        lines.append("#%s · %s · %s · $%.2f · %s" % (o["code"], _esc(o["product"]), _esc(o["plan_kh"]), o["price"], _ulabel(o["uid"])))
        if status == ST_REVIEW:
            rows.append([("🔎 #%s" % o["code"], "ds:a:v:%d" % o["id"])])
        else:
            rows.append([("📨 ផ្ញើ #%s" % o["code"], "ds:a:dl:%d" % o["id"]),
                         ("↩️ សងប្រាក់", "ds:a:rf:%d" % o["id"], "danger")])
    if not os_:
        lines.append("✨ គ្មានទេ")
    rows.append([("⬅️ Admin", "ds:a:home")])
    return "\n".join(lines), _kb(rows)


def adm_warranty():
    ws = [w for w in shop.d["warranty"] if w["status"] == "open"]
    lines = ["🛡️ <b>សំណើធានា / ប្តូរ Premium</b>", ""]
    rows = []
    for w in ws[-20:]:
        o = shop.order(w["order"]) or {}
        lines.append("#%s · %s\n     📝 %s" % (o.get("code"), _ulabel(w["uid"]), _esc(w["msg"])))
        rows.append([("🔁 ប្តូរ #%s" % o.get("code"), "ds:a:dl:%d" % w["order"])])
    if not ws:
        lines.append("✨ គ្មានសំណើទេ")
    rows.append([("⬅️ Admin", "ds:a:home")])
    return "\n".join(lines), _kb(rows)


def _ask_stock(uid, plid):
    pl = shop.plan(plid)
    if not pl:
        return
    p = shop.prod(pl["prod"]) or {}
    STATE[uid] = {"a": "addstock", "plan": plid}
    txt = _t(uid,
        "📦 បន្ថែមស្តុក <b>%s · %s</b> (#%d)\n\nផ្ញើជាទម្រង់ <code>email:pass</code> <b>មួយបន្ទាត់ក្នុងមួយគណនី</b>។ អាចផ្ញើច្រើនបន្ទាត់ក្នុងពេលតែមួយ៖\n"
        "<code>email@gmail.com:password123\nemail2@gmail.com:pass:word456</code>\n\n"
        "🔐 ផ្តាច់តែនៅសញ្ញា <code>:</code> ដំបូង ដូច្នេះ Password អាចមានសញ្ញា <code>:</code> បាន។\n"
        "បន្ទាត់ទទេនឹងត្រូវរំលង ហើយគណនីដដែលនឹងមិនត្រូវបានបន្ថែមទេ។\n\n✕ Cancel ដើម្បីបោះបង់",
        "📦 Add stock <b>%s · %s</b> (#%d)\n\nSend accounts as <code>email:pass</code>, <b>one account per line</b>. You can send several lines at once:\n"
        "<code>email@gmail.com:password123\nemail2@gmail.com:pass:word456</code>\n\n"
        "🔐 Only the first <code>:</code> separates the two, so passwords may contain <code>:</code>.\n"
        "Blank lines are skipped and duplicate accounts are not added.\n\n✕ Cancel to cancel")
    _send(uid, txt % (_esc(p.get("name")), _esc(_pl_name(pl, _lang(uid))), plid))


def _do_addstock(uid, plid, text, line_offset=0):
    rep = shop.add_stock_report(plid, text.splitlines())
    done = shop.fulfill_manual(plid)
    for oid in done:
        o = shop.order(oid)
        _safe(int(o["uid"]), delivered_text(int(o["uid"]), o), delivered_kb(int(o["uid"]), o))
    out = [_t(uid, "✅ បានបន្ថែមស្តុក <b>%d</b> · នៅសល់ <b>%d</b>", "✅ Added <b>%d</b> · remaining stock <b>%d</b>") % (
        rep["added"], shop.stock_count(plid))]
    if done:
        out.append(_t(uid, "📨 បានផ្ញើស្វ័យប្រវត្តិ %d ការបញ្ជាទិញដែលរង់ចាំ", "📨 Automatically delivered %d waiting orders") % len(done))
    reasons = {
        "no_colon": _t(uid, "គ្មានសញ្ញា :", "missing :"),
        "no_email": _t(uid, "គ្មាន Email", "empty email"),
        "no_password": _t(uid, "គ្មាន Password", "empty password"),
    }

    def section(title, entries):
        out.append(title)
        out.extend(entries[:10])
        if len(entries) > 10:
            out.append(_t(uid, "… និង %d បន្ទាត់ទៀត", "… and %d more lines") % (len(entries) - 10))

    label = _t(uid, "បន្ទាត់", "Line")
    if rep["rejected"]:
        section(_t(uid, "❌ បដិសេធ <b>%d</b> បន្ទាត់ (ត្រូវជា email:pass):", "❌ Rejected <b>%d</b> lines (use email:pass):") % len(rep["rejected"]),
                ["%s %d: <code>%s</code> — %s" % (label, x["line"] + line_offset,
                    _esc(x["text"] if len(x["text"]) <= 60 else x["text"][:57] + "..."), reasons[x["error"]])
                 for x in rep["rejected"]])
    if rep["duplicates"]:
        section(_t(uid, "🔁 រំលង <b>%d</b> បន្ទាត់ដែលស្ទួន:", "🔁 Skipped <b>%d</b> duplicate lines:") % len(rep["duplicates"]),
                ["%s %d: <code>%s</code>" % (label, x["line"] + line_offset, _esc(x["email"][:60])) for x in rep["duplicates"]])
    _send(uid, "\n".join(out), _kb([[("⬅️ ត្រឡប់", "ds:a:pl:%d" % plid)]]))


def _do_deliver(uid, code_or_id, content):
    o = shop.order_by_code(code_or_id) if not str(code_or_id).isdigit() else shop.order(code_or_id)
    if not o:
        _send(uid, "❌ រកមិនឃើញការបញ្ជាទិញ Premium")
        return
    res, o = shop.manual_deliver(o["id"], content)
    if res in ("delivered", "replaced"):
        b = int(o["uid"])
        _safe(b, delivered_text(b, o, replaced=(res == "replaced")), delivered_kb(b, o))
        _send(uid, "✅ បានផ្ញើ #%s ទៅអ្នកទិញ%s" % (o["code"], " (ប្តូរថ្មី)" if res == "replaced" else ""))
    elif res == "bad_status":
        _send(uid, "❌ #%s មិនអាចផ្ញើបាន (%s)" % (o["code"], STATUS["kh"].get(o["status"], o["status"])))
    else:
        _send(uid, "❌ សូមដាក់ព័ត៌មានគណនី")


# ───────── hooks called from kaijaklike_bot ─────────
def handle_text(message, uid, text):
    """Return True if the message was consumed by the shop."""
    raw = (message.text or "")
    st = STATE.get(uid)
    cmd = text.split()[0].split("@")[0].lower() if text.startswith("/") else ""

    if text in MENU_TEXTS:
        STATE.pop(uid, None)
        t_, kb = home(uid)
        _send(uid, t_, kb)
        return True

    if cmd in ADMIN_CMDS:
        if not _adm(uid):
            return True
        parts = raw.split()
        if cmd in ("/premium", "/shop_admin"):
            STATE.pop(uid, None)
            _send(uid, *adm_home())
        elif cmd == "/dsstock":
            _send(uid, *adm_stock())
        elif cmd == "/dspending":
            _send(uid, *adm_list(ST_REVIEW, "🔎 <b>Premium — រង់ចាំពិនិត្យ KHQR</b>"))
        elif cmd == "/dsaddstock":
            if len(parts) < 2 or not parts[1].isdigit() or not shop.plan(int(parts[1])):
                lines = ["ប្រើ៖ <code>/dsaddstock &lt;plan_id&gt;</code>\n<code>/dsaddstock 1\nemail@gmail.com:password123\nemail2@gmail.com:password456</code>", ""]
                for p in shop.d["products"]:
                    for pl in shop.plans(p["id"], True):
                        lines.append("#%d · %s · %s · 📦 %d" % (pl["id"], _esc(p["name"]), _esc(pl["name_kh"]), shop.stock_count(pl["id"])))
                _send(uid, "\n".join(lines))
            else:
                head, _, rest = raw.partition("\n")
                same = head.split(None, 2)
                if len(same) > 2 and same[2].strip():
                    _do_addstock(uid, int(parts[1]), same[2] + ("\n" + rest if rest else ""))
                elif rest.strip():
                    _do_addstock(uid, int(parts[1]), rest, line_offset=1)
                else:
                    _ask_stock(uid, int(parts[1]))
        elif cmd == "/dsprice":
            try:
                plid = int(parts[1]); price = float(parts[2].replace("$", ""))
                if shop.set_price(plid, price):
                    pl = shop.plan(plid)
                    _send(uid, "✅ #%d %s = <b>%s</b>" % (plid, _esc(pl["name_kh"]), shop.price_txt(price)))
                else:
                    _send(uid, "❌ plan_id មិនត្រឹមត្រូវ")
            except Exception:
                _send(uid, "ប្រើ៖ <code>/dsprice &lt;plan_id&gt; &lt;USD&gt;</code>")
        elif cmd == "/dsdeliver":
            if len(parts) < 2:
                _send(uid, "ប្រើ៖ <code>/dsdeliver PA1001 ព័ត៌មានគណនី</code>")
            else:
                head, _, more = raw.partition("\n")
                hp = head.split(None, 2)
                content = (hp[2] if len(hp) > 2 else "") + (("\n" + more) if more else "")
                if content.strip():
                    _do_deliver(uid, hp[1], content)
                else:
                    o = shop.order_by_code(hp[1])
                    if not o:
                        _send(uid, "❌ រកមិនឃើញ")
                    else:
                        STATE[uid] = {"a": "deliver", "order": o["id"]}
                        _send(uid, "📨 ផ្ញើព័ត៌មានគណនីសម្រាប់ #%s" % o["code"])
        return True

    if st and text in ("✕ Cancel", "/cancel"):
        STATE.pop(uid, None)
        _send(uid, "🚫 បានបោះបង់")
        return True

    if st and not text.startswith("/"):
        a = st.get("a")
        if a == "proof":
            _send(uid, _t(uid, "📸 សូមផ្ញើ <b>រូបភាព</b> Screenshot នៃការបង់ប្រាក់", "📸 Please send the payment screenshot as an <b>image</b>"))
            return True
        if a == "warranty":
            STATE.pop(uid, None)
            wid, new = shop.request_warranty(st["order"], uid, text[:1000])
            if wid is None:
                return True
            o = shop.order(st["order"])
            _send(uid, _t(uid, "🛡️ បានផ្ញើសំណើទៅ Admin ហើយ យើងនឹងឆ្លើយតបឆាប់ៗ 💖" if new else "🛡️ សំណើរបស់អ្នកកំពុងរង់ចាំ Admin",
                          "🛡️ Your request was sent to admin 💖" if new else "🛡️ Your request is already waiting"))
            if new:
                _notify_admins("🛡️ <b>សំណើធានា Premium #%s</b>\n👤 %s\n🎁 %s · %s\n📝 %s" % (
                    o["code"], _ulabel(uid), _esc(o["product"]), _esc(o["plan_kh"]), _esc(text[:1000])),
                    _kb([[("🔁 ប្តូរគណនី", "ds:a:dl:%d" % o["id"])]]))
            return True
        if not _adm(uid):
            STATE.pop(uid, None)
            return False
        STATE.pop(uid, None)
        if a == "addstock":
            _do_addstock(uid, st["plan"], raw)
        elif a == "deliver":
            o = shop.order(st["order"])
            _do_deliver(uid, o["id"], raw)
        elif a == "price":
            try:
                price = float(text.replace("$", "").replace(",", "."))
                shop.set_price(st["plan"], price)
            except Exception:
                STATE[uid] = st
                _send(uid, "❌ តម្លៃមិនត្រឹមត្រូវ ឧ. 2.75")
                return True
            _send(uid, *adm_plan(st["plan"]))
        elif a == "rename":
            p = [x.strip() for x in text.split("|")]
            with shop.lock:
                pl = shop.plan(st["plan"])
                pl["name_kh"] = p[0]
                pl["name_en"] = p[1] if len(p) > 1 else p[0]
                shop.save()
            _send(uid, *adm_plan(st["plan"]))
        elif a == "addc":
            p = [x.strip() for x in text.split("|")]
            if len(p) < 2:
                STATE[uid] = st
                _send(uid, "❌ ទម្រង់៖ <code>emoji | ឈ្មោះខ្មែរ | English</code>")
                return True
            shop.add("categories", emoji=p[0], name_kh=p[1], name_en=p[2] if len(p) > 2 else p[1], sort=99)
            _send(uid, *adm_cats())
        elif a == "addp":
            lines = [ln.strip() for ln in text.splitlines() if ln.strip() != ""]
            created, dups, errs = [], [], []
            force = st.get("force", False)
            for ln in lines:
                p = [x.strip() for x in ln.split("|") if x.strip() != ""]
                emoji = "🛍️"
                # emoji in front is optional — if the first token isn't clearly an emoji, treat it as part of the name
                if p and p[0] and ord(p[0][0]) >= 0x2190 and len(p[0]) <= 8:
                    emoji, p = p[0], p[1:]
                if len(p) < 2:
                    errs.append(ln)
                    continue
                try:
                    price = round(float(p[1].replace("$", "").strip()), 2)
                    wd = int(p[2]) if len(p) > 2 and p[2].strip().isdigit() else 0
                except Exception:
                    errs.append(ln)
                    continue
                name = p[0]
                dup = next((x for x in shop.prods(None, True) if x["name"].strip().lower() == name.strip().lower()), None)
                if dup and not force:
                    dups.append(name)
                    continue
                # one step: product + its single sellable plan together — admin never deals with "plan" separately
                pid = shop.add("products", cat=st["cat"], emoji=emoji, name=name, sort=99)
                shop.add("plans", prod=pid, name_kh=name, name_en=name, price=price, warranty_days=wd, sort=99)
                created.append((name, price))
            if not created and not dups and errs:
                STATE[uid] = st
                _send(uid, "❌ ទម្រង់៖ <code>ឈ្មោះ | តម្លៃ USD | ថ្ងៃធានា</code> (emoji ដាក់នាំមុខក៏បាន ស្រេចចិត្ត)\nថែមមួយផលិតផលក្នុងមួយជួរ ដើម្បីបន្ថែមច្រើនភ្លាមៗ")
                return True
            msg_lines = []
            if created:
                msg_lines.append("✅ " + _t(uid, "បានបង្កើត %d ផលិតផល៖" % len(created), "Created %d products:" % len(created)))
                msg_lines += ["· <b>%s</b> · %s" % (_esc(n), shop.price_txt(pr)) for n, pr in created]
            if dups:
                msg_lines.append("⚠️ " + _t(uid, "ស្ទួនឈ្មោះ (រំលង)៖ %s" % ", ".join(_esc(x) for x in dups),
                                            "Skipped duplicates: %s" % ", ".join(_esc(x) for x in dups)))
            if errs:
                msg_lines.append("❌ " + _t(uid, "ខុសទម្រង់ (រំលង)៖ %s" % "; ".join(_esc(x) for x in errs),
                                            "Bad format (skipped): %s" % "; ".join(_esc(x) for x in errs)))
            if dups and not force:
                msg_lines.append(_t(uid, "ចង់បង្កើតស្ទួនចេតនាដែរ? ចុចខាងក្រោម", "Want to create the duplicates anyway? Tap below"))
                _send(uid, "\n".join(msg_lines), _kb([[("➕ បង្កើតស្ទួនចេតនា", "ds:a:addpf:%d" % st["cat"])]]))
            else:
                _send(uid, "\n".join(msg_lines))
            _send(uid, *adm_products_flat())
        elif a == "addpl":
            p = [x.strip() for x in text.split("|")]
            try:
                price = float(p[2].replace("$", ""))
                wd = int(p[3]) if len(p) > 3 and p[3].isdigit() else 0
                shop.add("plans", prod=st["prod"], name_kh=p[0], name_en=p[1], price=round(price, 2), warranty_days=wd, sort=99)
            except Exception:
                STATE[uid] = st
                _send(uid, "❌ ទម្រង់៖ <code>ឈ្មោះខ្មែរ | English | តម្លៃ USD | ថ្ងៃធានា</code>")
                return True
            _send(uid, *adm_prod(st["prod"]))
        elif a == "reject":
            reason = "" if text.strip() == "-" else text[:500]
            res, o = shop.reject(st["order"], reason)
            if res == "rejected":
                b = int(o["uid"])
                _safe(b, _t(b, "❌ ការបង់ប្រាក់ Premium <code>#%s</code> ត្រូវបានបដិសេធ។" % o["code"],
                            "❌ Payment for Premium <code>#%s</code> was rejected." % o["code"]) + (("\n📝 " + _esc(reason)) if reason else ""))
                _send(uid, "❌ បានបដិសេធ #%s" % o["code"])
            else:
                _send(uid, "ℹ️ បានដំណើរការរួចហើយ")
        elif a == "rate":
            try:
                r = int(float(text.replace(",", "")))
                assert 1000 <= r <= 10000
                shop.d["settings"]["khr_rate"] = r
                shop.save()
            except Exception:
                _send(uid, "❌ អត្រាមិនត្រឹមត្រូវ")
                return True
            _send(uid, *adm_home())
        return True

    # user pressed another menu button: forget pending shop input
    if st:
        STATE.pop(uid, None)
    return False


def handle_photo(message):
    uid = message.chat.id
    st = STATE.get(uid)
    if not st or st.get("a") != "proof":
        return False
    STATE.pop(uid, None)
    o = shop.create_khqr_order(uid, st["plan"], message.photo[-1].file_id)
    if not o:
        _send(uid, _t(uid, "❌ កញ្ចប់នេះមិនអាចទិញបានទេ", "❌ This plan is unavailable"))
        return True
    _send(uid, _t(uid, "✅ បានទទួលរូបបង់ប្រាក់សម្រាប់ <code>#%s</code>\n⏳ សូមរង់ចាំ Admin ពិនិត្យ 💖" % o["code"],
                  "✅ Screenshot received for <code>#%s</code>\n⏳ Please wait for admin 💖" % o["code"]))
    _notify_admins(_admin_caption(o), _kb([[("✅ អនុម័ត", "ds:a:ok:%d" % o["id"], "progress"),
                                           ("❌ បដិសេធ", "ds:a:no:%d" % o["id"], "danger")]]), photo=o["proof"])
    return True


def _answer(call, text=None, alert=False):
    try:
        K.bot.answer_callback_query(call.id, text, show_alert=alert)
    except Exception:
        pass


def on_callback(call):
    uid = call.from_user.id
    chat = call.message.chat.id
    parts = (call.data or "").split(":")
    _answer(call)
    try:
        if parts[1] == "a":
            if _adm(uid):
                _admin_cb(call, uid, parts)
            return
        p1 = parts[1]
        arg = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else None
        if p1 == "home":
            _edit(call, *home(uid))
        elif p1 == "c":
            _edit(call, *cat_screen(uid, arg))
        elif p1 == "p":
            _edit(call, *prod_screen(uid, arg))
        elif p1 == "pl":
            STATE.pop(uid, None)
            _edit(call, *plan_screen(uid, arg))
        elif p1 == "bb":
            pl = shop.plan(arg)
            if not pl:
                return
            _edit(call, _t(uid, "🛒 <b>បញ្ជាក់ការទិញ</b>\n💎 %s\n💵 %s\n👛 Balance: $%.2f\n\nបញ្ជាក់ទិញដោយ Balance?" % (
                _esc(_pl_name(pl, _lang(uid))), shop.price_txt(pl["price"]), K.bal(uid)),
                "🛒 <b>Confirm purchase</b>\n💎 %s\n💵 %s\n👛 Balance: $%.2f\n\nBuy with Balance?" % (
                _esc(_pl_name(pl, _lang(uid))), shop.price_txt(pl["price"]), K.bal(uid))),
                _kb([[("✅ " + _t(uid, "បញ្ជាក់ទិញ", "Confirm"), "ds:bc:%d" % arg, "progress")],
                     [("⬅️ " + _t(uid, "ត្រឡប់", "Back"), "ds:pl:%d" % arg)]]))
        elif p1 == "bc":
            res, o = shop.buy_with_balance(uid, arg, K.try_ded_bal)
            if res == "insufficient":
                _send(chat, _t(uid, "❌ Balance មិនគ្រប់គ្រាន់ សូមដាក់លុយសិន", "❌ Not enough balance, please top up"),
                      _kb([[("💸 " + _t(uid, "ដាក់លុយ", "Top Up"), "ds:topup", "progress")]]))
                return
            if res == "unavailable":
                _send(chat, "❌ " + _t(uid, "កញ្ចប់នេះមិនអាចទិញបានទេ", "Unavailable"))
                return
            try:
                K.bot.edit_message_reply_markup(chat, call.message.message_id, reply_markup=None)
            except Exception:
                pass
            _send(chat, "👛 " + _t(uid, "បានកាត់ Balance <b>$%.2f</b> · នៅសល់ <b>$%.2f</b>" % (o["price"], K.bal(uid)),
                                  "Charged <b>$%.2f</b> from Balance · left <b>$%.2f</b>" % (o["price"], K.bal(uid))))
            _after_paid(res, o)
            _notify_admins("👛 <b>Premium ទិញដោយ Balance</b>\n" + _admin_caption(o))
        elif p1 == "topup":
            b = K.bal(uid)
            lang = _lang(uid)
            _send(chat, "💸 <b>%s</b>\n━━━━━━━━━━━━━━━━━━\n💳 Balance: <b>$%.2f</b>\n━━━━━━━━━━━━━━━━━━\n%s" % (
                "ដាក់លុយ" if lang == "kh" else "Top Up", b, "ជ្រើស ចំនួន:" if lang == "kh" else "Choose Amount:"),
                K.deposit_amt_kb(uid))
        elif p1 == "kq":
            _send_khqr(uid, arg)
        elif p1 == "my":
            _edit(call, *my_orders(uid))
        elif p1 == "o":
            _edit(call, *order_detail(uid, arg))
        elif p1 == "cx":
            if shop.cancel(arg, uid):
                _edit(call, "🚫 " + _t(uid, "បានបោះបង់", "Cancelled"))
        elif p1 == "w":
            o = shop.order(arg)
            if o and str(o["uid"]) == str(uid) and o["status"] == ST_DELIVERED:
                STATE[uid] = {"a": "warranty", "order": arg}
                _send(chat, _t(uid, "🛡️ សូមសរសេរបញ្ហានៃ <code>#%s</code> (ឧ. ចូលគណនីមិនបាន)" % o["code"],
                               "🛡️ Describe the problem with <code>#%s</code>" % o["code"]))
    except Exception as e:
        K.logger.exception("[digishop] callback error: %s", e)


def _admin_cb(call, uid, parts):
    sub = parts[2] if len(parts) > 2 else "home"
    arg = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else None
    chat = call.message.chat.id
    if sub == "home":
        STATE.pop(uid, None); _edit(call, *adm_home())
    elif sub == "pend":
        _edit(call, *adm_list(ST_REVIEW, "🔎 <b>Premium — រង់ចាំពិនិត្យ KHQR</b>"))
    elif sub == "man":
        _edit(call, *adm_list(ST_MANUAL, "🧑‍💻 <b>Premium — រង់ចាំផ្ញើដោយដៃ</b>"))
    elif sub == "war":
        _edit(call, *adm_warranty())
    elif sub == "stock":
        _edit(call, *adm_stock())
    elif sub == "cat":
        _edit(call, *adm_products_flat())
    elif sub == "cat2":
        _edit(call, *adm_cats())
    elif sub == "c":
        _edit(call, *adm_cat(arg))
    elif sub == "p":
        _edit(call, *adm_prod(arg))
    elif sub == "pl":
        _edit(call, *adm_plan(arg))
    elif sub == "toggle":
        shop.d["settings"]["enabled"] = not shop.d["settings"].get("enabled", True); shop.save()
        _edit(call, *adm_home())
    elif sub == "tc":
        shop.toggle("categories", arg); _edit(call, *adm_cat(arg))
    elif sub == "tp":
        shop.toggle("products", arg); _edit(call, *adm_prod(arg))
    elif sub == "tpl":
        shop.toggle("plans", arg); _edit(call, *adm_plan(arg))
    elif sub == "delp":
        _edit(call, *adm_del_prod_confirm(arg))
    elif sub == "delp2":
        p = shop.delete_product(arg)
        _edit(call, "🗑️ " + _t(uid, "បានលុបផលិតផល %s" % _esc(p["name"]) if p else "មិនឃើញផលិតផល", "Deleted %s" % _esc(p["name"]) if p else "Product not found"),
              _kb([[("🏷️ ផលិតផល និងតម្លៃ", "ds:a:cat")]]))
    elif sub == "delpl":
        _edit(call, *adm_del_plan_confirm(arg))
    elif sub == "delpl2":
        pl = shop.delete_plan(arg)
        _edit(call, "🗑️ " + _t(uid, "បានលុបកញ្ចប់ %s" % _esc(pl["name_kh"]) if pl else "មិនឃើញកញ្ចប់", "Deleted %s" % _esc(pl["name_kh"]) if pl else "Plan not found"),
              _kb([[("🏷️ ផលិតផល និងតម្លៃ", "ds:a:cat")]]))
    elif sub == "addc":
        STATE[uid] = {"a": "addc"}; _send(chat, "➕ <code>emoji | ឈ្មោះខ្មែរ | English</code>")
    elif sub == "addp":
        STATE[uid] = {"a": "addp", "cat": arg}
        _send(chat, "➕ ផលិតផលថ្មី៖\n<code>ឈ្មោះ | តម្លៃ USD | ថ្ងៃធានា</code>\nឧ. <code>Netflix 1 Month | 2.5 | 30</code>\n(ថ្ងៃធានា ទុកទទេ ឬដាក់ 0 បើគ្មាន · ចង់ដាក់ emoji នាំមុខក៏បាន)\n\n📋 ចង់បន្ថែមច្រើនភ្លាមៗ? ដាក់មួយជួរមួយផលិតផល៖\n<code>Netflix 1 Month | 2.5 | 30\nCapCut Pro 1 Month | 2 | 30\nSpotify Premium 1 Month | 1.5 | 30</code>")
    elif sub == "addp2":
        STATE[uid] = {"a": "addp", "cat": shop.default_cat()}
        _send(chat, "➕ ផលិតផលថ្មី៖\n<code>ឈ្មោះ | តម្លៃ USD | ថ្ងៃធានា</code>\nឧ. <code>Netflix 1 Month | 2.5 | 30</code>\n(ថ្ងៃធានា ទុកទទេ ឬដាក់ 0 បើគ្មាន · ចង់ដាក់ emoji នាំមុខក៏បាន)\n\n📋 ចង់បន្ថែមច្រើនភ្លាមៗ? ដាក់មួយជួរមួយផលិតផល៖\n<code>Netflix 1 Month | 2.5 | 30\nCapCut Pro 1 Month | 2 | 30\nSpotify Premium 1 Month | 1.5 | 30</code>")
    elif sub == "addpf":
        STATE[uid] = {"a": "addp", "cat": arg, "force": True}
        _send(chat, "➕ ផលិតផលថ្មី (ស្ទួនឈ្មោះ)៖\n<code>ឈ្មោះ | តម្លៃ USD | ថ្ងៃធានា</code>")
    elif sub == "addpl":
        STATE[uid] = {"a": "addpl", "prod": arg}; _send(chat, "➕ <code>ឈ្មោះខ្មែរ | English | តម្លៃ USD | ថ្ងៃធានា</code>")
    elif sub == "price":
        STATE[uid] = {"a": "price", "plan": arg}; _send(chat, "💵 វាយតម្លៃថ្មីជា USD ឧ. <code>2.75</code>")
    elif sub == "ren":
        STATE[uid] = {"a": "rename", "plan": arg}; _send(chat, "✏️ <code>ឈ្មោះខ្មែរ | English</code>")
    elif sub == "rate":
        STATE[uid] = {"a": "rate"}; _send(chat, "💱 វាយអត្រា ឧ. <code>4100</code>")
    elif sub == "as":
        _ask_stock(uid, arg)
    elif sub == "vs":
        items = [s for s in shop.d["stock"] if s["plan"] == arg and s["status"] == "available"][:50]
        _send(chat, ("👀 ស្តុកនៅសល់ %d៖\n" % len(items)) + "\n".join("%d. <code>%s</code>" % (i + 1, _esc(s["content"])) for i, s in enumerate(items))
              if items else "📭 ស្តុកទទេ", _kb([[("⬅️ ត្រឡប់", "ds:a:pl:%d" % arg)]]))
    elif sub == "v":
        o = shop.order(arg)
        if o and o.get("proof"):
            K.bot.send_photo(chat, o["proof"], caption=_admin_caption(o), parse_mode="HTML",
                             reply_markup=_kb([[("✅ អនុម័ត", "ds:a:ok:%d" % o["id"], "progress"),
                                                ("❌ បដិសេធ", "ds:a:no:%d" % o["id"], "danger")]]) if o["status"] == ST_REVIEW else None)
    elif sub == "ok":
        res, o = shop.approve(arg)
        if res in ("delivered", "manual"):
            _after_paid(res, o)
            note = "✅ បានអនុម័ត #%s%s" % (o["code"], " និងផ្ញើគណនីស្វ័យប្រវត្តិ" if res == "delivered" else " · ស្តុកអស់ ត្រូវផ្ញើដោយដៃ")
        else:
            note = "ℹ️ បានដំណើរការរួចហើយ" + (" (#%s)" % o["code"] if o else "")
        _mark(call, note)
    elif sub == "no":
        o = shop.order(arg)
        if o and o["status"] == ST_REVIEW and o["method"] == "khqr":
            STATE[uid] = {"a": "reject", "order": arg}
            _send(chat, "❌ បដិសេធ #%s — វាយមូលហេតុ ឬ <code>-</code> ដើម្បីរំលង" % o["code"])
        else:
            _mark(call, "ℹ️ បានដំណើរការរួចហើយ")
    elif sub == "dl":
        o = shop.order(arg)
        if o:
            STATE[uid] = {"a": "deliver", "order": arg}
            _send(chat, "📨 ផ្ញើព័ត៌មានគណនីសម្រាប់ <b>#%s</b> (%s · %s)" % (o["code"], _esc(o["product"]), _esc(o["plan_kh"])))
    elif sub == "rf":
        o = shop.refund_manual(arg)
        if o:
            if o["method"] == "balance":
                K.add_bal(int(o["uid"]), o["price"])
            b = int(o["uid"])
            _safe(b, _t(b, "↩️ ការបញ្ជាទិញ Premium <code>#%s</code> ត្រូវបានសងប្រាក់វិញ%s" % (
                o["code"], " ចូល Balance" if o["method"] == "balance" else ""),
                "↩️ Premium order <code>#%s</code> was refunded" % o["code"]))
            _edit(call, *adm_list(ST_MANUAL, "🧑‍💻 <b>Premium — រង់ចាំផ្ញើដោយដៃ</b>"))
        else:
            _send(chat, "ℹ️ មិនអាចសងប្រាក់បានទេ")


def _mark(call, note):
    try:
        if call.message.content_type == "photo":
            K.bot.edit_message_caption((call.message.caption or "") + "\n\n" + note, call.message.chat.id,
                                       call.message.message_id, reply_markup=None)
            return
    except Exception:
        pass
    _send(call.message.chat.id, note)


def setup(kmod):
    """Called once from kaijaklike_bot at import."""
    global K, shop
    K = kmod
    shop = Shop(K._dpath("digishop.json"))
    K.bot.register_callback_query_handler(on_callback, func=lambda c: (c.data or "").startswith(PREFIX))
    K.logger.info("[digishop] Premium Account shop ready: %s", shop.path)
    return shop
