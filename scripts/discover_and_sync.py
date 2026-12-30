#!/usr/bin/env python3
"""
Thai Fund 12-Gate Monitor & Auto-Radar v3.1
Auto-Discovery & Self-Updating Pipeline powered by SEC Thailand Open Data API **v2**
(https://api.sec.or.th/v2/fund/...  — key จาก https://secopendata.sec.or.th)

Modes:
  --mode discover : กวาด Fund Profile ทั้งตลาด (ระดับคลาส), กรองตาม radar_rules.json,
                    ดึง NAV / ค่าธรรมเนียม / สถิติ / ผลตอบแทน แล้วให้คะแนน 12-Gate
  --mode daily    : อัปเดต NAV/AUM ของกองที่มีอยู่แล้ว + คำนวณคะแนนใหม่
  --mode demo     : สร้าง baseline จาก config/manual_overrides.json (ไม่เรียก API)

Exit codes (workflow จะ fail และไม่ push ถ้า != 0):
  0 = สำเร็จ
  2 = SEC_API_KEY ผิด / ยังไม่ได้ subscribe (401/403)
  3 = API ล่ม หรือข้อมูลรอบนี้ไม่ผ่าน sanity guard -> ไม่เขียนไฟล์
  4 = ไม่มี key แต่ข้อมูลเดิมเป็นข้อมูลจริง -> ไม่ยอมเขียนทับด้วย demo (ใช้ --force ถ้าตั้งใจ)
"""

import argparse
import datetime
import html
import json
import math
import os
import re
import urllib.parse
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sec_api import SecApi, SecApiError, SecAuthError  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"

ICT = datetime.timezone(datetime.timedelta(hours=7))
LIVE_MODES = ("discover", "daily")
NON_CLASS_NAMES = {"", "-", "MAIN"}
VALID_STATUS = {"PASS", "CAUTION", "HARD_FAIL", "NO_DATA"}
CHANGELOG_KEEP = 80
SCHEMA_VERSION = "4.4.2-hybrid"

# Fields where SEC data wins (override is only a fallback when SEC has no value)
API_PREFERRED = {
    "nav", "nav_date", "aum_thb_m", "ter_pct", "frontend_fee_pct", "max_dd_5y_pct",
    "risk_level", "factsheet_url", "name_th", "name_en", "master_fund",
}
# Keys in manual_overrides.json that are metadata, not fund fields
OVERRIDE_META = {"aliases", "sec_proj_id", "sec_fund_class_name"}
UPGRADE_NOTES = {
    # Shown once, on the first run after the upgrade; repos coming straight from v4.2.2 data get the whole story.
    "4.4.2-hybrid": ("อัปเดต v4.3.0–v4.4.2 และเริ่ม Formula Freeze (ธ.ค. 2569 – มิ.ย. 2570)",
                     "ตัดคลาสที่ไม่ได้ขายรายย่อย · มิติที่ไม่มีข้อมูลนับเป็นค่ากลาง 50 · All-in Cost รวมค่าใช้จ่ายของ ETF หลัก · "
                     "X-Ray เติมช่วงที่ NAV ขาดหาย · v4.4.2: TD ไม่ถูกปรับเทียบกลุ่มค่าเงินแล้ว (ปรับเฉพาะผลตอบแทนเทียบกลุ่ม AIMC) "
                     "และหักคะแนน TD บวกเกิน +1.5% เฉพาะกองดัชนี/ทองคำ · ตั้งแต่รุ่นนี้ล็อกสูตรคะแนน 6 เดือน "
                     "(น้ำหนัก 40/25/15/10/10, ค่ากลาง 50, รวม TER กองหลัก) — เปลี่ยนได้เฉพาะข้อมูลและหน้าเว็บ"),
    # v4.4.x changed the web page only; the data written is the v4.3.0 format. This note is shown once, on the first run
    # after the upgrade, so it also carries the v4.3.0 changes for repos that go straight from v4.2.2 data.
    "4.4.1-hybrid": ("อัปเดต v4.3.0–v4.4.1: แก้สูตรคะแนน ข้อมูล และหน้าเว็บ",
                     "ตัดคลาสที่ไม่ได้ขายรายย่อย (-C, -Z, -IA, -PA, -P …) · กองที่ข้อมูลไม่ครบถูกดึงเข้าหาค่ากลาง 50 · TD บวกเกิน +1.5%/ปี "
                     "ถูกหักคะแนน · All-in Cost รวมค่าใช้จ่ายของ ETF หลัก · X-Ray เติมช่วงที่ NAV ขาดหาย · หน้าเว็บ: แผน DCA รองรับกองผสม, "
                     "เพดาน E-Class นับ RMF / Thai ESG ชนิด E, เตือนชุดที่ไม่ใช่ PASS, Sentinel แสดงเหตุผล Hard-Fail จริง, สำรอง/กู้คืนข้อมูล"),
    "4.3.0-hybrid": ("อัปเดต v4.3.0: แก้สูตรคะแนนและข้อมูลตามผลตรวจ (Critical/High)",
                     "ตัดคลาสที่ไม่ได้ขายรายย่อย (-C, -Z, -IA, -PA, -P …) · Quality Score: กองที่ข้อมูลไม่ครบถูกดึงเข้าหาค่ากลาง 50 "
                     "(ไม่ได้ 100 จากข้อมูลครึ่งเดียว) และ TD บวกเกิน +1.5%/ปี ถูกหักคะแนน · รวมค่าใช้จ่ายของ ETF หลักเข้า All-in Cost · "
                     "แยกกลุ่ม 'หุ้นโลกไม่รวมสหรัฐ' ออกจาก MSCI World · ฝรั่งเศสนับเป็น UCITS · X-Ray เติมช่วงที่ NAV ขาดหายตามเวลาจริง"),
    "4.2.2-hybrid": ("อัปเดต v4.2.2: ตัดคลาสพิเศษที่หลุดเข้ามา (-UH-I, -UH-P, -UH-S, -C)",
                     "กฎคลาสค่าเงินของ v4.1.0 ทำให้คลาสสำหรับผู้ลงทุนสถาบัน / บริการบริหารพอร์ต (เช่น TLUS500-UH-I, "
                     "TLUS500-UH-P, ES-GINCOME-UH-S) เข้ามาในเรดาร์ — ตัดออกแล้ว · คลาส X (เช่น TLUS500-UH-X, ONE-GOLD-X-UH) "
                     "เป็นคลาสรายย่อยที่ซื้อได้เฉพาะช่องทางพิเศษ จึงยังอยู่ พร้อมป้าย 'ช่องทางพิเศษ'"),
    "4.2.1-hybrid": ("อัปเดต v4.2.1: แก้ TD / ผลตอบแทนเทียบกลุ่มของกองอายุน้อยที่คำนวณจากช่องว่าง",
                     "Fact Sheet ใส่ผลตอบแทน 0.00% แทน 'ไม่มีข้อมูล' ในช่วง 3 ปี/5 ปีของกองที่อายุยังไม่ถึง ทำให้บางกองติดลบเทียบกลุ่ม −11% ถึง −24% "
                     "(เช่น กลุ่ม KT-… ที่เปิดปี 2024) — ตอนนี้ไม่นับช่วงที่ยาวกว่าอายุกอง และไม่นับค่า 0.00% · "
                     "แก้คลาส UHCRMF ถูกจัดเป็น 'ไม่ hedge' เพราะรหัสขึ้นต้นด้วย UH"),
    "4.2.0-hybrid": ("อัปเดต v4.2.0 (Phase 2): เทียบ TD / ผลตอบแทนเทียบกลุ่มของกองไม่ hedge กับกองไม่ hedge ด้วยกัน",
                     "กองดัชนีแบบ UNHEDGED ที่มีกองไม่ hedge ดัชนีเดียวกัน ช่วงเวลาเดียวกัน ≥ 3 โครงการ (และกองค่าเงินแบบอื่น ≥ 3 โครงการ) "
                     "ถูกหักส่วนต่างที่มาจากค่าเงินบาท (เฉพาะเมื่อห่างกัน ≥ 1%/ปี) ออกก่อนให้คะแนน TD และผลตอบแทนเทียบกลุ่ม — ตัวเลขดิบจาก ก.ล.ต. ไม่เปลี่ยน "
                     "(ดูวิธีคิดในหน้ารายละเอียดกอง)"),
    "4.1.0-hybrid": ("อัปเดต v4.1.0 (Phase 1): นโยบายค่าเงิน 3 แบบ + คลาส -UH/-H ไม่ตกหล่น",
                     "ทุกกองมี fx_class = UNHEDGED / DYNAMIC / HEDGED (ดูทั้งนโยบาย SEC และชื่อ/รหัส -UH, UNHEDGE, อันเฮดจ์) · "
                     "คลาสสกุลเงินแบบ -UH / -H ในโครงการหลายคลาสเข้าเรดาร์แล้ว (ให้ Gate 3/4/11 ตัดสินแทนการตัดทิ้งเพราะไม่มี -A/-E) · "
                     "Sibling Proxy ใน X-Ray ใช้ได้เฉพาะคลาสที่นโยบายค่าเงินและสกุลเงินตรงกัน · "
                     "กู้ TD / ผลตอบแทนเทียบกลุ่ม / นโยบายปันผล ที่หายไปในรอบ discover 2026-12-06 (API ส่งค่าว่าง) "
                     "และเก็บค่าเดิมไว้เมื่อ API ว่างในรอบต่อไป"),
    "4.0.11-hybrid": ("อัปเดต v4.0.11: MDD ของกองธีมที่ร่วงจริงถูกนับคะแนนแล้ว",
                      "ตัด MDD เป็น 'ข้อมูลผิดปกติ' เฉพาะกองดัชนีที่ต่ำกว่า −70% และห่างจากค่ากลางกองดัชนีเดียวกันเกิน 40 จุด "
                      "(เช่น K-JPX-C(A)) · กองธีม/active ที่ร่วงหนักจริงถูกหักคะแนน MDD ตามจริง · "
                      "changelog แยกข่าวกองนอกพอร์ตออกจากการแจ้งเตือน"),
    "3.1-autoflow": ("อัปเกรดเกณฑ์เป็น v3.1 (เลิกให้ PASS ฟรี)",
                     "Gate ที่ยังไม่มีข้อมูลแสดงเป็น NO_DATA แทน PASS — คะแนนเปลี่ยนจากการอัปเกรดเกณฑ์ ไม่ใช่กองเปลี่ยน"),
    "3.2-autoflow": ("อัปเกรด Gate 10: ประเมินการซ้อนกันอัตโนมัติ",
                     "ประเมินจากดัชนี/ภูมิภาคของแต่ละกองเทียบกับกองในพอร์ต (ซ้อน ≥ 80% = CAUTION) — "
                     "คะแนนเปลี่ยนจากการอัปเกรดเกณฑ์ ไม่ใช่กองเปลี่ยน"),
    "4.0.6-hybrid": ("อัปเดต v4.0.6: TER 0.00% = ยังไม่มีข้อมูล",
                     "SEC รายงาน TER 0.00% ในคลาสที่ยังไม่มีตารางค่าธรรมเนียม — ไม่นับเป็นค่าธรรมเนียมฟรีอีกต่อไป "
                     "(ใช้ TER จากคลาสพี่น้องถ้ามี ไม่งั้นมิติต้นทุนเป็น 'รอข้อมูล Fact Sheet')"),
    "4.0.4-hybrid": ("อัปเดต v4.0.4: แยกกองตลาดเงิน + คลาสที่ไม่มี NAV",
                     "กองตราสารหนี้ระดับความเสี่ยง 1–2 (ตลาดเงิน) จัดกลุ่ม MONEY_MARKET และไม่ถูกเลือกเป็นตราสารหนี้กันชนโดยอัตโนมัติ · "
                     "คลาสที่ SEC ไม่มี NAV (อาจยังไม่เปิดขาย/ไม่มีผู้ถือ) = ข้อมูลไม่พอ ไม่ใช้จัดอันดับ · คลาสสกุลเงิน USD ตรวจจากชื่อกองด้วย"),
    "4.0.2-hybrid": ("อัปเดต v4.0.2: TER ประมาณการจากคลาสพี่น้อง + ซ่อนคลาสปันผล Thai ESG",
                     "กองที่ SEC ไม่มีตารางค่าธรรมเนียมของคลาสนั้นใช้ TER ของคลาสอื่นในกองเดียวกัน (ค่าสูงสุด) "
                     "และติดป้ายประมาณการ · คลาสปันผลของ Thai ESG/ESGX (-D) ถูกซ่อนเหมือน D-Class · เก็บข้อมูลวินิจฉัย NAV"),
    "4.0.1-hybrid": ("อัปเดต v4.0.1: ผลประเมินชุดเดียว + หมวดดัชนีภูมิภาค/ธีม",
                     "ผลประเมิน = ด่านโครงสร้าง → ความครบถ้วนข้อมูล ≥ 60% → คะแนนคุณภาพ ≥ 70 · G1/G2/G9 ไม่ตกทันทีแล้ว · "
                     "G10 ไม่นับคะแนน · MDD เทียบกองดัชนีเดียวกันที่อายุ ≥ 3 ปี · ตราสารหนี้ hedge ตัดสินจากนโยบาย · "
                     "แยก Nasdaq/ญี่ปุ่น/จีน/EM/factor ไปหมวด REGIONAL_INDEX"),
    "4.0-hybrid": ("อัปเกรดเป็น v4.0 Hybrid Quality Score (40/25/15/10/10)",
                   "แยก Eligibility / Hard-Fail ออกจากคะแนนคุณภาพ 100 คะแนน พร้อมแก้หมวดทองคำ (GOLD_SATELLITE) และ Renormalize เมื่อ NO_DATA"),
}


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------
def now_ict():
    return datetime.datetime.now(ICT)


def now_ict_str():
    return now_ict().strftime("%Y-%m-%d %H:%M ICT")


def today_ict():
    return now_ict().date()


def load_json(path: Path, default=None):
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, payload):
    """Atomic write: never leaves a half-written JSON on disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def norm_code(s) -> str:
    """'SCBWORLD(E)' -> 'SCBWORLDE', 'KKP US500-UH-E' -> 'KKPUS500UHE'."""
    return re.sub(r"[^0-9A-Zก-๙]", "", str(s or "").upper())


def to_float(v):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "").replace("%", "")
    if s in ("", "-", "N/A", "NA", "n/a", "null", "None"):
        return None
    try:
        return float(s)
    except ValueError:
        m = re.search(r"-?\d+(?:\.\d+)?", s)
        return float(m.group(0)) if m else None


def strip_html(s, limit=240):
    if not s:
        return None
    txt = re.sub(r"<[^>]+>", " ", str(s))
    txt = html.unescape(txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    if not txt:
        return None
    return txt if len(txt) <= limit else txt[: limit - 1] + "…"


def sanitize_url(url):
    """Ensure non-empty URLs include an explicit http(s) scheme."""
    if url is None:
        return None
    s = str(url).strip()
    if not s or s.lower() in ("null", "none", "undefined", "-"):
        return None
    if not re.match(r"^https?://", s, re.IGNORECASE):
        s = "https://" + s.lstrip("/")
    return s


def is_gold_commodity_text(hay_upper: str, rules: dict) -> bool:
    """Detect physical/feeder gold commodity funds while excluding gold mining equities."""
    gold_cfg = (rules.get("scope") or {}).get("optional_satellites", {}).get("GOLD", {})
    kws = [str(k).upper() for k in gold_cfg.get("keywords", ["GOLD", "ทองคำ"]) if k]
    excl = [str(k).upper() for k in gold_cfg.get("exclude_keywords", ["MINER", "MINERS", "เหมือง"]) if k]
    hay_upper = re.sub(r"GOLDMAN|GOLDEN", " ", hay_upper or "")   # Goldman Sachs feeders are not gold funds
    if not any(k in hay_upper for k in kws):
        return False
    if any(k in hay_upper for k in excl):
        return False
    return True


def class_key(name) -> str:
    n = (name or "").strip()
    return "main" if n.upper() in NON_CLASS_NAMES else n.upper()


def class_code(row) -> str:
    fc = (row.get("fund_class_name") or "").strip()
    if fc.upper() in NON_CLASS_NAMES:
        return (row.get("proj_abbr_name") or "").strip()
    return fc


def make_uid(proj_id, fund_class_name) -> str:
    return f"{proj_id}|{class_key(fund_class_name)}"


def contains_kw(haystack_upper: str, kw: str) -> bool:
    """Substring match (same semantics as v3.0 so 'LTF' still catches 'KFLTF50').
    Term funds are now caught by SEC's proj_term_flag, so the bare 'TERM' keyword was removed
    from radar_rules.json (it used to drop 'SHORT TERM' / 'LONG TERM' bond funds by mistake)."""
    k = (kw or "").upper()
    return bool(k.strip()) and k in haystack_upper


def amc_short(name_en, name_th, rules) -> str:
    mapping = {k: v for k, v in rules.get("amc_short_names", {}).items() if not k.startswith("_")}
    up = (name_en or "").upper()
    for key, short in mapping.items():
        if key.upper() in up:
            return short
    base = (name_en or name_th or "").strip()
    base = re.sub(r"(?i)\b(ASSET MANAGEMENT|COMPANY|PUBLIC|LIMITED|CO\.,?|LTD\.?)\b", "", base)
    return re.sub(r"\s+", " ", base).strip() or (name_th or "AMC")


def asset_type(policy_desc):
    p = (policy_desc or "").lower()
    if not p:
        return None
    if any(k in p for k in ("ผสม", "mixed", "balanced", "allocation")):
        return "MIXED"
    if any(k in p for k in ("ตราสารหนี้", "ตราสารแห่งหนี้", "fixed income", "bond", "ตลาดเงิน", "money market")):
        return "BOND"
    if any(k in p for k in ("ตราสารทุน", "ตราสารแห่งทุน", "equity")):
        return "EQUITY"
    return "OTHER"


CCY_TOKENS = {"UH", "H", "UNHEDGE", "UNHEDGED", "HEDGE", "HEDGED"}
RETAIL_LETTERS = {"A", "E", "D", "R"}
# Words in an SEC class detail that mark a class not sold to ordinary retail investors
NON_RETAIL_DETAIL_RE = re.compile(r"สถาบัน|institution|สำรองเลี้ยงชีพ|provident|กลุ่มพิเศษ|บริหารพอร์ต|discretionary|asset allocation model"
                                  r"|ผู้ลงทุนกลุ่ม|นิติบุคคล|\bpvd\b")
# v4.3.0: class letters that mark a non-retail class, whatever else the code says (checked before A/E/RMF/ThaiESG):
# C / Z (KAsset "ชนิด C/Z" — the retail class is "-A ชนิดผู้ลงทุนทั่วไป"), I / IA / IB (institutional),
# P / PA / PB (provident-fund / "RMF for PVD" classes, group classes such as SCBGQUAL(P)).
NON_RETAIL_CLASS_TOKENS = {"C", "Z", "I", "IA", "IB", "P", "PA", "PB"}


def class_suffix_tokens(code, abbr=""):
    """Class tokens of a code. 'TLUS500-UH-I' / 'TLUS500-UH' -> ['I']; 'ONE-GOLD-X-UH' / 'ONE-GOLD' -> ['X', 'UH'].
    When the project abbreviation is not a prefix of the code ('KKP G-UBOND-H' / 'KKP G-UBOND-H FUND'), only the
    tokens after the last currency tag, and tokens in brackets ('SCBRF(IA)'), are class tokens."""
    c, a = (code or "").upper().strip(), (abbr or "").upper().strip()
    if a and c.startswith(a):
        return [t for t in re.split(r"[-()\s]+", c[len(a):]) if t]
    parts = [t for t in re.split(r"[-()\s]+", c) if t]
    last = max((i for i, t in enumerate(parts) if t in CCY_TOKENS), default=None)
    out = parts[last + 1:] if last is not None else []
    out += [t for t in re.findall(r"\(([A-Z]{1,3})\)", c) if t not in out]
    return out


def is_non_retail_class(code, abbr="", class_detail=""):
    """v4.3.0: institutional / provident-fund / group / special classes (K-US500X-C(A), M-RMF-P, K-GDBOND-Z(A),
    SCBGOFIX(IA), LHWORLD-PA ...)."""
    if NON_RETAIL_DETAIL_RE.search((class_detail or "").lower()):
        return True
    return any(t in NON_RETAIL_CLASS_TOKENS for t in class_suffix_tokens(code, abbr))


def special_class_letters(code, abbr=""):
    """Short class letters that are neither a currency tag nor a retail A/E/D/R letter ('I', 'P', 'S', 'C', 'X' ...)."""
    return [t for t in class_suffix_tokens(code, abbr) if len(t) <= 2 and t not in CCY_TOKENS and t not in RETAIL_LETTERS]


def currency_class_rule(code, abbr=""):
    """v4.2.2. 'General' for a retail currency class (-UH, -H, (UH), and the special-channel X classes such as
    TLUS500-UH-X / ONE-GOLD-X-UH that retail buys through one app), 'OTHER' for a class that carries a currency
    tag but is meant for other investors (-UH-I institutional, -UH-P, -UH-S portfolio-service ...), None when the
    code has no currency tag."""
    c = (code or "").upper().strip()
    tokens = [t for t in re.split(r"[-()\s]+", c) if t]
    if not any(t in CCY_TOKENS for t in tokens):
        return None
    special = special_class_letters(c, abbr)
    if not special or set(special) <= {"X"}:
        return "General"
    return "OTHER"


def is_special_channel_class(code, abbr=""):
    """Retail class sold only through a particular channel / app (the 'X' classes)."""
    return "X" in special_class_letters(code, abbr) and currency_class_rule(code, abbr) == "General"


def is_dividend_class_code(code_upper, class_detail_lower=""):
    """Dividend unit class inside a tax-wrapper project (Thai ESG / ESGX)."""
    c = (code_upper or "").upper().strip()
    if re.search(r"(-L?D|\dD|ESGX?D|\(D\)|ESGX?D\))$", c):
        return True
    det = class_detail_lower or ""
    return ("ปันผล" in det or "dividend" in det) and not any(k in det for k in ("ไม่จ่าย", "สะสม", "accumulat"))


def detect_share_class(code, proj_abbr="", class_detail="", tax_type="", name=""):
    c = (code or "").upper().strip()
    flat = re.sub(r"[\s\-_]", "", c)
    tax = re.sub(r"\s", "", (tax_type or "").upper())
    det = (class_detail or "").lower()
    # v4.3.0: a non-retail class is never A / E / RMF / ThaiESG(X), whatever its other letters say
    if is_non_retail_class(c, proj_abbr, det):
        return "OTHER"
    if ("THAIESG" in tax or "THAIESG" in flat) and is_dividend_class_code(c, det):
        return "D-Class"      # e.g. "KFGBTHAIESG-D", "ES-DIV70THAIESGX-68D", "SCBTP(ThaiESGD)"
    if "THAIESGX" in tax or "THAIESGX" in flat:
        return "ThaiESGX"
    if "THAIESG" in tax or "THAIESG" in flat:
        return "ThaiESG"
    if "SSF" in tax or flat.endswith("SSF") or "SSFX" in flat:
        return "SSF"
    # Special letter classes ("ชนิด F", "ชนิด M", "ชนิด ES" ...) are not retail E/A classes,
    # even inside an RMF project (e.g. "KKP  INRMF-F")
    m = re.fullmatch(r"ชนิด\s*\(?([a-z]{1,3})\)?", det.strip())
    if m and m.group(1) not in ("e", "a"):
        return "OTHER"
    if "RMF" in flat or "เพื่อการเลี้ยงชีพ" in (name or ""):
        return "RMF"
    if "อิเล็กทรอนิกส์" in det or "electronic" in det or "online" in det or re.search(r"ชนิด\s*\(?e\)?$", det):
        return "E-Class"
    if "ไม่จ่าย" in det or "สะสมมูลค่า" in det or "accumulat" in det or re.search(r"ชนิด\s*\(?a\)?$", det):
        return "A-Class"
    if "อัตโนมัติ" in det or "auto redemption" in det:
        return "R-Class"
    if "ปันผล" in det or "dividend" in det:
        return "D-Class"
    if "ควบประกัน" in det or "insurance" in det:
        return "IN-Class"
    if "ทั่วไป" in det or "general" in det:
        return "General"   # ชนิดทั่วไป — นโยบายปันผลดูจาก SEC dividend_policy (Gate 3)
    abbr = (proj_abbr or "").upper().strip()
    suffix = c[len(abbr):].strip() if abbr and c.startswith(abbr) and c != abbr else ""
    if re.search(r"(\(E\)|-E)$", c) or suffix in ("E", "-E", "(E)"):
        return "E-Class"
    if re.search(r"(\(A\)|-A)$", c) or suffix in ("A", "-A", "(A)"):
        return "A-Class"
    if re.search(r"(\(D\)|-D)$", c) or suffix in ("D", "-D", "(D)"):
        return "D-Class"
    # Currency-variant retail classes ("KKP PGE-UH", "XYZ-H", "...(UH)") — accumulation or not is decided by
    # the SEC dividend policy in Gate 3, so they must not be dropped just for lacking an -A / -E suffix.
    # v4.2.2: but a currency tag next to another class letter (-UH-I, -UH-P, -UH-S) is a special class.
    rule = currency_class_rule(c, abbr)
    if rule:
        return rule
    if not special_class_letters(c, abbr) and not NON_RETAIL_DETAIL_RE.search(det) \
            and ("ป้องกันความเสี่ยง" in det or "hedg" in det or "อันเฮดจ์" in (name or "")):
        return "General"
    return "OTHER"


# ---------------------------------------------------------------------------
# Classification (scope filter)
# ---------------------------------------------------------------------------
def row_info(row):
    code = class_code(row)
    info = {
        "code": code,
        "proj_abbr_name": (row.get("proj_abbr_name") or "").strip(),
        "name_en": (row.get("proj_name_en") or "").strip(),
        "name_th": (row.get("proj_name_th") or "").strip(),
        "policy_desc": (row.get("policy_desc") or "").strip(),
        "class_detail": (row.get("fund_class_detail") or "").strip(),
        "tax_type": (row.get("fund_class_tax_incentive_type") or "").strip(),
        "fund_status": (row.get("fund_status") or "").strip(),
        "proj_term_flag": (row.get("proj_term_flag") or "").strip(),
        "proj_retail_type": (row.get("proj_retail_type") or "").strip(),
        "invest_country_flag": str(row.get("invest_country_flag") or "").strip(),
        "management_style": (row.get("management_style") or "").strip().upper(),
    }
    info["share_class"] = detect_share_class(
        code, info["proj_abbr_name"], info["class_detail"], info["tax_type"], info["name_th"]
    )
    info["asset_type"] = asset_type(info["policy_desc"])
    info["is_class_fund"] = class_key(row.get("fund_class_name")) != "main"
    return info


def classify(info, rules):
    """Return (category, reason). category=None means out of scope."""
    scope = rules["scope"]
    flt = scope.get("sec_filters", {})
    hay = " ".join([
        info["code"], info["proj_abbr_name"], info["name_en"], info["name_th"],
        info["class_detail"], info["tax_type"],
    ]).upper()

    st = info.get("fund_status")
    if st and flt.get("allowed_fund_status") and st not in flt["allowed_fund_status"]:
        return None, f"status={st}"
    rt = info.get("proj_retail_type")
    if rt and flt.get("allowed_retail_type") and rt not in flt["allowed_retail_type"]:
        return None, f"retail_type={rt}"
    if flt.get("exclude_term_funds", True) and info.get("proj_term_flag", "").upper() == "Y":
        return None, "term fund"
    for bad in scope.get("exclude_keywords", []):
        if contains_kw(hay, bad):
            return None, f"keyword:{bad}"
    sc = info["share_class"]
    if sc in scope.get("exclude_share_classes", []):
        return None, f"class:{sc}"
    # Multi-class projects: keep only the classes we actually buy (E/A/General/tax classes).
    # Drops e.g. SCBWORLD(P) group class, (IN) insurance-linked, KKP -F/-M/-ES special classes.
    preferred = scope.get("preferred_share_classes")
    if preferred and info.get("is_class_fund") and sc not in preferred:
        return None, f"class:{sc}"

    included = scope.get("included_categories", [])
    cat_kw = scope.get("category_keywords", {})
    asset = info.get("asset_type")
    flag = info.get("invest_country_flag")
    style = info.get("management_style")

    # Classify gold commodity feeders BEFORE bond/other keyword matching (e.g. PRINCIPAL iGOLD has "INCOME" in Thai name).
    # Keep gold mining equity funds (asset_type == "EQUITY" or MINERS) in equity scope.
    gold_cfg = scope.get("optional_satellites", {}).get("GOLD", {})
    if gold_cfg.get("enabled", True) and asset != "EQUITY" and is_gold_commodity_text(hay, rules):
        return "GOLD_SATELLITE", "gold"

    for cat in ["THAI_ESG_ESGX", "RMF", "BALANCED", "GLOBAL_US_INDEX", "THAI_GLOBAL_BOND"]:
        if cat not in included:
            continue
        hit = any(k and k.upper() in hay for k in cat_kw.get(cat, []))
        if cat == "THAI_ESG_ESGX" and sc in ("ThaiESG", "ThaiESGX"):
            hit = True
        if cat == "RMF" and sc == "RMF":
            hit = True
        if not hit:
            continue
        if cat == "GLOBAL_US_INDEX":
            if flt.get("global_index_requires_foreign_flag") and flag and flag != "1":
                continue
            if flt.get("global_index_requires_passive") and style and style not in ("PM", "PN"):
                continue
            if asset in ("BOND", "MIXED"):
                continue
        if cat == "THAI_GLOBAL_BOND" and asset in ("EQUITY", "MIXED"):
            continue
        if cat == "BALANCED" and asset in ("EQUITY", "BOND"):
            continue
        return cat, "keyword"

    return None, "no-category"


# ---------------------------------------------------------------------------
# Manual overrides
# ---------------------------------------------------------------------------
class Overrides:
    def __init__(self, doc):
        self.funds = {k: v for k, v in (doc or {}).get("funds", {}).items() if not k.startswith("_")}
        self.by_sec = {}
        self.by_norm = {}
        for code, ov in self.funds.items():
            if ov.get("sec_proj_id"):
                self.by_sec[(ov["sec_proj_id"], class_key(ov.get("sec_fund_class_name") or "main"))] = code
            for alias in [code] + list(ov.get("aliases", [])):
                n = norm_code(alias)
                if n and n not in self.by_norm:
                    self.by_norm[n] = code

    def match(self, proj_id=None, fund_class_name=None, code=None):
        if proj_id and (proj_id, class_key(fund_class_name)) in self.by_sec:
            return self.by_sec[(proj_id, class_key(fund_class_name))]
        n = norm_code(code)
        return self.by_norm.get(n) if n else None

    def keys_for(self, code):
        ov = self.funds.get(code, {})
        return [code] + list(ov.get("aliases", []))


def apply_override(fund, ov_code, overrides: Overrides):
    """Merge manual data. Remembers previous values so the next run can undo/redo cleanly."""
    ov = overrides.funds.get(ov_code)
    if not ov:
        return fund
    pre = fund.setdefault("_pre_override", {})
    for k, v in ov.items():
        if k.startswith("_") or k in OVERRIDE_META:
            continue
        cur = fund.get(k)
        if k in API_PREFERRED and cur not in (None, ""):
            continue
        if cur != v:
            pre.setdefault(k, cur)
            fund[k] = v
    fund["override_key"] = ov_code
    srcs = fund.setdefault("data_sources", [])
    if "manual_overrides.json" not in srcs:
        srcs.append("manual_overrides.json")
    return fund


def undo_override(fund):
    pre = fund.pop("_pre_override", None) or {}
    for k, v in pre.items():
        if v is None:
            fund.pop(k, None)
        else:
            fund[k] = v
    fund.pop("override_key", None)
    if "data_sources" in fund:
        fund["data_sources"] = [s for s in fund["data_sources"] if s != "manual_overrides.json"]
    return fund


# ---------------------------------------------------------------------------
# Portfolio pin matching
# ---------------------------------------------------------------------------
class Pins:
    def __init__(self, portfolio, overrides: Overrides):
        self.codes = [f["code"] for f in (portfolio or {}).get("tracked_core_funds", [])]
        self.norm_to_pin = {}
        self.sec_to_pin = {}
        for p in self.codes:
            for alias in overrides.keys_for(p):
                self.norm_to_pin.setdefault(norm_code(alias), p)
            ov = overrides.funds.get(p, {})
            if ov.get("sec_proj_id"):
                self.sec_to_pin[(ov["sec_proj_id"], class_key(ov.get("sec_fund_class_name") or "main"))] = p

    def match(self, proj_id, fund_class_name, code):
        hit = self.sec_to_pin.get((proj_id, class_key(fund_class_name)))
        return hit or self.norm_to_pin.get(norm_code(code))


# ---------------------------------------------------------------------------
# Gate 10 — index/region-level overlap estimate (SEC has no look-through holdings)
# ---------------------------------------------------------------------------
BOND_HINT = ("BOND", "FIXED", "INCOME", "ตราสารหนี้", "พันธบัตร")
GOV_HINT = ("GOVERNMENT", "GOV ", "GOVT", "TREASURY", "พันธบัตรรัฐบาล", "รัฐบาล")
MM_HINT = ("MONEY MARKET", "ตลาดเงิน", "CASH")


def kw_in(hay_upper, kw):
    """ASCII keyword must not run into a following letter ('WORLD' != 'WORLDWIDE', 'NASDAQ100' still OK).
    Prefix '^' also blocks a preceding letter/digit ('^NDX' != 'INDX'). Thai keywords = plain substring."""
    k = str(kw or "").upper().strip()
    left = k.startswith("^")
    k = k.lstrip("^")
    if not k:
        return False
    if re.fullmatch(r"[A-Z0-9 &\-\.]+", k):
        pat = (r"(?<![A-Z0-9])" if left else "") + re.escape(k) + r"(?![A-Z])"
        return re.search(pat, hay_upper) is not None
    return k in hay_upper


def _gold_text(hay_upper):
    h = re.sub(r"GOLDMAN|GOLDEN", " ", hay_upper or "")
    return ("GOLD" in h or "ทองคำ" in h) and "MINER" not in h and "เหมือง" not in h


def overlap_profile(fund, model):
    """Return (profile_key, weight_vector) or (None, None) when the exposure can't be identified."""
    profiles = model.get("profiles", {})
    manual = fund.get("overlap_index")  # manual_overrides.json may pin the index, e.g. "MSCI_WORLD"
    if manual in profiles:
        return manual, profiles[manual]
    hay = " " + " ".join(str(fund.get(k) or "") for k in (
        "master_fund_sec", "master_fund", "benchmark_text", "name_en", "code", "proj_abbr_name", "name_th")).upper() + " "
    flag = str(fund.get("invest_country_flag") or "")
    asset = fund.get("asset_type")
    cat = fund.get("category")

    def pick(key):
        return (key, profiles[key]) if key in profiles else (None, None)

    if cat == "GOLD_SATELLITE" or (asset != "EQUITY" and _gold_text(hay)):
        return pick("GOLD")
    is_bond = asset == "BOND" or (asset is None and cat in ("THAI_GLOBAL_BOND",)) or \
        (asset is None and any(k in hay for k in BOND_HINT) and cat != "GLOBAL_US_INDEX")
    if is_bond:
        rl = fund.get("risk_level")
        if any(k in hay for k in MM_HINT) or (isinstance(rl, (int, float)) and 1 <= rl <= 2):
            return pick("MONEY_MARKET")
        if flag == "3":
            gov = any(k in hay for k in GOV_HINT) or re.search(r"(?<![A-Z])GB(?![A-Z])", hay)
            return pick("TH_GOV_BOND" if gov else "TH_BOND")
        if flag in ("2", "4"):      # Thai bond fund that may hold part abroad (SEC flag 2/4)
            return pick("TH_BOND_PLUS_GLOBAL")
        if flag == "1":
            return pick("GLOBAL_BOND")
        return None, None
    if asset == "MIXED" or cat == "BALANCED":
        return pick("TH_BALANCED") if flag == "3" else (None, None)
    for key, kws in model.get("detect", []):
        if any(kw_in(hay, k) for k in kws):
            return pick(key)
    if flag == "3" and asset in (None, "EQUITY"):
        return pick("THAI_EQUITY")
    return None, None


CORE_PROFILES = {"MSCI_WORLD", "MSCI_ACWI", "SP500", "US_TOTAL"}


def index_category(fund, rules):
    """GLOBAL_US_INDEX keeps only cap-weighted core indices; everything else foreign-index goes to REGIONAL_INDEX."""
    scope = rules.get("scope") or {}
    if "REGIONAL_INDEX" not in scope.get("included_categories", []):
        return "GLOBAL_US_INDEX"
    prof, _ = overlap_profile({**fund, "category": "GLOBAL_US_INDEX"}, rules.get("overlap_model") or {})
    hay = " ".join(str(fund.get(k) or "") for k in ("code", "proj_abbr_name", "name_en", "master_fund_sec", "master_fund")).upper()
    tilted = any(kw_in(hay, k) for k in scope.get("core_index_exclude_keywords", []))
    return "GLOBAL_US_INDEX" if (prof in CORE_PROFILES and not tilted) else "REGIONAL_INDEX"


def vec_overlap(a, b):
    return sum(min(a.get(k, 0.0), b.get(k, 0.0)) for k in set(a) | set(b))


def compute_overlaps(funds, rules):
    model = rules.get("overlap_model") or {}
    vecs = {}
    for f in funds:
        key, vec = overlap_profile(f, model)
        f["overlap_profile"] = key
        vecs[id(f)] = vec
    port = [f for f in funds if f.get("in_portfolio")]
    for f in funds:
        vec = vecs[id(f)]
        mf = norm_code(f.get("master_fund_sec") or f.get("master_fund"))
        best, best_with, twins, compared = 0.0, None, [], 0
        for p in port:
            if p is f or (p.get("uid") and p.get("uid") == f.get("uid")):
                continue
            pmf = norm_code(p.get("master_fund_sec") or p.get("master_fund"))
            if len(mf) >= 5 and mf == pmf:
                twins.append(p["code"])
                ov = 1.0
            elif vec is not None and vecs[id(p)] is not None:
                ov = vec_overlap(vec, vecs[id(p)])
            else:
                continue
            compared += 1
            if ov > best:
                best, best_with = ov, p["code"]
        f["overlap_twins"] = twins or None
        f["overlap_max_pct"] = round(best * 100, 1) if compared else None
        f["overlap_with"] = best_with
        f["overlap_compared"] = compared


# ---------------------------------------------------------------------------
# 12-Gate scoring (v2.8 Apple-to-Apple) — no free PASS: missing data = NO_DATA
# ---------------------------------------------------------------------------
UCITS_COUNTRIES = ("IRELAND", "LUXEMBOURG", "FRANCE", "GERMANY", "NETHERLANDS",
                   "ไอร์แลนด์", "ลักเซมเบิร์ก", "ฝรั่งเศส", "เยอรมนี", "เยอรมัน", "เนเธอร์แลนด์")
US_COUNTRIES = ("UNITED STATES", "USA", "U.S.", "สหรัฐ")


def is_usd_class(fund):
    code = (fund.get("code") or "").upper()
    if re.search(r"(?<![A-Z])USD(?![A-Z])", code):
        return True
    name = f"{fund.get('name_th') or ''} {fund.get('name_en') or ''}".upper()
    return "USD" in code and ("USD" in name or "ดอลลาร์" in name)


UH_CODE_RE = re.compile(r"(?<![A-Z])UH(?![A-Z]{2})|UH(?=$|[-(\s])|UNHEDGE")   # -UH, -UHA, XUH; not UHCRMF
H_CODE_RE = re.compile(r"(?<![A-Z])H(?![A-Z])|(?<![A-Z])HEDGED?(?![A-Z])")


def fx_class_of(f):
    """UNHEDGED / DYNAMIC / HEDGED for funds with foreign exposure; None for Thai-only or unknown.
    The class name wins for unhedged (-UH / UNHEDGE / อันเฮดจ์), then the SEC policy text, then the hedge ratio."""
    code = (f.get("code") or "").upper()
    names = f"{f.get('name_en') or ''} {f.get('name_th') or ''}".upper()
    if str(f.get("invest_country_flag") or "") == "3":
        return None
    if UH_CODE_RE.search(code) or "UNHEDGE" in names or "อันเฮดจ์" in names:
        return "UNHEDGED"
    pol = (f.get("fx_policy_sec") or "").lower()
    if pol:
        if ("ไม่ป้องกัน" in pol or "unhedged" in pol) and "ทั้งหมด" not in pol:
            return "UNHEDGED"
        if re.search(r"ทั้งหมด|ทั้งจำนวน|เต็มจำนวน|fully hedged|full hedge", pol):
            return "HEDGED"
        if re.search(r"ดุลยพินิจ|dynamic|บางส่วน|partial", pol):
            return "DYNAMIC"
    if H_CODE_RE.search(code):
        return "HEDGED"
    hedge = f.get("fx_hedging_pct")
    if hedge is not None and hedge >= 90:
        return "HEDGED"
    if hedge is not None and 10 < hedge < 90:
        return "DYNAMIC"
    return None


def bond_fx_check(fund, rules):
    """Foreign-bond currency check. Returns (status, detail) or None when not a bond fund / Thai-only.
    Structural (HARD_FAIL) only for funds investing abroad (SEC flag 1): USD class, unhedged policy, or a reported
    hedge ratio that is clearly partial. A 'hedge everything' policy passes even if the month-end ratio dips;
    a ratio of exactly 0.0 is treated as 'not reported' unless the policy itself says unhedged."""
    gcfg = rules.get("gates_v2_8", {})
    min_hedge = float(gcfg.get("fx_bond_min_hedge_pct", 90))
    pb = fund.get("peer_bucket")
    asset = fund.get("asset_type")
    is_bond = pb == "BOND" or asset == "BOND" or (asset is None and fund.get("category") == "THAI_GLOBAL_BOND")
    flag = str(fund.get("invest_country_flag") or "")
    if not is_bond or flag == "3":
        return None
    hedge = fund.get("fx_hedging_pct")
    pol = fund.get("fx_policy_sec") or ""
    pol_l = pol.lower()
    pol_un = ("ไม่ป้องกัน" in pol_l or "unhedged" in pol_l) and "ทั้งหมด" not in pol_l
    pol_full = (not pol_un) and bool(re.search(r"ทั้งหมด|ทั้งจำนวน|เต็มจำนวน|fully hedged|full hedge", pol_l))
    usd = is_usd_class(fund)
    foreign = flag == "1"
    tail = f" | {pol}" if pol else ""
    if foreign and usd:
        return "HARD_FAIL", "คลาสสกุลเงิน USD — ผู้ลงทุนรับความเสี่ยงค่าเงิน USD/THB เต็มจำนวน"
    if foreign and pol_un:
        return "HARD_FAIL", f"ตราสารหนี้ต่างประเทศไม่ป้องกันความเสี่ยงค่าเงิน{tail}"
    if pol_full:
        snap = f" (สถิติ SEC ณ สิ้นเดือน {hedge:.0f}%)" if hedge is not None and hedge < min_hedge else ""
        return "PASS", f"นโยบาย hedge ทั้งหมด{snap}{tail}"
    if hedge is not None and hedge >= min_hedge:
        return "PASS", f"hedge {hedge:.0f}% (≥ {min_hedge:.0f}%){tail}"
    if hedge is not None and hedge > 0 and foreign:
        return "HARD_FAIL", f"ตราสารหนี้ต่างประเทศ hedge {hedge:.0f}% < {min_hedge:.0f}%{tail}"
    if hedge is not None and hedge > 0:
        return "CAUTION", f"ลงต่างประเทศบางส่วน hedge {hedge:.0f}% (ไม่ใช่ด่านโครงสร้างสำหรับกองไทย+ต่างประเทศ){tail}"
    return "CAUTION", f"ยังไม่ทราบสัดส่วน hedge ที่ชัดเจน (SEC รายงาน {'0' if hedge == 0 else '-'}){tail}"


def _ov_status(fund, key):
    v = fund.get(key)
    return v if v in VALID_STATUS else None


def score_12_gates(fund: dict, rules: dict) -> dict:
    gcfg = rules["gates_v2_8"]
    cat = fund.get("category") or "UNCLASSIFIED"
    sc = fund.get("share_class") or "OTHER"
    is_e = sc == "E-Class"
    asset = fund.get("asset_type")
    flag = str(fund.get("invest_country_flag") or "")

    ter_key = f"{cat}_E" if (cat == "GLOBAL_US_INDEX" and is_e) else cat
    ter_limit = gcfg["ter_max_pct"].get(ter_key, 0.80)
    dd_limit = gcfg["max_drawdown_5y_pass_pct"].get(cat, -15.0)
    aum_pass = gcfg["aum_thb_million"]["pass_min"]
    aum_watch = gcfg["aum_thb_million"]["watch_min"]
    aum_floor = gcfg["aum_thb_million"]["sec_hard_fail_floor"]

    gates = []

    def add(num, name, status, detail, tag):
        g = {"gate": num, "name": name, "status": status, "detail": detail, "source_tag": tag}
        if num == 10:
            g["scored"] = False   # Portfolio Fit depends on each user's holdings, not on fund quality
        gates.append(g)

    # Gate 1: TER
    T1, N1 = "[Empirical/Law: Morningstar 2026]", "Total Expense Ratio (TER)"
    ter = fund.get("ter_pct")
    ter_est = fund.get("ter_est_pct") if ter is None else None
    if ter is None and ter_est is not None and fund.get("ter_est_kind") == "UPPER_BOUND_E":
        src = fund.get("ter_est_from") or "อื่น"
        if ter_est <= ter_limit:
            add(1, N1, "PASS", f"ไม่เกิน ~{ter_est:.2f}% (ใช้ TER ของคลาส {src} เป็นเพดาน — SEC ยังไม่มี TER ของคลาส E นี้) "
                f"ผ่านเกณฑ์หมวด {ter_limit:.2f}%", T1)
        else:
            add(1, N1, "NO_DATA", f"SEC ยังไม่มี TER ของคลาส E นี้ — คลาส {src} อยู่ที่ {ter_est:.2f}% (ใช้เป็นเพดานในคะแนน) "
                f"แต่คลาส E มักถูกกว่าคลาสทั่วไปมาก — รอข้อมูล Fact Sheet (เกณฑ์หมวด {ter_limit:.2f}%)", T1)
    elif ter is None and ter_est is not None:
        add(1, N1, "PASS" if ter_est <= ter_limit else "CAUTION",
            f"~{ter_est:.2f}% (ประมาณการจากคลาส {fund.get('ter_est_from') or 'อื่น'} ในกองเดียวกัน — SEC ไม่มี TER ของคลาสนี้) "
            f"เกณฑ์หมวด {ter_limit:.2f}%", T1)
    elif ter is None:
        add(1, N1, "NO_DATA", ("SEC ยังไม่มีตารางค่าธรรมเนียมของคลาสนี้ (ส่งค่า TER มาเป็น 0) — รอข้อมูล Fact Sheet"
                               if fund.get("ter_reported_zero") else
                               "ยังไม่มีข้อมูล TER (SEC factsheet fees) — รอข้อมูล Fact Sheet"), T1)
    elif ter <= ter_limit:
        add(1, N1, "PASS", f"{ter:.2f}% <= เกณฑ์ {ter_limit:.2f}%", T1)
    else:
        add(1, N1, "CAUTION", f"{ter:.2f}% สูงกว่าเกณฑ์หมวด {ter_limit:.2f}% (หักในคะแนนต้นทุนรวม ไม่ตกทันที)", T1)

    # Gate 2: Front-end fee
    T2, N2 = "[Thai Market Heuristic]", "Front-End & Brokerage Fee"
    fe = fund.get("frontend_fee_pct")
    if fe is None:
        add(2, N2, "NO_DATA", "ยังไม่มีข้อมูลค่าธรรมเนียมขาย — ตรวจใน Fact Sheet", T2)
    elif fe <= 0.10:
        add(2, N2, "PASS", f"Front-end {fe:.2f}% (ประหยัดต้นทุน DCA)", T2)
    else:
        yrs = float((rules.get("quality_score_v4") or {}).get("holding_horizon_years", 5))
        add(2, N2, "CAUTION", f"Front-end {fe:.2f}% ≈ {fe / yrs:.2f}%/ปี เมื่อถือ {yrs:.0f} ปี (หักในคะแนนต้นทุนรวม)", T2)

    # Gate 3: Share class / dividend policy
    T3, N3 = "[Empirical/Law: Thai Tax Code]", "Share Class (Accumulation / Tax)"
    div = (fund.get("dividend_policy") or "").upper()
    if div == "Y":
        add(3, N3, "HARD_FAIL", "นโยบายจ่ายปันผล (ข้อมูล SEC) — หักภาษี ณ ที่จ่าย 10%", T3)
    elif div == "N":
        add(3, N3, "PASS", f"ไม่จ่ายปันผล (ข้อมูล SEC) | คลาส {sc}", T3)
    elif sc in ("E-Class", "A-Class", "RMF", "ThaiESG", "ThaiESGX"):
        add(3, N3, "PASS", f"คลาส {sc} (อนุมานจากชื่อคลาส) ไม่หักภาษีปันผล 10%", T3)
    elif sc == "D-Class":
        add(3, N3, "HARD_FAIL", "ชนิดจ่ายปันผล (-D) เสียภาษีหัก ณ ที่จ่าย 10%", T3)
    elif sc == "R-Class":
        add(3, N3, "CAUTION", "ชนิดขายคืนอัตโนมัติ (ไม่ใช่สะสมมูลค่า)", T3)
    else:
        add(3, N3, "CAUTION", f"คลาส {sc} ตรวจสอบนโยบายจ่ายปันผล", T3)

    # Gate 4: AUM floor
    T4L, T4H, N4 = "[Empirical/Law: SEC TN. 11/2564]", "[Thai Market Heuristic]", "AUM & Liquidity Floor"
    aum = fund.get("aum_thb_m")
    if aum is None:
        add(4, N4, "NO_DATA", "ยังไม่มีขนาดกองทุน (SEC daily NAV)", T4L)
    elif aum >= aum_pass:
        add(4, N4, "PASS", f"{aum:,.0f} ลบ. (>= {aum_pass} ลบ.)", T4H)
    elif aum >= aum_watch:
        add(4, N4, "CAUTION", f"{aum:,.0f} ลบ. (เฝ้าระวัง {aum_watch}-{aum_pass} ลบ.)", T4H)
    elif aum >= aum_floor:
        add(4, N4, "CAUTION", f"{aum:,.0f} ลบ. ต่ำกว่าเกณฑ์ {aum_watch} ลบ.", T4H)
    else:
        add(4, N4, "HARD_FAIL", f"{aum:,.0f} ลบ. ต่ำกว่าเกณฑ์เลิกกอง ก.ล.ต. {aum_floor} ลบ.", T4L)

    # Gate 5: Domicile / WHT
    T5, N5 = "[Empirical/Law: US 30% vs UCITS 15%]", "Domicile & WHT Efficiency"
    ov = _ov_status(fund, "domicile_status")
    country = (fund.get("master_fund_country") or "").strip()
    cu = country.upper()
    if ov:
        detail = fund.get("domicile_note") or "ผลตรวจกรอกเอง (manual_overrides.json)"
        if country and country not in detail:
            detail += f" | SEC: master fund จดทะเบียนที่ {country}"
        add(5, N5, ov, detail, T5)
    elif cat == "THAI_ESG_ESGX" or flag == "3":
        add(5, N5, "PASS", "ลงทุนในไทยเป็นหลัก ไม่มีภาษีหัก ณ ที่จ่ายต่างประเทศ (ข้อมูล SEC)", T5)
    elif asset == "BOND" or cat in ("THAI_GLOBAL_BOND", "GOLD_SATELLITE") or fund.get("peer_bucket") in ("BOND", "GOLD"):
        add(5, N5, "NA", "ไม่เกี่ยวกับกองนี้ (ภาษีหักปันผลหุ้นต่างประเทศใช้กับกองหุ้น)", T5)
    elif country and any(k in cu or k in country for k in UCITS_COUNTRIES):
        add(5, N5, "PASS", f"Master fund จดทะเบียนที่ {country} (UCITS: WHT ปันผลหุ้น US 15%)", T5)
    elif country and any(k in cu or k in country for k in US_COUNTRIES):
        add(5, N5, "CAUTION", f"Master fund จดทะเบียนที่ {country} (US-domiciled: WHT ปันผล 30%)", T5)
    elif country:
        add(5, N5, "CAUTION", f"Master fund จดทะเบียนที่ {country} — ตรวจโครงสร้างภาษี", T5)
    else:
        add(5, N5, "NO_DATA", "ยังไม่มีข้อมูลประเทศของ Master Fund", T5)

    # Gate 6: FX hedging
    T6, N6 = "[Empirical/Law: Vanguard 2025]", "FX Hedging Policy"
    ov = _ov_status(fund, "fx_status")
    hedge = fund.get("fx_hedging_pct")
    pol = fund.get("fx_policy_sec")
    hedge_txt = f" | FX Hedging {hedge:.2f}%" if hedge is not None else ""
    min_hedge = gcfg.get("fx_bond_min_hedge_pct", 90)
    if ov:
        detail = fund.get("fx_policy") or "ผลตรวจกรอกเอง"
        if pol and pol not in detail:
            detail += f" | SEC: {pol}"
        if hedge_txt and "FX HEDGING" not in detail.upper():
            detail += hedge_txt
        add(6, N6, ov, detail, T6)
    elif flag == "3":
        add(6, N6, "PASS", "ไม่มีความเสี่ยงอัตราแลกเปลี่ยน (ลงทุนในไทย — ข้อมูล SEC)", T6)
    elif hedge is None and not pol:
        add(6, N6, "NO_DATA", "ยังไม่มีข้อมูลนโยบายค่าเงิน / สัดส่วน hedge", T6)
    elif bond_fx_check(fund, rules):
        st6, d6 = bond_fx_check(fund, rules)
        add(6, N6, st6, d6, T6)
    elif asset == "EQUITY" or cat == "GLOBAL_US_INDEX":
        add(6, N6, "PASS", f"มีนโยบายชัดเจน: {pol or '-'}{hedge_txt}", T6)
    else:
        status = "PASS" if (hedge is not None and hedge >= 50) else "CAUTION"
        add(6, N6, status, f"{pol or 'ตรวจนโยบายค่าเงิน'}{hedge_txt}", T6)

    # Gate 7: Tracking Difference
    T7, N7 = "[Empirical/Law: SPIVA 2026]", "Tracking Difference vs TRI"
    ov = _ov_status(fund, "td_status")
    td = fund.get("td_pct")
    te = fund.get("tracking_error_pct")
    if ov:
        add(7, N7, ov, fund.get("td_note") or "ผลตรวจกรอกเอง", T7)
    elif td is not None:
        per = fund.get("td_period") or ""
        if td >= gcfg.get("td_pass_min_pct", -1.0):
            add(7, N7, "PASS", f"TD {td:+.2f}%/ปี ({per}, กองทุน − ดัชนีชี้วัด)", T7)
        elif td >= gcfg.get("td_caution_min_pct", -2.5):
            add(7, N7, "CAUTION", f"TD {td:+.2f}%/ปี ({per}) ต่ำกว่าดัชนีชี้วัด", T7)
        else:
            add(7, N7, "CAUTION", f"TD {td:+.2f}%/ปี ({per}) ต่ำกว่าดัชนีชี้วัดมาก", T7)
    elif te is not None and cat == "GLOBAL_US_INDEX":
        lim = gcfg.get("tracking_error_pass_max_pct", 2.0)
        status = "PASS" if te <= lim else "CAUTION"
        add(7, N7, status, f"Tracking Error {te:.2f}% (เกณฑ์ <= {lim:.1f}%) — SEC ไม่มี TD ใช้ TE แทน", T7)
    else:
        add(7, N7, "NO_DATA", "ยังไม่มีผลตอบแทนเทียบดัชนีชี้วัด", T7)

    # Gate 8: AIMC quartile / peer
    T8, N8 = "[Thai Market Heuristic]", "AIMC Quartile Consistency"
    ov = _ov_status(fund, "aimc_status")
    pct = fund.get("peer_percentile")
    peer = fund.get("peer_diff_pct")
    if ov:
        add(8, N8, ov, fund.get("aimc_note") or "ผลตรวจกรอกเอง", T8)
    elif pct is not None:
        per = fund.get("peer_percentile_period") or ""
        status = "PASS" if pct <= 50 else "CAUTION"
        add(8, N8, status, f"Percentile {pct:.0f} ในกลุ่ม ({per}) — Q1–Q2 = <= 50", T8)
    elif peer is not None:
        per = fund.get("peer_period") or ""
        status = "PASS" if peer >= 0 else "CAUTION"
        add(8, N8, status, f"ผลตอบแทน {'สูง' if peer >= 0 else 'ต่ำ'}กว่าค่าเฉลี่ยกลุ่ม {peer:+.2f}% ({per}) — proxy ของ Quartile", T8)
    else:
        add(8, N8, "NO_DATA", "ยังไม่มีข้อมูลเทียบกลุ่ม AIMC", T8)

    # Gate 9: max drawdown vs funds tracking the same index (peer median from compute_mdd_peers)
    T9, N9 = "[Apple-to-Apple: same index peers]", "5Y Max Drawdown vs Peers"
    dd = fund.get("max_dd_5y_pct")
    med, n_peers, grp = fund.get("mdd_peer_median"), fund.get("mdd_peer_n") or 0, fund.get("mdd_peer_group") or ""
    qv4 = rules.get("quality_score_v4") or {}
    anomaly = float(qv4.get("mdd_anomaly_pct", -70.0))
    min_n = int(qv4.get("mdd_min_peer_n", 5))
    if dd is None:
        add(9, N9, "NO_DATA", "ยังไม่มีข้อมูล Drawdown", T9)
    elif fund.get("mdd_anomaly"):
        add(9, N9, "NO_DATA", f"ค่า {dd:.1f}% ผิดปกติสำหรับกองดัชนี (ห่างจากค่ากลางกองดัชนีเดียวกันมาก) — ไม่นำมาตัดสิน รอตรวจข้อมูล", T9)
    elif fund.get("mdd_short_history"):
        add(9, N9, "PASS" if dd >= dd_limit else "CAUTION",
            f"{dd:.1f}% — กองอายุยังไม่ถึง {qv4.get('mdd_min_history_years', 3)} ปี ไม่เทียบกับกองรุ่นพี่ (เทียบเพดานหมวด {dd_limit:.0f}%)", T9)
    elif med is not None and n_peers >= min_n:
        diff = dd - med
        add(9, N9, "PASS" if diff >= -5.0 else "CAUTION",
            f"{dd:.1f}% vs ค่ากลาง{grp} {med:.1f}% (n={n_peers}) → {diff:+.1f} จุด", T9)
    else:
        add(9, N9, "PASS" if dd >= dd_limit else "CAUTION",
            f"{dd:.1f}% (กลุ่มเทียบมีไม่ถึง {min_n} กอง ใช้เพดานหมวด {dd_limit:.0f}%)", T9)

    # Gate 10: Look-through overlap
    T10, N10 = "[Index-level estimate · ไม่นับคะแนน]", "Look-Through Overlap (Portfolio Fit)"
    ov = _ov_status(fund, "overlap_status")
    twins = fund.get("overlap_twins") or []
    mx = fund.get("overlap_max_pct")
    with_ = fund.get("overlap_with")
    prof = fund.get("overlap_profile") or "?"
    thr = float((rules.get("overlap_model") or {}).get("caution_min_pct", 80))
    in_port = bool(fund.get("in_portfolio"))
    if ov:
        add(10, N10, ov, fund.get("overlap_note") or "ผลตรวจกรอกเอง", "[Thai Market Heuristic]")
    elif twins:
        msg = ("ถือคู่กันในพอร์ต = ซ้ำซ้อน" if in_port else "ใช้แทนกันได้ แต่ไม่ควรถือเพิ่ม")
        add(10, N10, "CAUTION", f"Master fund เดียวกับ {', '.join(twins)} ในพอร์ต (ซ้อน 100% — {msg})", T10)
    elif mx is None:
        why = ("ระบุดัชนี/ภูมิภาคของกองนี้ไม่ได้" if fund.get("overlap_profile") is None
               else "ไม่มีกองในพอร์ตที่เทียบได้")
        add(10, N10, "NO_DATA", f"{why} — กรอก overlap_status หรือ overlap_index เองใน manual_overrides.json", T10)
    elif mx >= thr:
        msg = ("ถือคู่กันเพิ่มความกระจุกตัว" if in_port else "ใช้แทนกันได้ แต่ไม่ควรถือเพิ่ม")
        add(10, N10, "CAUTION", f"ซ้อนกับ {with_} ~{mx:.0f}% (เกณฑ์ ≥ {thr:.0f}%, ดัชนี {prof}) — {msg}", T10)
    elif mx > 0:
        add(10, N10, "PASS", f"ซ้อนสูงสุด ~{mx:.0f}% กับ {with_} (ต่ำกว่าเกณฑ์ {thr:.0f}%, ดัชนี {prof})", T10)
    else:
        add(10, N10, "PASS", f"ไม่ซ้อนกับกองในพอร์ต (ต่างสินทรัพย์/ภูมิภาค, ดัชนี {prof})", T10)

    # Gate 11: Operational integrity
    T11, N11 = "[Empirical/Law: SEC Rules]", "Operational Integrity"
    ov = _ov_status(fund, "ops_status")
    fstat = fund.get("fund_status")
    term = (fund.get("proj_term_flag") or "").upper()
    retail = fund.get("proj_retail_type")
    if ov:
        add(11, N11, ov, fund.get("ops_note") or "ผลตรวจกรอกเอง", T11)
    elif fstat in ("Canceled", "Liquidated"):
        add(11, N11, "HARD_FAIL", f"สถานะกองทุน {fstat} (ข้อมูล SEC)", T11)
    elif term == "Y":
        add(11, N11, "HARD_FAIL", "กองทุนกำหนดอายุโครงการ (Term Fund)", T11)
    elif fstat == "Registered" and term == "N" and (retail in (None, "", "R")):
        add(11, N11, "PASS", "SEC: จดทะเบียนปกติ, ไม่กำหนดอายุโครงการ, ขายผู้ลงทุนทั่วไป", T11)
    else:
        add(11, N11, "NO_DATA", "ยังไม่มีข้อมูลสถานะโครงการจาก SEC", T11)

    # Gate 12: E-Class cap (info only)
    cap_note = fund.get("e_class_cap_note")
    if not cap_note and is_e:
        cap_val = gcfg["e_class_caps_thb"].get(fund.get("amc", ""))
        cap_note = (f"Info Badge (ไม่หักคะแนน): เพดาน E-Class บลจ.{fund.get('amc')} รวม {cap_val:,} บาท"
                    if cap_val else "Info Badge (ไม่หักคะแนน): ตรวจสอบเพดานวงเงิน E-Class ของ บลจ.")
    add(12, "E-Class Cap / Special Conditions", "INFO", cap_note or "ไม่มีเพดานวงเงินพิเศษ", "[AMC Prospectus Rule]")

    scored = [g for g in gates if g["status"] not in ("INFO", "NA") and g.get("scored", True)]
    passed = sum(1 for g in scored if g["status"] == "PASS")
    caution = sum(1 for g in scored if g["status"] == "CAUTION")
    nodata = sum(1 for g in scored if g["status"] == "NO_DATA")
    failed = sum(1 for g in scored if g["status"] == "HARD_FAIL")
    if failed > 0:
        verdict = "HARD_FAIL"
    elif passed >= gcfg.get("verdict_pass_min_gates", 9) and (caution + nodata) <= gcfg.get("verdict_pass_max_caution_or_nodata", 2):
        verdict = "PASS"
    else:
        verdict = "CAUTION"

    fund.update({
        "score_passed": passed, "score_total": len(scored), "score_caution": caution,
        "score_nodata": nodata, "score_fail": failed, "verdict": verdict, "gates": gates,
    })
    return fund


# ---------------------------------------------------------------------------
# v4.0 Quality Score (40/25/15/10/10) + Structural Eligibility Separation
# ---------------------------------------------------------------------------
DEFAULT_QUALITY_V4 = {
    "weights": {"cost": 40, "td": 25, "mdd": 15, "peer_ret": 10, "aum": 10},
    "holding_horizon_years": 5,
    "wht_drag_pct": {"domestic_or_non_equity": 0.0, "ucits": 0.22, "us": 0.45, "other_foreign": 0.30},
    "cost_anchors_pct": {
        "EQUITY": [0.15, 1.50],
        "BOND": [0.15, 1.20],
        "BALANCED": [0.30, 1.80],
        "GOLD": [0.25, 1.50],
    },
    "td_anchors_pct": [0.0, -2.5],
    "mdd_min_peer_n": 5,
    "mdd_fallback_anchors_pct": {
        "EQUITY": [-10.0, -40.0],
        "BOND": [-1.0, -15.0],
        "BALANCED": [-8.0, -25.0],
        "GOLD": [-12.0, -35.0],
    },
    "peer_diff_span_pct": {"BOND": 2.0, "EQUITY": 4.0, "BALANCED": 4.0, "GOLD": 4.0},
    "aum_thb_million_scale": {"floor": 50.0, "cap": 1000.0},
    "young_fund_zero_ter_days": 365,
    "min_confidence_pct": 60,
    # v4.2.0: same-FX peer re-basing (see compute_fx_peer_offsets)
    "fx_peer_classes": ["UNHEDGED"],
    "fx_peer_min_projects": 3,
    "fx_peer_min_offset_pct": 1.0,
    # v4.4.2: only AIMC peer return is re-based on same-FX peers. SEC benchmarks of -UH funds are already in baht, so a
    # TD gap between FX groups is hedging cost / outliers (e.g. NASDAQ100 1y: DYNAMIC hedging + KFNDQRMF -8.7%), not luck.
    "fx_peer_metrics": ["peer_ret"],
    # v4.3.0
    "td_positive_tolerance_pct": 1.5,     # an index fund's TD above +1.5%/yr = benchmark / FX mismatch, not skill
                                          # v4.4.2: index-like and gold funds only — an active fund above its benchmark earned it
    "missing_dimension_score": 50.0,      # NO_DATA dimensions count as neutral instead of being dropped
    "include_master_fund_ter": True,
}


def _fund_haystack(fund: dict) -> str:
    return " ".join(
        str(fund.get(k) or "")
        for k in ("code", "proj_abbr_name", "name_en", "name_th", "master_fund", "master_fund_sec")
    ).upper()


def compute_peer_bucket(fund: dict, rules: dict) -> str:
    """Map category/asset_type to underlying asset peer bucket (EQUITY/BOND/BALANCED/GOLD)."""
    cat = fund.get("category")
    asset = fund.get("asset_type")
    if cat == "GOLD_SATELLITE":
        return "GOLD"
    if asset != "EQUITY" and is_gold_commodity_text(_fund_haystack(fund), rules):
        return "GOLD"
    if asset == "MIXED" or cat == "BALANCED":
        return "BALANCED"
    if asset == "BOND" or cat == "THAI_GLOBAL_BOND":
        return "BOND"
    return "EQUITY"


def evaluate_eligibility(fund: dict, rules: dict) -> dict:
    """Separate structural HARD_FAIL filters from the 0-100 Quality Score."""
    gcfg = rules.get("gates_v2_8", {})
    aum_floor = float(gcfg.get("aum_thb_million", {}).get("sec_hard_fail_floor", 50))
    min_hedge = float(gcfg.get("fx_bond_min_hedge_pct", 90))

    reasons = []
    aum = fund.get("aum_thb_m")
    if aum is not None and aum < aum_floor:
        reasons.append(f"AUM {aum:,.1f} ลบ. ต่ำกว่าเกณฑ์เลิกกอง ก.ล.ต. ({aum_floor:.0f} ลบ.)")

    div = (fund.get("dividend_policy") or "").upper()
    sc = fund.get("share_class")
    if div == "Y" or sc == "D-Class":
        reasons.append("นโยบายจ่ายเงินปันผล (หักภาษี ณ ที่จ่าย 10%)")

    fstat = fund.get("fund_status")
    term = (fund.get("proj_term_flag") or "").upper()
    retail = fund.get("proj_retail_type")
    if fstat in ("Canceled", "Liquidated"):
        reasons.append(f"สถานะโครงการ {fstat}")
    if term == "Y":
        reasons.append("กองทุนกำหนดอายุโครงการ (Term Fund)")
    if retail not in (None, "", "R"):
        reasons.append(f"ไม่ใช่กองทุนผู้ลงทุนทั่วไป (retail_type={retail})")

    fx = bond_fx_check(fund, rules)
    if fx and fx[0] == "HARD_FAIL" and _ov_status(fund, "fx_status") is None:
        reasons.append(f"ค่าเงิน: {fx[1]}")

    fund["eligibility"] = "HARD_FAIL" if reasons else "ELIGIBLE"
    fund["hard_fail_reasons"] = reasons
    return fund


def _lin_score(val, best: float, worst: float):
    if val is None:
        return None
    if best == worst:
        return 100.0
    s = (val - worst) / (best - worst)
    return round(max(0.0, min(1.0, s)) * 100.0, 2)


def _is_young_fund(regis_date_str, today: datetime.date, max_days: int) -> bool:
    if not regis_date_str:
        return False
    try:
        reg = datetime.date.fromisoformat(str(regis_date_str)[:10])
    except ValueError:
        return False
    return (today - reg).days < max_days


def estimate_wht_drag(fund: dict, peer_bucket: str, wht_cfg: dict) -> float:
    """Estimate annual dividend WHT drag (%) by asset bucket and master fund domicile."""
    dom_0 = float(wht_cfg.get("domestic_or_non_equity", 0.0))
    if (
        peer_bucket in ("BOND", "GOLD")
        or str(fund.get("invest_country_flag") or "") == "3"
        or fund.get("category") == "THAI_ESG_ESGX"
    ):
        return dom_0
    country = (fund.get("master_fund_country") or "").strip()
    cu = country.upper()
    if any(k in cu or k in country for k in UCITS_COUNTRIES):
        return float(wht_cfg.get("ucits", 0.22))
    if any(k in cu or k in country for k in US_COUNTRIES):
        return float(wht_cfg.get("us", 0.45))
    other = float(wht_cfg.get("other_foreign", 0.30))
    flag = str(fund.get("invest_country_flag") or "")
    if country or flag == "1":
        return other            # unknown domicile of a foreign equity fund is not "tax free"
    if flag in ("2", "4"):
        return round(other / 2, 4)
    return dom_0


EQUITY_PROFILES = {"SP500", "NASDAQ100", "US_TOTAL", "MSCI_WORLD", "MSCI_ACWI", "ACWI_EX_US", "MSCI_EM", "CHINA", "INDIA", "JAPAN",
                   "EUROPE", "VIETNAM", "THAI_EQUITY", "GOLD"}


def mdd_peer_key(f):
    """Apple-to-apple drawdown group: equity = same index; bonds/mixed = same profile + SEC risk level."""
    prof = f.get("overlap_profile")
    if prof in EQUITY_PROFILES:
        return f"ดัชนี {prof}"
    rl = f" ความเสี่ยง {f.get('risk_level')}" if f.get("risk_level") else ""
    if prof:
        return f"กลุ่ม {prof}{rl}"
    return f"กลุ่ม {f.get('peer_bucket') or '-'}/{f.get('category') or '-'}{rl}"


def history_years(f, today):
    rd = f.get("regis_date") or f.get("inception_date")
    try:
        d0 = datetime.date.fromisoformat(str(rd)[:10])
    except (TypeError, ValueError):
        return None
    return (today - d0).days / 365.25


E_TYPE_CODE_RE = re.compile(r"(\(E\)|-E|\(THAIESGE\))$")


def is_e_type_class(f) -> bool:
    """E-Class and E-type classes filed under another class (SCBRM...(E) = RMF, SCBTB(ThaiESGE) = ThaiESG)."""
    return f.get("share_class") == "E-Class" or bool(E_TYPE_CODE_RE.search(str(f.get("code") or "").strip().upper()))


def apply_ter_estimates(funds):
    """TER missing for a class -> use sibling classes of the same project.

    Normal classes: highest sibling TER (conservative; leave-one-out on real data: median error 0).
    E-type classes: a non-E sibling is NOT an estimate — on real data every E class with its own TER
    was at or below its cheapest sibling (median ~0.2x, 21/21 cases), so the highest sibling overstated
    E costs by ~0.4pp. Use another E-type sibling if there is one; otherwise the cheapest non-E sibling,
    flagged as an upper bound (ter_est_kind = UPPER_BOUND_E) so scores/labels can say "at most".
    Sources: siblings recorded at enrichment (ter_sibling_pct) + sibling classes present in the universe."""
    by_proj = {}
    for f in funds:
        if f.get("ter_pct") is not None and f.get("proj_id"):
            by_proj.setdefault(f["proj_id"], []).append((f["ter_pct"], f.get("code"), is_e_type_class(f)))
    for f in funds:
        f.pop("ter_est_pct", None)
        f.pop("ter_est_from", None)
        f.pop("ter_est_kind", None)
        if f.get("ter_pct") is not None:
            continue
        sibs = [(t, c, e) for t, c, e in by_proj.get(f.get("proj_id"), []) if t and t > 0 and c != f.get("code")]
        if is_e_type_class(f):
            e_sibs = [(t, c) for t, c, e in sibs if e]
            if e_sibs:
                t, c = max(e_sibs, key=lambda x: x[0])
                f["ter_est_pct"], f["ter_est_from"], f["ter_est_kind"] = round(float(t), 4), c, "SIBLING"
                continue
            bound = [(t, c) for t, c, e in sibs if not e]
            if not bound and f.get("ter_sibling_pct"):
                bound = [(f["ter_sibling_pct"], f.get("ter_sibling_from"))]
            if bound:
                t, c = min(bound, key=lambda x: x[0])
                f["ter_est_pct"], f["ter_est_from"], f["ter_est_kind"] = round(float(t), 4), c, "UPPER_BOUND_E"
            continue
        cands = [(t, c) for t, c, e in sibs]
        if f.get("ter_sibling_pct"):
            cands.append((f["ter_sibling_pct"], f.get("ter_sibling_from")))
        if cands:
            t, c = max(cands, key=lambda x: x[0])
            f["ter_est_pct"], f["ter_est_from"], f["ter_est_kind"] = round(float(t), 4), c, "SIBLING"


def is_index_like(f):
    """Index funds are expected to track their peers closely (thematic / active funds are not)."""
    return f.get("category") in ("GLOBAL_US_INDEX", "REGIONAL_INDEX") or (f.get("management_style") or "").upper() in ("PN", "PM")


def compute_mdd_peers(funds, rules, today=None):
    """Median 5Y-MDD per peer group, using only funds with >= N years of history (young funds saw no full drawdown).

    A drawdown below mdd_anomaly_pct is treated as a data error ONLY for an index-like fund that sits more than
    mdd_anomaly_gap_pts below its peer median (e.g. a Japan index fund at -85% when Japan peers are ~-24%).
    Thematic / active funds that really fell 75-80% keep their real MDD — they must not escape the penalty."""
    import statistics
    today = today or today_ict()
    q = rules.get("quality_score_v4") or {}
    min_yrs = float(q.get("mdd_min_history_years", 3))
    anomaly = float(q.get("mdd_anomaly_pct", -70.0))
    gap = float(q.get("mdd_anomaly_gap_pts", 40.0))
    groups, deep = {}, []
    for f in funds:
        yrs = history_years(f, today)
        f["mdd_short_history"] = yrs is not None and yrs < min_yrs
        f["mdd_anomaly"] = False
        dd = f.get("max_dd_5y_pct")
        f["mdd_peer_group"] = mdd_peer_key(f)
        if dd is None or f["mdd_short_history"]:
            continue
        if dd > anomaly:
            groups.setdefault(f["mdd_peer_group"], []).append(dd)
        else:
            deep.append(f)
    for f in deep:      # second pass: judge very deep drawdowns against the provisional peer median
        vals = groups.get(f["mdd_peer_group"], [])
        med = statistics.median(vals) if vals else None
        if is_index_like(f) and (med is None or f["max_dd_5y_pct"] < med - gap):
            f["mdd_anomaly"] = True
        else:
            groups.setdefault(f["mdd_peer_group"], []).append(f["max_dd_5y_pct"])
    for f in funds:
        vals = sorted(groups.get(f["mdd_peer_group"], []))
        f["mdd_peer_n"] = len(vals)
        f["mdd_peer_median"] = round(statistics.median(vals), 2) if vals else None
        f["_mdd_peer_vals"] = vals


FX_PEER_METRICS = {"td": ("td_pct", "td_period"), "peer_ret": ("peer_diff_pct", "peer_period")}
FX_LABEL_TH = {"UNHEDGED": "ไม่ hedge", "DYNAMIC": "hedge ตามดุลยพินิจ", "HEDGED": "hedge"}


def compute_fx_peer_offsets(funds, classes=("UNHEDGED",), min_projects=3, min_offset=1.0, metrics=("td", "peer_ret")):
    """v4.2.0 Apple-to-Apple FX re-basing for TD and peer return.

    An unhedged feeder's TD / return-vs-AIMC-average carries the baht's move over the same window, so judging it on
    the same absolute scale as hedged funds mixes up currency luck with fund quality. For each index-like fund the
    comparison set is (index profile, period); within it the median of the UNHEDGED group is compared with the median
    of the whole set (one value per project, so a project with many classes counts once). When both the UNHEDGED
    group and the rest have >= min_projects projects, the gap is treated as the common FX effect and removed:
        adjusted = raw - (median_same_fx - median_all)
    The adjusted value is scored on the unchanged anchors, so a fund that sits at the middle of its own FX group
    lands where the middle of the whole index group lands. Fewer peers -> no change (absolute scale as before).
    A gap smaller than min_offset (%/yr) is left alone: baht moves shift returns by several %/yr, while gaps of a
    fraction of a percent are real differences in tracking / hedging friction (e.g. unhedged funds pay no hedging
    cost), which the score should keep.
    Only the classes in `classes` are adjusted (UNHEDGED: the one group with a uniform 100% FX exposure; DYNAMIC
    hedge ratios differ fund by fund, so their group median is not a clean FX estimate).
    v4.4.2: `metrics` picks the dimensions; the Quality Score passes config fx_peer_metrics (= peer_ret only).
    Returns {(metric, profile, period, fx_class): info}."""
    import statistics
    out = {}
    for metric, (vkey, pkey) in FX_PEER_METRICS.items():
        if metric not in metrics:
            continue
        sets = {}
        for f in funds:
            fx = f.get("fx_class")
            prof = f.get("overlap_profile")
            val, per = f.get(vkey), f.get(pkey)
            if val is None or not per or not prof or fx not in FX_LABEL_TH or not is_index_like(f):
                continue
            pid = f.get("proj_id") or f.get("uid") or f.get("code")
            sets.setdefault((prof, per), {}).setdefault(fx, {}).setdefault(pid, []).append(float(val))
        for (prof, per), by_fx in sets.items():
            meds = {fx: [statistics.median(v) for v in projs.values()] for fx, projs in by_fx.items()}
            everyone = [m for ms in meds.values() for m in ms]
            for fx in classes:
                same = meds.get(fx) or []
                n_rest = len(everyone) - len(same)
                if len(same) < min_projects or n_rest < min_projects:
                    continue
                # v4.3.0: reference = the other FX classes only (HEDGED + DYNAMIC). With UNHEDGED inside the reference
                # a crowded UNHEDGED group pulled the reference towards itself and the offset vanished.
                rest = [m for k, ms in meds.items() if k != fx for m in ms]
                med_same, med_ref = statistics.median(same), statistics.median(rest)
                if abs(med_same - med_ref) < min_offset:
                    continue
                out[(metric, prof, per, fx)] = {
                    "group": f"{prof} · {FX_LABEL_TH[fx]} · {per}",
                    "n": len(same), "ref_n": len(rest),
                    "median": round(med_same, 2), "ref_median": round(med_ref, 2),
                    "offset": round(med_same - med_ref, 2),
                }
    return out


def _fx_peer_entry(f, metric, raw, offsets):
    """(adjusted value, info) when this fund's raw value is re-based on its same-FX peers, else (raw, None)."""
    vkey, pkey = FX_PEER_METRICS[metric]
    if raw is None or not is_index_like(f):
        return raw, None
    info = offsets.get((metric, f.get("overlap_profile"), f.get(pkey), f.get("fx_class")))
    if not info:
        return raw, None
    return round(float(raw) - info["offset"], 2), info


def master_fund_ter(fund, table):
    """v4.3.0: (ter_pct, ticker) of the fund's master ETF from config master_fund_ter_pct, else (None, None).
    SEC's ter_pct of a Thai feeder covers the Thai fund only (e.g. SCBWORLD(E) 0.10% + URTH 0.24%)."""
    hay = " " + " ".join(str(fund.get(k) or "") for k in ("master_fund_sec", "master_fund")).upper() + " "
    if not hay.strip():
        return None, None
    hay = re.sub(r"[®™\xa0]", " ", hay)
    hay = re.sub(r"\s+", " ", hay)
    for row in table or []:
        if any(kw_in(hay, k) for k in row.get("match", [])) and not any(kw_in(hay, k) for k in row.get("not", [])):
            return float(row["ter"]), row.get("ticker")
    return None, None


def td_penalises_positive(f):
    """v4.4.2: the +tolerance penalty is for funds that are meant to track (index-like, gold feeders)."""
    return is_index_like(f) or f.get("category") == "GOLD_SATELLITE"


def score_td(td, best, worst, tolerance):
    """v4.3.0: TD up to `best` .. `worst` scored linearly; positive TD is fine up to +tolerance, beyond it the score
    falls at the same slope as on the negative side (a +8% 'TD' means the benchmark or currency basis is off).
    v4.4.2: tolerance=None (active funds) -> plain linear score, capped at 100."""
    if td is None:
        return None
    if tolerance is not None and td > tolerance:
        return _lin_score(best - (td - tolerance), best, worst)
    return _lin_score(td, best, worst)


def compute_quality_scores(funds: list, rules: dict, today: datetime.date = None):
    """Compute 0-100 Quality Score (40/25/15/10/10). v4.3.0: missing dimensions count as a neutral score."""
    today = today or today_ict()
    qcfg = rules.get("quality_score_v4") or {}
    weights = qcfg.get("weights") or DEFAULT_QUALITY_V4["weights"]
    horizon = float(qcfg.get("holding_horizon_years", DEFAULT_QUALITY_V4["holding_horizon_years"]))
    wht_cfg = qcfg.get("wht_drag_pct") or DEFAULT_QUALITY_V4["wht_drag_pct"]
    cost_anchors = qcfg.get("cost_anchors_pct") or DEFAULT_QUALITY_V4["cost_anchors_pct"]
    td_best, td_worst = qcfg.get("td_anchors_pct") or DEFAULT_QUALITY_V4["td_anchors_pct"]
    min_peer_n = int(qcfg.get("mdd_min_peer_n", DEFAULT_QUALITY_V4["mdd_min_peer_n"]))
    mdd_fb = qcfg.get("mdd_fallback_anchors_pct") or DEFAULT_QUALITY_V4["mdd_fallback_anchors_pct"]
    peer_spans = qcfg.get("peer_diff_span_pct") or DEFAULT_QUALITY_V4["peer_diff_span_pct"]
    aum_cfg = qcfg.get("aum_thb_million_scale") or DEFAULT_QUALITY_V4["aum_thb_million_scale"]
    aum_floor = float(aum_cfg.get("floor", 50.0))
    aum_cap = float(aum_cfg.get("cap", 1000.0))
    young_days = int(qcfg.get("young_fund_zero_ter_days", 365))
    e_caps = (rules.get("gates_v2_8") or {}).get("e_class_caps_thb", {})
    td_tol = float(qcfg.get("td_positive_tolerance_pct", DEFAULT_QUALITY_V4["td_positive_tolerance_pct"]))
    neutral = float(qcfg.get("missing_dimension_score", DEFAULT_QUALITY_V4["missing_dimension_score"]))
    mter_on = bool(qcfg.get("include_master_fund_ter", DEFAULT_QUALITY_V4["include_master_fund_ter"]))
    mter_table = ((rules.get("master_fund_ter_pct") or {}).get("table") or []) if mter_on else []

    if any("mdd_peer_group" not in f for f in funds):
        compute_mdd_peers(funds, rules, today)
    anomaly = float(qcfg.get("mdd_anomaly_pct", -70.0))
    fx_offsets = compute_fx_peer_offsets(
        funds,
        classes=tuple(qcfg.get("fx_peer_classes", DEFAULT_QUALITY_V4["fx_peer_classes"])),
        min_projects=int(qcfg.get("fx_peer_min_projects", DEFAULT_QUALITY_V4["fx_peer_min_projects"])),
        min_offset=float(qcfg.get("fx_peer_min_offset_pct", DEFAULT_QUALITY_V4["fx_peer_min_offset_pct"])),
        metrics=tuple(qcfg.get("fx_peer_metrics", DEFAULT_QUALITY_V4["fx_peer_metrics"])),
    )

    for f in funds:
        pb = f.get("peer_bucket") or compute_peer_bucket(f, rules)
        f["peer_bucket"] = pb

        # 1. All-in Annualized Cost (weight 40)
        ter = f.get("ter_pct")
        fe = f.get("frontend_fee_pct")
        ter_estimated = False
        if ter is None and f.get("ter_est_pct") is not None:
            ter, ter_estimated = f["ter_est_pct"], True
        if ter is None:
            cost_score, cost_status, all_in, cost_comp = None, "NO_DATA", None, None
        elif ter == 0.0 and _is_young_fund(f.get("regis_date"), today, young_days):
            cost_score, cost_status, all_in, cost_comp = None, "NO_DATA_YOUNG_ZERO_TER", None, None
        else:
            fe_ann = round(fe / horizon, 4) if fe is not None else 0.0
            wht = estimate_wht_drag(f, pb, wht_cfg)
            m_ter, m_tick = master_fund_ter(f, mter_table)
            all_in = round(ter + fe_ann + wht + (m_ter or 0.0), 4)
            c_best, c_worst = cost_anchors.get(pb, [0.15, 1.50])
            cost_score = _lin_score(all_in, float(c_best), float(c_worst))
            cost_status = ("UPPER_BOUND_E" if f.get("ter_est_kind") == "UPPER_BOUND_E" else "ESTIMATED_SIBLING") if ter_estimated else "OK"
            cost_comp = {
                "ter_pct": ter,
                "frontend_ann_pct": fe_ann,
                "wht_drag_pct": wht,
                "horizon_years": int(horizon) if horizon.is_integer() else horizon,
            }
            if m_ter is not None:
                cost_comp.update({"master_ter_pct": m_ter, "master_ticker": m_tick})
            elif f.get("master_fund_sec") or f.get("master_fund"):
                cost_comp["master_ter_pct"] = None       # feeder whose master is not in the table (shown as unknown)
        f["master_ter_pct"] = cost_comp.get("master_ter_pct") if cost_comp else None

        # 2. Tracking Difference (weight 25)
        td = f.get("td_pct")
        td_eff, td_fx = _fx_peer_entry(f, "td", td, fx_offsets)     # v4.4.2: no td offsets -> (raw, None)
        td_tol_f = td_tol if td_penalises_positive(f) else None
        td_score = score_td(td_eff, float(td_best), float(td_worst), td_tol_f) if td_eff is not None else None
        td_entry = {"raw": td, "score": td_score, "weight": weights["td"], "status": "OK" if td_score is not None else "NO_DATA",
                    "method": "fx_peer" if td_fx else "absolute"}
        if td_eff is not None and td_tol_f is not None and td_eff > td_tol_f:
            td_entry["status"] = "TD_SUSPECT"             # positive beyond tolerance: benchmark / FX basis mismatch
        if td_fx:
            td_entry.update({"adj": td_eff, "fx_peer": td_fx})
        if f.get("td_period"):
            td_entry["period"] = f["td_period"]

        # 3. Peer-Relative MDD (weight 15)
        dd = f.get("max_dd_5y_pct")
        arr = f.pop("_mdd_peer_vals", None) or []
        if dd is None:
            mdd_score, mdd_method = None, "no_data"
        elif f.get("mdd_anomaly"):
            mdd_score, mdd_method = None, "anomaly"
        elif f.get("mdd_short_history"):
            mdd_score, mdd_method = None, "short_history"
        elif len(arr) >= min_peer_n:
            lt = sum(1 for x in arr if x < dd)
            eq = sum(1 for x in arr if x == dd)
            mdd_score = round(((lt + 0.5 * eq) / len(arr)) * 100.0, 2)
            mdd_method = "percentile"
        else:
            fb_best, fb_worst = mdd_fb.get(pb, [-10.0, -35.0])
            mdd_score = _lin_score(dd, float(fb_best), float(fb_worst))
            mdd_method = "anchor_fallback"
        mdd_entry = {
            "raw": dd,
            "score": mdd_score,
            "weight": weights["mdd"],
            "status": "OK" if mdd_score is not None else ("NO_DATA_SHORT_HISTORY" if mdd_method == "short_history" else "NO_DATA"),
            "method": mdd_method,
            "peer_n": len(arr),
            "peer_group": f.get("mdd_peer_group"),
            "peer_median": f.get("mdd_peer_median"),
        }

        # 4. Return vs AIMC Peers (weight 10)
        pctl = f.get("peer_percentile")
        pdiff = f.get("peer_diff_pct")
        peer_fx = None
        if pctl is not None:
            peer_score = round(max(0.0, min(100.0, 100.0 - float(pctl))), 2)
            peer_raw, peer_period = pctl, f.get("peer_percentile_period")
        elif pdiff is not None:
            span = float(peer_spans.get(pb, 4.0))
            peer_eff, peer_fx = _fx_peer_entry(f, "peer_ret", pdiff, fx_offsets)
            peer_score = _lin_score(peer_eff, span, -span)
            peer_raw, peer_period = pdiff, f.get("peer_period")
        else:
            peer_score, peer_raw, peer_period = None, None, None
        peer_entry = {"raw": peer_raw, "score": peer_score, "weight": weights["peer_ret"], "status": "OK" if peer_score is not None else "NO_DATA",
                      "method": "percentile" if pctl is not None else ("fx_peer" if peer_fx else "absolute")}
        if peer_fx:
            peer_entry.update({"adj": peer_eff, "fx_peer": peer_fx})
        if peer_period:
            peer_entry["period"] = peer_period

        # 5. AUM / Liquidity log-scale capped at 1000M (weight 10)
        aum = f.get("aum_thb_m")
        if aum is None:
            aum_score = None
        elif aum <= aum_floor:
            aum_score = 0.0
        elif aum >= aum_cap:
            aum_score = 100.0
        else:
            aum_score = round(
                ((math.log10(aum) - math.log10(aum_floor)) / (math.log10(aum_cap) - math.log10(aum_floor))) * 100.0,
                2,
            )
        aum_entry = {"raw": aum, "score": aum_score, "weight": weights["aum"], "status": "OK" if aum_score is not None else "NO_DATA"}

        cost_entry = {"raw": all_in, "score": cost_score, "weight": weights["cost"], "status": cost_status}
        breakdown = {
            "cost": cost_entry,
            "td": td_entry,
            "mdd": mdd_entry,
            "peer_ret": peer_entry,
            "aum": aum_entry,
        }

        avail_w = sum(int(entry["weight"]) for entry in breakdown.values() if entry["score"] is not None)
        total_w = sum(int(entry["weight"]) for entry in breakdown.values()) or 100
        # v4.3.0: a missing dimension counts as neutral (50) instead of being dropped — 40-50% of the data can no
        # longer produce Q = 100. The fund's verdict still needs data_confidence_pct >= min_confidence_pct.
        q_score = (
            round((sum(float(e["score"]) * int(e["weight"]) for e in breakdown.values() if e["score"] is not None)
                   + neutral * (total_w - avail_w)) / total_w, 1)
            if avail_w > 0
            else None
        )

        f["all_in_cost_pct"] = all_in
        f["cost_components"] = cost_comp
        f["quality_score"] = q_score
        f["data_confidence_pct"] = avail_w
        # cost scored with an upper-bound TER -> the real score can only be higher
        if cost_status == "UPPER_BOUND_E" and q_score is not None:
            f["quality_lower_bound"] = True
        else:
            f.pop("quality_lower_bound", None)
        f["quality_breakdown"] = breakdown
        if f.get("share_class") == "E-Class" and f.get("amc") in e_caps:
            f["e_class_cap_thb"] = e_caps[f["amc"]]
        else:
            f["e_class_cap_thb"] = None
        apply_final_verdict(f, rules)


VERDICT_ORDER = {"PASS": 0, "CAUTION": 1, "INCOMPLETE": 2, "HARD_FAIL": 3}


def apply_final_verdict(f, rules):
    """Single verdict shown everywhere: HARD_FAIL (structure) / INCOMPLETE (data < min) / PASS (quality >= pass) / CAUTION.
    The old gate-count verdict stays available as gate_verdict for the 12-Gate audit view."""
    q = rules.get("quality_score_v4") or {}
    min_conf = float(q.get("min_confidence_pct", 60))
    pass_min = float(q.get("verdict_pass_min_quality", 70))
    if "gate_verdict" not in f:
        f["gate_verdict"] = f.get("verdict")
    qs, conf = f.get("quality_score"), f.get("data_confidence_pct") or 0
    no_nav = not f.get("nav_date") and bool(f.get("fund_status"))      # SEC-sourced fund, but this class has no NAV
    f.pop("incomplete_reason", None)
    if no_nav:
        dn = f.get("diag_nav") or {}
        f["incomplete_reason"] = ("SEC ไม่มี NAV ของคลาสนี้ (คลาสอาจยังไม่เปิดขาย/ยังไม่มีผู้ถือ)" if dn.get("rows_project")
                                  else "ยังไม่มี NAV จาก SEC (กองเปิดใหม่)")
    elif qs is None or conf < min_conf:
        f["incomplete_reason"] = f"ข้อมูลครบ {conf}% (ต้อง ≥ {min_conf:.0f}%)"
    if f.get("eligibility") == "HARD_FAIL":
        v = "HARD_FAIL"
    elif no_nav or qs is None or conf < min_conf:
        v = "INCOMPLETE"
    elif qs >= pass_min:
        v = "PASS"
    else:
        v = "CAUTION"
    f["verdict"] = v
    if v != "INCOMPLETE":
        f.pop("incomplete_reason", None)
    f["quality_status"] = "INCOMPLETE" if (no_nav or qs is None or conf < min_conf) else "OK"
    return f


# ---------------------------------------------------------------------------
# SEC response parsing
# ---------------------------------------------------------------------------
def rows_for_class(rows, fund_class_name, n_classes):
    """Pick the rows that belong to one class of a project."""
    key = class_key(fund_class_name)
    exact = [r for r in rows if class_key(r.get("fund_class_name")) == key]
    if exact:
        return exact
    nk = norm_code(fund_class_name)
    if nk:
        normed = [r for r in rows if norm_code(r.get("fund_class_name")) == nk]
        if normed:
            return normed
    if nk and len(nk) >= 4:
        # e.g. profile class "KKP US500-H-E" vs factsheet class "US500-H-E" — accept only one unambiguous class
        cands = {}
        for r in rows:
            rk = norm_code(r.get("fund_class_name"))
            if len(rk) >= 4 and rk != "MAIN" and (nk.endswith(rk) or rk.endswith(nk)):
                cands.setdefault(rk, []).append(r)
        if len(cands) == 1:
            return next(iter(cands.values()))
    mains = [r for r in rows if class_key(r.get("fund_class_name")) == "main"]
    if mains:
        return mains  # project-level rows apply to every class
    if n_classes == 1:
        return rows
    return []


def latest_row(rows, date_key="start_date"):
    if not rows:
        return None
    return sorted(rows, key=lambda r: (r.get(date_key) or "", r.get("last_upd_date") or ""))[-1]


def parse_period(s):
    t = (s or "").lower().strip()
    if not t:
        return None
    if "ytd" in t:
        return "ytd"
    if "inception" in t or "จัดตั้ง" in t:
        return "inception"
    m = re.search(r"(\d+)\s*(year|yr|y\b|ปี)", t)
    if m:
        return f"{m.group(1)}y"
    m = re.search(r"(\d+)\s*(month|เดือน|m\b)", t)
    if m:
        return f"{m.group(1)}m"
    return None


def parse_performance(rows):
    out = {"fund": {}, "bench": {}, "peer": {}, "pctl": {}}
    for r in rows:
        desc = (r.get("performance_type_desc") or "").lower()
        if any(k in desc for k in ("ผันผวน", "volatil", "standard deviation")):
            continue
        period = parse_period(r.get("reference_period"))
        val = to_float(r.get("performance_value"))
        if period is None or val is None:
            continue
        if "percentile" in desc or "เปอร์เซ็นไทล์" in desc:
            key = "pctl"
        elif any(k in desc for k in ("ค่าเฉลี่ย", "peer", "กลุ่มเดียวกัน", "average")):
            key = "peer"
        elif any(k in desc for k in ("ดัชนี", "ตัวชี้วัด", "benchmark")):
            key = "bench"
        elif "กองทุน" in desc or "fund" in desc:
            key = "fund"
        else:
            continue
        out[key][period] = val
    return out


PERIOD_YEARS = {"1y": 1, "3y": 3, "5y": 5, "10y": 10}


def perf_metrics(perf, max_years=None):
    """TD / peer figures from one class's factsheet rows.

    v4.2.1: a fact sheet writes 0.00 in the 3y / 5y cells of a fund that is not that old yet, and some SEC rows
    exist for periods longer than the fund's life. Both used to turn into 'fund 0% vs peers +11.6%' (= -11.6%).
    A value of exactly 0.00 and a period longer than max_years are treated as 'no figure', so the next shorter
    period is used instead."""
    def ok(kind, p):
        v = perf[kind].get(p)
        if v is None or v == 0.0:
            return None
        if max_years is not None and PERIOD_YEARS.get(p, 0) > max_years:
            return None
        return v

    res = {}
    for p in ("3y", "5y", "1y"):
        f, b = ok("fund", p), ok("bench", p)
        if f is not None and b is not None:
            res["td_pct"] = round(f - b, 2)
            res["td_period"] = p
            break
    by_period = {p: round(ok("fund", p) - ok("bench", p), 2) for p in ("1y", "3y", "5y")
                 if ok("fund", p) is not None and ok("bench", p) is not None}
    if by_period:
        res["td_by_period"] = by_period           # v4.7.4: every period, for the v5 formula (one common period)
    for p in ("3y", "5y", "1y"):
        if p in perf["pctl"] and (max_years is None or PERIOD_YEARS.get(p, 0) <= max_years):
            res["peer_percentile"] = perf["pctl"][p]
            res["peer_percentile_period"] = p
            break
    for p in ("3y", "5y", "1y"):
        f, q = ok("fund", p), ok("peer", p)
        if f is not None and q is not None:
            res["peer_diff_pct"] = round(f - q, 2)
            res["peer_period"] = p
            break
    return res


def drop_impossible_periods(f, today):
    """Stored TD / peer values whose period is longer than the fund has existed (old data, the seed) are dropped.
    (A new class of an old project is fixed when it is re-enriched: perf_metrics ignores the 0.00 placeholders.)"""
    age = history_years(f, today)
    if age is None:
        return []
    dropped = []
    for vk, pk in (("td_pct", "td_period"), ("peer_diff_pct", "peer_period"), ("peer_percentile", "peer_percentile_period")):
        per = f.get(pk)
        if f.get(vk) is not None and per and PERIOD_YEARS.get(per, 0) > age:
            dropped.append(f"{vk}:{per}")
            f[vk] = None
            f[pk] = None
    if dropped and not any(f.get(k) is not None for k in ("td_pct", "peer_diff_pct", "peer_percentile")):
        f.pop("perf_carried_since", None)
    return dropped


def summarize_nav(rows):
    """Return ({class_key: latest_row}, project_aum_baht, latest_date, basis)."""
    by_cls = {}
    for r in rows or []:
        v = to_float(r.get("last_val"))
        if not v or v <= 0:
            continue
        by_cls.setdefault(class_key(r.get("fund_class_name")), []).append(r)
    if not by_cls:
        return {}, None, None, None
    latest = {k: sorted(v, key=lambda r: r.get("nav_date") or "")[-1] for k, v in by_cls.items()}
    latest_date = max((r.get("nav_date") or "") for r in latest.values())
    same_day = [r for r in latest.values() if (r.get("nav_date") or "") == latest_date]
    vals = [to_float(r.get("net_asset")) for r in same_day]
    vals = [v for v in vals if v]
    if not vals:
        return latest, None, latest_date, None
    if len(vals) == 1 or len({round(v) for v in vals}) == 1:
        return latest, vals[0], latest_date, "project" if len(vals) > 1 else "single"
    return latest, sum(vals), latest_date, "sum_of_classes"


def nav_for_class(latest_by_cls, fund_class_name, n_classes):
    key = class_key(fund_class_name)
    if key in latest_by_cls:
        return latest_by_cls[key]
    nk = norm_code(fund_class_name)
    for k, r in latest_by_cls.items():
        if norm_code(k) == nk and nk:
            return r
    if "main" in latest_by_cls and (key == "main" or n_classes == 1 or len(latest_by_cls) == 1):
        return latest_by_cls["main"]      # SEC reports one project-level NAV series ("main") for the whole fund
    if n_classes == 1 and len(latest_by_cls) == 1:
        return next(iter(latest_by_cls.values()))
    if nk and len(nk) >= 4:      # "KKP PGE-UH-E" vs "PGE-UH-E" — only one unambiguous class
        cands = [r for k, r in latest_by_cls.items()
                 if len(norm_code(k)) >= 4 and norm_code(k) != "MAIN" and (nk.endswith(norm_code(k)) or norm_code(k).endswith(nk))]
        if len(cands) == 1:
            return cands[0]
    return None


def fee_values(rows):
    ter = fe = None
    for r in rows:
        d = (r.get("fee_type_desc") or "").lower()
        val = to_float(r.get("actual_value"))
        if val is None:
            val = to_float(r.get("rate"))
        if ("total fee" in d or "รวมทั้งหมด" in d) and ter is None:
            ter = val
        elif ("front-end" in d or "front end" in d or "การขายหน่วยลงทุน" in d) and fe is None:
            fe = val
    return ter, fe


def latest_only(rows):
    """For factsheet endpoints: keep rows of the newest effective factsheet per class."""
    best = {}
    for r in rows or []:
        k = class_key(r.get("fund_class_name"))
        sd = r.get("start_date") or ""
        if k not in best or sd > best[k]:
            best[k] = sd
    return [r for r in rows or [] if (r.get("start_date") or "") == best.get(class_key(r.get("fund_class_name")))]


# ---------------------------------------------------------------------------
# Live discovery
# ---------------------------------------------------------------------------
ENRICH_KEYS = ("nav", "factsheet_fees", "statistics", "urls", "risk_spectrum", "dividend_policy", "performance",
               "benchmarks")
CIRCUIT_BREAKER_CONSECUTIVE = 8  # stop early if the API is clearly down (saves ~20 min of retries)


class Breaker:
    """Per-endpoint consecutive-failure counter. Trips when one endpoint fails N projects in a row."""
    def __init__(self, limit=CIRCUIT_BREAKER_CONSECUTIVE):
        self.limit, self.streak = limit, {}

    def record(self, data):
        failed = set(data.get("failed_keys", []))
        for k in set(self.streak) | failed:
            self.streak[k] = self.streak.get(k, 0) + 1 if k in failed else 0
            if self.streak[k] >= self.limit:
                sample = next((e for e in data.get("errors", []) if e.startswith(k)), "")
                raise SecApiError(f"endpoint '{k}' ล้มเหลว {self.limit} โครงการติดกัน — หยุดก่อน (API น่าจะล่ม). "
                                  f"ตัวอย่าง: {sample[:200]}")


def fetch_project(api, eps, proj_id, today, lookbacks, nav_only=False):
    res = {k: [] for k in ENRICH_KEYS}
    res["errors"] = []
    res["failed_keys"] = []

    def call(key, params):
        if key not in eps:      # older radar_rules.json without this endpoint
            return []
        try:
            return api.paginate(eps[key], params, max_pages=30)
        except SecAuthError:
            raise
        except SecApiError as e:
            res["errors"].append(f"{key}: {e}")
            res["failed_keys"].append(key)
            return None

    for days in lookbacks:
        start = (today - datetime.timedelta(days=int(days))).isoformat()
        rows = call("nav", {"proj_id": proj_id, "start_nav_date": start, "end_nav_date": today.isoformat()})
        if rows is None:      # error -> don't hammer a failing endpoint with a wider window
            break
        if rows:
            res["nav"] = rows
            break
    if nav_only:
        return res
    res["factsheet_fees"] = latest_only(call("factsheet_fees", {"proj_id": proj_id, "latest": "true"}))
    res["statistics"] = latest_only(call("statistics", {"proj_id": proj_id, "latest": "true"}))
    res["urls"] = call("urls", {"proj_id": proj_id}) or []
    res["risk_spectrum"] = latest_only(call("risk_spectrum", {"proj_id": proj_id, "latest": "true"}))
    res["dividend_policy"] = latest_only(call("dividend_policy", {"proj_id": proj_id, "latest": "true"}))
    res["performance"] = latest_only(call("performance", {"proj_id": proj_id, "latest": "true"}))
    res["benchmarks"] = latest_only(call("benchmarks", {"proj_id": proj_id, "latest": "true"}))
    return res


def apply_nav(fund, proj_data, n_classes):
    latest_by_cls, proj_aum, _, basis = summarize_nav(proj_data.get("nav"))
    r = nav_for_class(latest_by_cls, fund.get("sec_fund_class_name"), n_classes)
    if r:
        fund["nav"] = to_float(r.get("last_val"))
        fund["nav_date"] = r.get("nav_date")
        cls_aum = to_float(r.get("net_asset"))
        fund["aum_class_thb_m"] = round(cls_aum / 1e6, 2) if cls_aum else None
    if proj_aum:
        fund["aum_thb_m"] = round(proj_aum / 1e6, 2)
        fund["aum_basis"] = basis
    rows = proj_data.get("nav") or []
    if not r:      # diagnostics: why no NAV for this class (empty window vs class-name mismatch)
        fund["diag_nav"] = {
            "rows_project": len(rows),
            "classes_seen": sorted({str(x.get("fund_class_name")) for x in rows})[:12],
            "latest_date": max((str(x.get("nav_date") or "") for x in rows), default=None),
            "checked": today_ict().isoformat(),
        }
    else:
        fund.pop("diag_nav", None)


AUM_HOLD_RATIO = 0.7       # a fund does not lose 30% of its size between two syncs; when it seems to, wait for proof
AUM_HOLD_DAYS = 7


def hold_regressions(f, prev, today):
    """v4.12.2: some evenings SEC returns only part of the NAV rows (2026-12-16 and 2026-12-29: whole classes or the last days
    missing). Keep the previous values when the new ones are older, or when the project size collapses; a real collapse is
    accepted once it has lasted AUM_HOLD_DAYS. Returns True when something was kept."""
    if not prev:
        return False
    held = False
    d0, d1 = str(prev.get("nav_date") or ""), str(f.get("nav_date") or "")
    if prev.get("nav") and d0 and d1 < d0:
        for k in ("nav", "nav_date", "aum_class_thb_m", "aum_thb_m", "aum_basis"):
            f[k] = prev.get(k)
        f.pop("diag_nav", None)
        held = True
    a0, a1 = prev.get("aum_thb_m"), f.get("aum_thb_m")
    lost_classes = prev.get("aum_basis") == "sum_of_classes" and f.get("aum_basis") == "single"
    f.pop("aum_pending", None)
    if a0 and a1 is not None and (a1 < a0 * AUM_HOLD_RATIO or (lost_classes and a1 < a0)):
        since = (prev.get("aum_pending") or {}).get("since") or today.isoformat()
        try:
            waited = (today - datetime.date.fromisoformat(since)).days
        except ValueError:
            waited = 0
        if waited < AUM_HOLD_DAYS:
            f["aum_pending"] = {"value": a1, "since": since}
            f["aum_thb_m"], f["aum_basis"] = a0, prev.get("aum_basis")
            held = True
    elif held and prev.get("aum_pending"):
        f["aum_pending"] = prev["aum_pending"]
    return held


def build_fund_from_sec(row, info, category, proj_data, n_classes, rules):
    cls = row.get("fund_class_name") or "main"
    name_th = info["name_th"]
    if info["class_detail"] and class_key(cls) != "main":
        name_th = f"{name_th} ({info['class_detail']})"
    fund = {
        "uid": make_uid(row.get("proj_id"), cls),
        "proj_id": row.get("proj_id"),
        "sec_fund_class_name": cls,
        "proj_abbr_name": info["proj_abbr_name"],
        "code": info["code"],
        "name_th": name_th or info["name_en"],
        "name_en": info["name_en"] or None,
        "amc": amc_short(row.get("comp_name_en"), row.get("comp_name_th"), rules),
        "amc_name": row.get("comp_name_en") or row.get("comp_name_th"),
        "amc_unique_id": row.get("unique_id"),
        "category": category or "UNCLASSIFIED",
        "share_class": info["share_class"],
        "asset_type": info["asset_type"],
        "policy_desc": info["policy_desc"] or None,
        "management_style": info["management_style"] or None,
        "invest_country_flag": info["invest_country_flag"] or None,
        "fund_status": info["fund_status"] or None,
        "proj_term_flag": info["proj_term_flag"] or None,
        "proj_retail_type": info["proj_retail_type"] or None,
        "tax_incentive": info["tax_type"] or None,
        "isin": row.get("fund_class_isin_code") or None,
        "master_fund_sec": (row.get("feederfund_master_fund") or "").strip() or None,
        "master_fund": (row.get("feederfund_master_fund") or "").strip() or None,
        "master_fund_country": (row.get("feederfund_country") or "").strip() or None,
        "fx_policy_sec": strip_html(row.get("exchange_rate_protection_policy")),
        "nav": None, "nav_date": None, "aum_thb_m": None, "aum_class_thb_m": None,
        "ter_pct": None, "frontend_fee_pct": None, "max_dd_5y_pct": None,
        "fx_hedging_pct": None, "tracking_error_pct": None, "dividend_policy": None,
        "risk_level": None, "factsheet_url": None, "factsheet_pdf_url": None, "official_url": None,
        "project_class_count": n_classes,
        "regis_date": row.get("regis_date") or None,
        "last_enriched": datetime.date.today().isoformat(),
        "data_sources": ["SEC API v2"],
    }
    apply_nav(fund, proj_data, n_classes)

    fees = rows_for_class(proj_data.get("factsheet_fees", []), cls, n_classes)
    fund["ter_pct"], fund["frontend_fee_pct"] = fee_values(fees)
    if fund.get("ter_pct") is None:   # diagnostics for "TER missing although sibling classes have it"
        all_fee = proj_data.get("factsheet_fees") or []
        fund["diag_fee"] = {
            "rows_project": len(all_fee), "rows_class": len(fees),
            "classes_seen": sorted({str(r.get("fund_class_name")) for r in all_fee})[:12],
            "fee_types_seen": sorted({str(r.get("fee_type_desc"))[:40] for r in fees})[:12],
        }
        by_cls = {}
        for r in all_fee:
            by_cls.setdefault(str(r.get("fund_class_name") or "main"), []).append(r)
        sib = []
        for cname, rws in by_cls.items():
            if norm_code(cname) == norm_code(cls):
                continue
            t, _fe = fee_values(rws)
            if t is not None and t > 0:
                sib.append((t, cname))
        if sib:
            t, cname = max(sib)
            fund["ter_sibling_pct"], fund["ter_sibling_from"] = t, cname


    st = latest_row(rows_for_class(proj_data.get("statistics", []), cls, n_classes))
    if st:
        dd = to_float(st.get("maximum_drawdown"))
        fund["max_dd_5y_pct"] = -abs(dd) if dd is not None else None
        fund["fx_hedging_pct"] = to_float(st.get("fx_hedging"))
        fund["tracking_error_pct"] = to_float(st.get("tracking_error"))

    url = latest_row(rows_for_class(proj_data.get("urls", []), cls, n_classes), "as_of_date")
    if url:
        amc_u = sanitize_url(url.get("amc_url_factsheet"))
        pdf_u = sanitize_url(url.get("pdf_factsheet"))
        fund["factsheet_url"] = amc_u or pdf_u
        fund["factsheet_pdf_url"] = pdf_u
        fund["official_url"] = amc_u

    rs = latest_row(proj_data.get("risk_spectrum", []))
    if rs:
        m = re.search(r"(\d)", str(rs.get("risk_spectrum") or ""))
        fund["risk_level"] = int(m.group(1)) if m else None

    dv = latest_row(rows_for_class(proj_data.get("dividend_policy", []), cls, n_classes))
    if dv and dv.get("dividend_policy"):
        fund["dividend_policy"] = str(dv["dividend_policy"]).strip().upper()[:1]

    perf = parse_performance(rows_for_class(proj_data.get("performance", []), cls, n_classes))
    fund.update(perf_metrics(perf, max_years=history_years(fund, today_ict())))
    # v4.2.1: the endpoint answered for this project -> today's result stands even when it has no figure for this
    # class (carry_perf keeps old values only when the endpoint itself came back empty)
    fund["_perf_api"] = bool(proj_data.get("performance"))
    fund["_div_api"] = bool(proj_data.get("dividend_policy"))

    bms = sorted(proj_data.get("benchmarks") or [], key=lambda r: (r.get("group_seq") or 0))
    texts = [strip_html(r.get("benchmark"), 140) for r in bms]
    fund["benchmark_text"] = " | ".join(t for t in texts if t)[:300] or None
    return fund


def discover(api, rules, pins, overrides, prev_by_uid, today, limit=None, nav_updates=None):
    cfg = rules["sec_api"]
    eps = cfg["endpoints"]
    stats = {"profiles_seen": 0, "unique_classes": 0, "in_scope": 0, "selected": 0,
             "truncated": 0, "excluded_by": {}, "pinned_found": [], "pinned_missing": [],
             "pinned_ambiguous": {}, "projects": 0, "projects_with_errors": 0,
             "endpoint_hits": {}, "errors_sample": []}

    statuses = rules["scope"].get("sec_filters", {}).get("allowed_fund_status") or [None]
    print("[..] กวาด Fund Profile ทั้งตลาดจาก SEC (ประมาณ 1–3 นาที)...", flush=True)
    rows = []
    for st in statuses:
        rows.extend(api.paginate(eps["profiles"], {"fund_status": st} if st else {}, max_pages=400))
    if not rows and statuses != [None]:
        print("[WARN] profiles with fund_status filter returned 0 rows — retrying without filter", file=sys.stderr)
        rows = api.paginate(eps["profiles"], {}, max_pages=400)
    stats["profiles_seen"] = len(rows)
    if not rows:
        raise SecApiError("Fund profiles endpoint returned 0 rows — endpoint/params/structure changed?")

    uniq = {}
    for r in rows:
        if r.get("proj_id"):
            uniq.setdefault(make_uid(r["proj_id"], r.get("fund_class_name")), r)
    stats["unique_classes"] = len(uniq)
    classes_per_proj = {}
    for r in uniq.values():
        classes_per_proj[r["proj_id"]] = classes_per_proj.get(r["proj_id"], 0) + 1

    pinned_rows, known_rows, new_rows = [], [], []
    pin_seen = set()
    by_abbr = {}
    for uid, r in uniq.items():
        info = row_info(r)
        by_abbr.setdefault(norm_code(info["proj_abbr_name"]), []).append((uid, r, info))
        pin = pins.match(r["proj_id"], r.get("fund_class_name"), info["code"])
        cat, why = classify(info, rules)
        if pin and pin not in pin_seen:
            pin_seen.add(pin)
            pinned_rows.append((uid, r, info, cat, pin))
            continue
        if not cat:
            key = why.split(":")[0]
            stats["excluded_by"][key] = stats["excluded_by"].get(key, 0) + 1
            continue
        stats["in_scope"] += 1
        (known_rows if uid in prev_by_uid else new_rows).append((uid, r, info, cat, None))

    # Pinned funds whose code matches only the project abbreviation
    for p in pins.codes:
        if p in pin_seen:
            continue
        cands = []
        for alias in overrides.keys_for(p):
            cands.extend(by_abbr.get(norm_code(alias), []))
        cands = list({c[0]: c for c in cands}.values())
        if len(cands) == 1:
            uid, r, info = cands[0]
            pin_seen.add(p)
            pinned_rows.append((uid, r, info, classify(info, rules)[0], p))
        elif cands:
            stats["pinned_ambiguous"][p] = sorted({c[2]["code"] for c in cands})
    stats["pinned_found"] = sorted(pin_seen)
    stats["pinned_missing"] = [p for p in pins.codes if p not in pin_seen]

    # Rotation (ไม่ตัดทิ้ง): กองในพอร์ตดึงเสมอ -> กองใหม่ที่ยังไม่เคยสแกน -> กองเดิมที่ข้อมูลเก่าสุด
    # กองเดิมที่ไม่ได้ถูกเลือกรอบนี้ ใช้ข้อมูลรอบก่อน (ยังอยู่ในเรดาร์) — ครบทั้งตลาดภายในไม่กี่สัปดาห์
    cap = int(limit if limit is not None else cfg.get("max_funds_per_discovery_run", 300))
    cat_rank = {c: i for i, c in enumerate(rules["scope"].get("included_categories", []))}
    cls_rank = {c: i for i, c in enumerate(rules["scope"].get("preferred_share_classes", []))}
    new_rows.sort(key=lambda it: (cat_rank.get(it[3], 99), cls_rank.get(it[2]["share_class"], 99)))
    known_rows.sort(key=lambda it: prev_by_uid.get(it[0], {}).get("last_enriched") or "")
    sel_new = new_rows[:cap]
    sel_known = known_rows[:max(0, cap - len(sel_new))]
    carried = [prev_by_uid[it[0]] for it in known_rows[len(sel_known):]]
    stats["deferred_new"] = len(new_rows) - len(sel_new)
    stats["carried_over"] = len(carried)
    stats["truncated"] = stats["deferred_new"]
    selected = pinned_rows + sel_new + sel_known
    stats["selected"] = len(selected)
    print(f"[..] พบ {stats['unique_classes']} คลาส | ในขอบเขต {stats['in_scope']} | กองในพอร์ต {len(pinned_rows)}/{len(pins.codes)}",
          flush=True)
    print(f"[..] รอบนี้ดึงละเอียด {len(selected)} คลาส (ใหม่ {len(sel_new)}, รีเฟรชของเดิม {len(sel_known)}) "
          f"| ใช้ข้อมูลรอบก่อน {len(carried)} | ยกไปสแกนรอบหน้า {stats['deferred_new']}", flush=True)

    by_proj = {}
    for item in selected:
        by_proj.setdefault(item[1]["proj_id"], []).append(item)
    stats["projects"] = len(by_proj)
    hits = {k: 0 for k in ENRICH_KEYS}

    funds = []
    lookbacks = cfg.get("nav_lookback_days", [10, 40])
    breaker = Breaker()
    for i, (proj_id, items) in enumerate(by_proj.items(), 1):
        if i % 25 == 0 or i == 1:
            print(f"[..] ดึงรายละเอียด {i}/{len(by_proj)} โครงการ (api calls={api.calls})", flush=True)
        data = fetch_project(api, eps, proj_id, today, lookbacks)
        breaker.record(data)
        for k in ENRICH_KEYS:
            if data.get(k):
                hits[k] += 1
        if data["errors"]:
            stats["projects_with_errors"] += 1
            if len(stats["errors_sample"]) < 5:
                stats["errors_sample"].append(f"{proj_id}: {data['errors'][0][:200]}")
        n_cls, held = classes_per_proj.get(proj_id, 1), 0
        for uid, r, info, cat, pin in items:
            fund = build_fund_from_sec(r, info, cat, data, n_cls, rules)
            held += hold_regressions(fund, prev_by_uid.get(uid), today)
            if pin:
                fund["pinned_as"] = pin
            fund["sync_errors"] = data["errors"][:3] or None
            funds.append(fund)
        stats["held_back"] = stats.get("held_back", 0) + held
        if nav_updates is not None and data.get("nav") and not held:      # partial rows must not overwrite the monthly NAV cache
            nav_updates[proj_id] = data["nav"]

    for f in carried:
        f = dict(f)
        f.pop("pinned_as", None)
        funds.append(f)
    stats["endpoint_hits"] = {k: f"{v}/{len(by_proj)}" for k, v in hits.items()}
    if len(by_proj) >= 5:
        for k, v in hits.items():
            if v == 0:
                print(f"[WARN] endpoint '{k}' returned no data for every project — path/params may have changed. "
                      f"Run scripts/probe_sec_api.py", file=sys.stderr)
    return funds, stats


def pinned_in(funds, pins):
    """Portfolio codes that already have a record in `funds`."""
    return {pins.match(f.get("proj_id"), f.get("sec_fund_class_name"), f.get("code")) for f in funds} - {None}


EMPTY_NAV_LIMIT = 15


def refresh_daily(api, rules, prev_funds, today, nav_updates=None):
    cfg = rules["sec_api"]
    eps = cfg["endpoints"]
    stats = {"projects": 0, "projects_with_errors": 0, "nav_updated": 0, "errors_sample": []}
    by_proj = {}
    for f in prev_funds:
        by_proj.setdefault(f.get("proj_id"), []).append(f)
    lookbacks = cfg.get("nav_lookback_days", [10, 40])
    breaker = Breaker()
    any_nav, empty_run = False, 0
    out = []
    for proj_id, funds in by_proj.items():
        if not proj_id or str(proj_id).startswith("BASELINE_"):
            out.extend(funds)
            continue
        stats["projects"] += 1
        data = fetch_project(api, eps, proj_id, today, lookbacks, nav_only=True)
        breaker.record(data)
        # v4.9.2: an empty answer is not an error to the client. If every fund that had a NAV before comes back empty,
        # the endpoint is down: stop here rather than finish green with old prices.
        if any_nav is False and not data["errors"] and any(f.get("nav") for f in funds):
            any_nav = bool(data.get("nav"))
            empty_run += 0 if any_nav else 1
            if not any_nav and empty_run >= EMPTY_NAV_LIMIT:
                raise SecApiError(f"NAV endpoint returned 0 rows for {empty_run} projects in a row that had a NAV before")
        if data["errors"]:
            stats["projects_with_errors"] += 1
            if len(stats["errors_sample"]) < 5:
                stats["errors_sample"].append(f"{proj_id}: {data['errors'][0][:200]}")
        held = 0
        for prev in funds:
            f = dict(prev)
            before = (f.get("nav"), f.get("nav_date"))
            apply_nav(f, data, f.get("project_class_count") or len(funds))
            held += hold_regressions(f, prev, today)
            if (f.get("nav"), f.get("nav_date")) != before:
                stats["nav_updated"] += 1
            f["sync_errors"] = data["errors"][:3] or None
            out.append(f)
        stats["held_back"] = stats.get("held_back", 0) + held
        if nav_updates is not None and data.get("nav") and not held:      # partial rows must not overwrite the monthly NAV cache
            nav_updates[proj_id] = data["nav"]
    return out, stats


# ---------------------------------------------------------------------------
# Demo baseline (from manual_overrides.json — no hard-coded funds)
# ---------------------------------------------------------------------------
def build_demo(overrides: Overrides, today_iso):
    funds = []
    for code, ov in overrides.funds.items():
        proj_id = ov.get("sec_proj_id") or f"BASELINE_{norm_code(code)}"
        fund = {
            "uid": make_uid(proj_id, ov.get("sec_fund_class_name") or code),
            "proj_id": proj_id,
            "sec_fund_class_name": ov.get("sec_fund_class_name"),
            "code": code,
            "nav": None, "aum_thb_m": None, "ter_pct": None, "frontend_fee_pct": None, "max_dd_5y_pct": None,
            "data_sources": [],
            "first_seen": ov.get("first_seen") or today_iso,
        }
        funds.append(fund)
    return funds


# ---------------------------------------------------------------------------
# Finalize: carry-over, overrides, portfolio flags, overlap, scoring
# ---------------------------------------------------------------------------
# v4.1.0: factsheet performance (TD / peer) and dividend policy are kept from the previous record when a fresh SEC
# pull returns nothing for them (the 2026-12-06 discover run got 0 rows from /factsheet/performance and
# /factsheet/dividend-policy for every project, which silently blanked 233 funds). Kept values are marked
# perf_carried_since and dropped after PERF_CARRY_MAX_DAYS so a fund whose factsheet really lost them doesn't keep
# stale numbers forever.
PERF_CARRY_KEYS = ("td_pct", "td_period", "td_by_period", "peer_diff_pct", "peer_period", "peer_percentile", "peer_percentile_period")
PERF_CARRY_MAX_DAYS = 120


def load_perf_seed(config_dir=None):
    """config/perf_seed_*.json -> {uid: {"since": date, **fields}} (one-time recovery of values lost before carry-over existed)."""
    out = {}
    for fp in sorted(Path(config_dir or CONFIG_DIR).glob("perf_seed_*.json")):
        doc = load_json(fp, default={}) or {}
        since = doc.get("missing_since") or doc.get("as_of")
        for uid, vals in (doc.get("funds") or {}).items():
            out.setdefault(uid, {"since": since, **{k: v for k, v in vals.items() if k != "code"}})
    return out


def carry_perf(f, prev, seed_row, today_iso):
    """Fill missing TD/peer/dividend fields from prev (live modes) or the seed. Returns True when anything was carried."""
    def _days(a, b):
        try:
            return (datetime.date.fromisoformat(b[:10]) - datetime.date.fromisoformat(a[:10])).days
        except (TypeError, ValueError):
            return 0
    carried = False
    perf_api = f.pop("_perf_api", False)
    div_api = f.pop("_div_api", False)
    if f.get("dividend_policy") is None and not div_api:
        for src in (prev, seed_row):
            if src and src.get("dividend_policy"):
                f["dividend_policy"] = src["dividend_policy"]
                break
    own = any(f.get(k) is not None for k in ("td_pct", "peer_diff_pct", "peer_percentile"))
    if perf_api:                       # fresh SEC answer for this project wins, with or without figures
        f.pop("perf_carried_since", None)
        return False
    if own and not f.get("perf_carried_since"):
        return False
    if own:            # value came from an earlier carry (rescore of a carried record): just check its age
        if _days(f["perf_carried_since"], today_iso) > PERF_CARRY_MAX_DAYS:
            for k in PERF_CARRY_KEYS:
                f.pop(k, None)
            f.pop("perf_carried_since", None)
            return False
        return True
    for src, since in ((prev, (prev or {}).get("perf_carried_since") or today_iso),
                       (seed_row, (seed_row or {}).get("since") or today_iso)):
        if not src or not any(src.get(k) is not None for k in ("td_pct", "peer_diff_pct", "peer_percentile")):
            continue
        if _days(since, today_iso) > PERF_CARRY_MAX_DAYS:
            continue
        for k in PERF_CARRY_KEYS:
            if src.get(k) is not None:
                f[k] = src[k]
        f["perf_carried_since"] = since[:10]
        carried = True
        break
    return carried


def finalize(funds, rules, overrides, pins, prev_by_uid, prev_by_norm, mode, today_iso, today=None, perf_seed=None):
    out = []
    perf_seed = perf_seed or {}
    gold_enabled = ((rules.get("scope") or {}).get("optional_satellites") or {}).get("GOLD", {}).get("enabled", True)
    clear_keys = (
        "gates", "score_passed", "score_total", "score_caution", "score_nodata", "score_fail", "verdict",
        "eligibility", "hard_fail_reasons", "peer_bucket", "all_in_cost_pct", "cost_components",
        "quality_score", "data_confidence_pct", "quality_breakdown", "e_class_cap_thb",
        "gate_verdict", "quality_status", "mdd_peer_group", "mdd_peer_n", "mdd_peer_median", "mdd_short_history", "mdd_anomaly",
        "ter_est_pct", "ter_est_from", "ter_est_kind", "quality_lower_bound", "incomplete_reason",
        "v5", "quality_score_v4", "verdict_v4",
    )
    for f in funds:
        f = undo_override(dict(f))
        for k in clear_keys:
            f.pop(k, None)
        prev = prev_by_uid.get(f.get("uid")) or prev_by_norm.get(norm_code(f.get("code")))
        if prev:
            f["first_seen"] = prev.get("first_seen") or f.get("first_seen")
            if mode in LIVE_MODES:
                for k in ("nav", "nav_date", "aum_thb_m"):
                    if f.get(k) is None and prev.get(k) is not None and prev.get("sync_mode_src") in LIVE_MODES:
                        f[k] = prev[k]
                        f["nav_stale"] = True
        # v4.2.2: the one-time seed only fills funds not re-enriched since the outage (a fund enriched later with the
        # endpoint working keeps its own result, even when that result has no TD / peer figure)
        seed_row = perf_seed.get(f.get("uid"))
        carry_prev = prev if mode in LIVE_MODES else None
        if seed_row and (f.get("last_enriched") or "")[:10] > (seed_row.get("since") or "")[:10]:
            # ...and values that a v4.2.1 daily / rescore run already put back from the seed are taken out again
            # (also from the previous record, which is this same record in daily / rescore runs)
            if f.get("perf_carried_since") == (seed_row.get("since") or "")[:10]:
                for k in PERF_CARRY_KEYS:
                    f.pop(k, None)
                f.pop("perf_carried_since", None)
                carry_prev = None
            seed_row = None
        carry_perf(f, carry_prev, seed_row, today_iso)
        drop_impossible_periods(f, today or today_ict())
        f.setdefault("first_seen", today_iso)

        # v4.0.6: TER 0.00% from SEC means "no fee table for this class yet", not a free fund (before overrides,
        # so a manual TER can still fill the gap)
        t = f.get("ter_pct")
        if t is not None and float(t) <= 0:
            f["ter_pct"] = None
            f["ter_reported_zero"] = True
        elif t is not None:
            f.pop("ter_reported_zero", None)

        ov_code = overrides.match(f.get("proj_id"), f.get("sec_fund_class_name"), f.get("code"))
        if not ov_code and f.get("pinned_as") in overrides.funds:
            ov_code = f["pinned_as"]
        if ov_code:
            apply_override(f, ov_code, overrides)

        # Reclassify physical gold commodity feeders out of THAI_GLOBAL_BOND unless manually overridden
        has_manual_cat = bool(ov_code and overrides.funds.get(ov_code, {}).get("category"))
        if gold_enabled and not has_manual_cat and f.get("asset_type") != "EQUITY":
            if is_gold_commodity_text(_fund_haystack(f), rules):
                f["category"] = "GOLD_SATELLITE"
        if not has_manual_cat and f.get("category") in ("GLOBAL_US_INDEX", "REGIONAL_INDEX"):
            f["category"] = index_category(f, rules)

        if f.get("pinned_as") not in pins.codes:      # v4.7.4: removed from portfolio.json -> no longer a portfolio fund
            f.pop("pinned_as", None)
        pin = f.get("pinned_as") or pins.match(f.get("proj_id"), f.get("sec_fund_class_name"), f.get("code"))
        if not pin and f.get("override_key") in pins.codes:
            pin = f["override_key"]
        f["in_portfolio"] = bool(pin)
        if pin:
            f["pinned_as"] = pin
        f.setdefault("amc", "")
        f.setdefault("category", "UNCLASSIFIED")
        f.setdefault("share_class", "OTHER")
        f["official_url"] = sanitize_url(f.get("official_url"))
        f["factsheet_url"] = sanitize_url(f.get("factsheet_url"))
        f["factsheet_pdf_url"] = sanitize_url(f.get("factsheet_pdf_url"))
        fix_fund_links(f)
        f["peer_bucket"] = compute_peer_bucket(f, rules)
        f["sync_mode_src"] = mode
        f["last_updated"] = today_iso

        if mode in LIVE_MODES:
            nav_txt = f"NAV {f.get('nav_date')}" if f.get("nav_date") else "ยังไม่มี NAV"
            stale = " (ค่าเดิม)" if f.get("nav_stale") else ""
            manual = " + กรอกเอง" if f.get("override_key") else ""
            f["data_status"] = f"SEC API v2 ({nav_txt}{stale}){manual}"
        else:
            f["data_status"] = "Baseline กรอกเอง (manual_overrides.json) — รอซิงก์ SEC API"
        out.append(f)

    compute_overlaps(out, rules)  # Gate 10

    excl_classes = set(rules.get("scope", {}).get("exclude_share_classes", []))
    kept = []
    for f in out:
        if f.get("share_class") in ("ThaiESG", "ThaiESGX") and is_dividend_class_code(f.get("code")):
            f["share_class"] = "D-Class"
        if f.get("share_class") in excl_classes and not f.get("in_portfolio"):
            continue      # e.g. dividend classes discovered by an older rule set
        # v4.2.2: special classes admitted by the v4.1.0 currency-tag rule (-UH-I, -UH-P, -UH-S, MYRFIUH-C ...)
        # (classes let in by the class-detail wording, e.g. PRINCIPAL MYRFIUH-C, leave at the next discover run)
        if f.get("share_class") == "General" and (f.get("project_class_count") or 1) > 1 and not f.get("in_portfolio") \
                and currency_class_rule(f.get("code"), f.get("proj_abbr_name")) == "OTHER":
            continue
        # v4.3.0: non-retail classes admitted by older rules (-C(A), -Z(A), -IA, -PA, RMF -P ...)
        if (f.get("project_class_count") or 1) > 1 and not f.get("in_portfolio") \
                and is_non_retail_class(f.get("code"), f.get("proj_abbr_name")):
            continue
        if is_special_channel_class(f.get("code"), f.get("proj_abbr_name")):
            f["special_channel"] = True
        else:
            f.pop("special_channel", None)
        kept.append(f)
    out[:] = kept
    apply_ter_estimates(out)
    for f in out:
        f["peer_bucket"] = compute_peer_bucket(f, rules)
        f["fx_class"] = fx_class_of(f)
    compute_mdd_peers(out, rules, today or today_ict())
    for f in out:
        score_12_gates(f, rules)
        evaluate_eligibility(f, rules)

    compute_quality_scores(out, rules, today or today_ict())

    cat_order = {c: i for i, c in enumerate(rules["scope"]["included_categories"])}
    out.sort(key=lambda f: (
        not f["in_portfolio"],
        cat_order.get(f["category"], 99),
        VERDICT_ORDER.get(f.get("verdict"), 9),
        -(f["quality_score"] if f["quality_score"] is not None else -1),
        f["code"],
    ))
    return out


# ---------------------------------------------------------------------------
# Sanity guards
# ---------------------------------------------------------------------------
def check_sanity(funds, stats, prev_funds, prev_mode, pins, rules):
    g = rules["sec_api"].get("guards", {})
    problems = []
    if not funds:
        problems.append("ได้ 0 กองจาก SEC API")
    if g.get("require_all_portfolio_funds", True):
        found = {f.get("pinned_as") for f in funds if f.get("in_portfolio")}
        missing = [p for p in pins.codes if p not in found]
        if missing:
            amb = stats.get("pinned_ambiguous", {})
            detail = "; ".join(f"{p} (คลาสที่เจอ: {', '.join(amb[p])})" if p in amb else p for p in missing)
            problems.append(f"หา กองในพอร์ต ไม่เจอ: {detail} — เพิ่ม aliases/sec_proj_id ใน config/manual_overrides.json")
    ratio = g.get("min_keep_ratio_vs_previous", 0.6)
    if prev_mode in LIVE_MODES and prev_funds and len(funds) < ratio * len(prev_funds):
        problems.append(f"จำนวนกองลดลงผิดปกติ {len(prev_funds)} -> {len(funds)} (< {ratio:.0%})")
    proj = stats.get("projects") or 0
    err = stats.get("projects_with_errors") or 0
    max_err = g.get("max_project_error_ratio", 0.2)
    if proj and err / proj > max_err:
        problems.append(f"เรียก API ล้มเหลว {err}/{proj} โครงการ (> {max_err:.0%}) ตัวอย่าง: {stats.get('errors_sample')}")
    # v4.12.2: dozens of funds do not fail on the same evening (normal days: 0-5) — that is broken input, not news
    if prev_mode in LIVE_MODES:
        was = {f.get("uid"): f.get("verdict") for f in prev_funds}
        fell = [f["code"] for f in funds if f.get("verdict") == "HARD_FAIL" and was.get(f.get("uid")) not in (None, "HARD_FAIL")]
        limit = max(10, g.get("max_new_hard_fail_ratio", 0.03) * len(funds))
        if len(fell) > limit:
            problems.append(f"กองไม่ผ่านเกณฑ์พร้อมกันผิดปกติ {len(fell)} กอง (> {limit:.0f}) ตัวอย่าง: {', '.join(fell[:5])}")
    return problems


# ---------------------------------------------------------------------------
# Changelog (daily flow)
# ---------------------------------------------------------------------------
def quality_text(f):
    q, conf = f.get("quality_score"), f.get("data_confidence_pct")
    if q is None:
        return f"ยังไม่มีคะแนน ({f.get('verdict')})"
    return f"คุณภาพ {q:.0f}/100 (ข้อมูล {conf or 0}%) {f.get('verdict')}"


# ---------------------------------------------------------------------------
# Structural signals for the "Structural News" tab — raw SEC Open Data fields only (never our own scoring)
# ---------------------------------------------------------------------------
SIGNALS_KEEP_DAYS = 180
SIGNALS_KEEP_MAX = 400
SEC_FUND_SEARCH_URL = "https://www.sec.or.th/TH/Pages/FundSearch.aspx"
GENERIC_HOMEPAGES = {"https://secopendata.sec.or.th", "https://secopendata.sec.or.th/", "https://www.sec.or.th", "https://www.sec.or.th/"}


def fund_lookup_url(code):
    """Per-fund public page that opens for any Thai fund code (used when SEC has no AMC link for the class)."""
    return "https://www.finnomena.com/fund/" + urllib.parse.quote(str(code or "").strip(), safe="()-")


def fix_fund_links(f):
    """v4.3.0: SCBAM's SEC links point at /fund-doc/prospectus/<CODE>.pdf, which returns 404 — SCBAM publishes the
    fact sheet as /fund-doc/summary-prospectus/<CODE>_SUM.pdf. Funds with no AMC link used to get the SEC open-data
    home page; they now get a per-fund page."""
    for k in ("factsheet_url", "factsheet_pdf_url", "official_url"):
        u = f.get(k)
        if u:
            m = re.match(r"(https?://www\.scbam\.com/medias/fund-doc)/prospectus/([^/]+?)\.pdf$", u, re.I)
            if m:
                f[k] = f"{m.group(1)}/summary-prospectus/{m.group(2)}_SUM.pdf"
        if (f.get(k) or "").rstrip("/") + "/" in {h.rstrip("/") + "/" for h in GENERIC_HOMEPAGES}:
            f[k] = None
    if not f.get("official_url"):
        f["official_url"] = f.get("factsheet_url") or fund_lookup_url(f.get("code"))
        f["official_url_is_lookup"] = not f.get("factsheet_url")
    else:
        f.pop("official_url_is_lookup", None)
    if not f.get("factsheet_url"):
        f["factsheet_url"] = f["official_url"]
_ENDED_STATUS = {"CANCELED", "CANCELLED", "LIQUIDATED", "EXPIRED", "DISSOLVED", "TERMINATED"}


def _pct(v):
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def detect_structural_signals(prev_funds, new_funds, today=None):
    """Compare the previous and the new universe and report structural changes that SEC data shows:
    master fund, fund status / term, dividend policy, FX-hedging policy, investment policy, TER / front-end fee,
    newly registered funds and AUM falling under the SEC 50 MB floor. Only fields known on BOTH sides count,
    so missing data never creates a fake 'change'."""
    today = today or today_ict()
    day = today.strftime("%Y%m%d")
    prev_by_uid = {f.get("uid"): f for f in prev_funds if f.get("uid")}
    prev_by_code = {norm_code(f.get("code")): f for f in prev_funds}
    port_profiles = {f.get("overlap_profile") for f in new_funds if f.get("in_portfolio") and f.get("overlap_profile")}
    out = []

    def relevance(f):
        if f.get("in_portfolio"):
            return "PORTFOLIO"
        if f.get("overlap_profile") and f.get("overlap_profile") in port_profiles:
            return "RELATED"
        return "RADAR"

    def sig(stype, f, title, summary, impact, old=None, new=None):
        uid = f.get("uid") or norm_code(f.get("code"))
        out.append({
            "id": f"sig-{stype.lower()}-{norm_code(uid)}-{day}", "date": today.isoformat(), "type": stype,
            "category": "SEC_DATA", "source": "SEC Open Data API (ข้อมูลกองทุน)",
            "code": f.get("code"), "uid": f.get("uid"), "amc": f.get("amc"), "fund_category": f.get("category"),
            "in_portfolio": bool(f.get("in_portfolio")), "relevance": relevance(f),
            "title": title, "summary": summary, "impact": impact,
            "old": old, "new": new, "url": f.get("official_url") or SEC_FUND_SEARCH_URL,
        })

    recent_cut = (today - datetime.timedelta(days=120)).isoformat()
    for f in new_funds:
        code = f.get("code") or "?"
        old = prev_by_uid.get(f.get("uid")) or prev_by_code.get(norm_code(code))
        if old is None:
            rd = (f.get("regis_date") or "")[:10]
            if rd and rd >= recent_cut:
                sig("NEW_FUND", f, f"กองทุนเปิดใหม่: {code}",
                    f"จดทะเบียน {rd} · {f.get('amc') or ''} · หมวด {f.get('category')} ({f.get('share_class')})",
                    "ทางเลือกใหม่ในหมวดนี้ — กองใหม่ยังไม่มีประวัติผลตอบแทน/TD จึงมักขึ้น 'ข้อมูลไม่พอ' ช่วงแรก", None, rd)
            continue
        mf, omf = f.get("master_fund_sec"), old.get("master_fund_sec")
        if mf and omf and norm_code(mf) != norm_code(omf):
            sig("MASTER_CHANGE", f, f"เปลี่ยน Master Fund: {code}", f"จาก {omf} → {mf}",
                "เปลี่ยนสินทรัพย์ที่ลงทุนจริง — ตรวจ Fact Sheet ดัชนี/ค่าเงิน/ค่าธรรมเนียม และใช้แผน 1-2-3", omf, mf)
        st, ost = (f.get("fund_status") or "").strip(), (old.get("fund_status") or "").strip()
        if st and ost and st != ost:
            ended = st.upper() in _ENDED_STATUS
            sig("STATUS_CHANGE", f, f"{'กองทุนเลิก/ยกเลิก' if ended else 'สถานะกองทุนเปลี่ยน'}: {code}", f"สถานะ SEC: {ost} → {st}",
                "ถ้าถืออยู่ ต้องย้ายเงินตามแผน 1-2-3 ทันที" if ended else "ตรวจประกาศ บลจ. ว่ามีผลต่อการซื้อขายหรือไม่", ost, st)
        tf, otf = (f.get("proj_term_flag") or "").upper(), (old.get("proj_term_flag") or "").upper()
        if tf and otf and tf != otf:
            sig("TERM_CHANGE", f, f"เปลี่ยนเงื่อนไขอายุโครงการ: {code}", f"Term flag: {otf} → {tf}",
                "กองกำหนดอายุโครงการไม่เหมาะกับ DCA ระยะยาว", otf, tf)
        dv, odv = (f.get("dividend_policy") or "").upper(), (old.get("dividend_policy") or "").upper()
        if dv in ("Y", "N") and odv in ("Y", "N") and dv != odv:
            sig("DIVIDEND_CHANGE", f, f"เปลี่ยนนโยบายปันผล: {code}",
                f"{'ไม่จ่าย → จ่ายปันผล' if dv == 'Y' else 'จ่าย → ไม่จ่ายปันผล'}",
                "จ่ายปันผล = ภาษีหัก ณ ที่จ่าย 10% (ด่านโครงสร้าง)" if dv == "Y" else "ไม่จ่ายปันผลแล้ว — ผ่านด่านภาษีปันผล", odv, dv)
        fx, ofx = (f.get("fx_policy_sec") or "").strip(), (old.get("fx_policy_sec") or "").strip()
        if fx and ofx and norm_code(fx) != norm_code(ofx):
            sig("FX_POLICY_CHANGE", f, f"เปลี่ยนนโยบายป้องกันค่าเงิน: {code}", f"จาก '{ofx}' → '{fx}'",
                "ตรวจว่ายังตรงกับสัดส่วน hedge ที่ต้องการ (ตราสารหนี้ต่างประเทศต้อง hedge)", ofx, fx)
        pd_, opd = (f.get("policy_desc") or "").strip(), (old.get("policy_desc") or "").strip()
        if pd_ and opd and pd_ != opd:
            sig("POLICY_CHANGE", f, f"เปลี่ยนนโยบายการลงทุน: {code}", f"จาก '{opd}' → '{pd_}'",
                "ประเภทสินทรัพย์เปลี่ยน — ตรวจว่ายังอยู่ถูกหมวดในพอร์ต", opd, pd_)
        ter, oter = _pct(f.get("ter_pct")), _pct(old.get("ter_pct"))
        if ter and oter and ter > 0 and oter > 0 and abs(ter - oter) >= 0.10:
            up = ter > oter
            sig("FEE_UP" if up else "FEE_DOWN", f, f"ค่าธรรมเนียมรวม (TER) {'เพิ่มขึ้น' if up else 'ลดลง'}: {code}",
                f"TER {oter:.2f}% → {ter:.2f}% ({ter - oter:+.2f})",
                "ต้นทุนรวมต่อปีเปลี่ยน → คะแนนคุณภาพมิติต้นทุนเปลี่ยนตาม", round(oter, 4), round(ter, 4))
        fe, ofe = _pct(f.get("frontend_fee_pct")), _pct(old.get("frontend_fee_pct"))
        if fe is not None and ofe is not None and abs(fe - ofe) >= 0.10:
            up = fe > ofe
            sig("FRONTEND_FEE_UP" if up else "FRONTEND_FEE_DOWN", f, f"ค่าธรรมเนียมขาย (Front-end) {'เพิ่มขึ้น' if up else 'ลดลง'}: {code}",
                f"Front-end {ofe:.2f}% → {fe:.2f}%", "กระทบต้นทุน DCA ทุกงวด", round(ofe, 4), round(fe, 4))
        aum, oaum = _pct(f.get("aum_thb_m")), _pct(old.get("aum_thb_m"))
        if aum is not None and oaum is not None and aum < 50 <= oaum:
            sig("AUM_FLOOR", f, f"AUM ต่ำกว่า 50 ลบ.: {code}", f"AUM {oaum:,.1f} → {aum:,.1f} ลบ.",
                "ต่ำกว่าเกณฑ์ที่ ก.ล.ต. อาจสั่งเลิกกอง — เตรียมแผนย้ายเงิน", round(oaum, 2), round(aum, 2))
    return out


def merge_signals(new_items, prev_doc, today=None):
    today = today or today_ict()
    cut = (today - datetime.timedelta(days=SIGNALS_KEEP_DAYS)).isoformat()
    seen, items = set(), []
    for it in list(new_items) + list((prev_doc or {}).get("items") or []):
        if not it.get("id") or it["id"] in seen or (it.get("date") or "") < cut:
            continue
        seen.add(it["id"])
        items.append(it)
    rel = {"PORTFOLIO": 0, "RELATED": 1, "RADAR": 2}
    # newest first; within the same day: portfolio, then related, then the rest of the radar
    items.sort(key=lambda x: (x.get("date") or "", -rel.get(x.get("relevance"), 3)), reverse=True)
    return items[:SIGNALS_KEEP_MAX]


SCORE_DIM_TH = {"cost": "ต้นทุนรวม", "td": "TD", "mdd": "MDD 5 ปี", "peer_ret": "ผลตอบแทนเทียบกลุ่ม", "aum": "AUM"}


def explain_score_move(f, old, neutral=50.0, min_pts=3.0, date_s=None):
    """v4.7.3: why did the Quality Score move between two runs? Reporting only — the formula is unchanged.
    Each dimension contributes (score_new - score_old) x weight / total weight, with a missing score counted as
    `neutral` exactly like compute_quality_scores, so the drivers add up to the move."""
    q_new, q_old = (f or {}).get("quality_score"), (old or {}).get("quality_score")
    if q_new is None or q_old is None:
        return None
    delta = round(float(q_new) - float(q_old), 1)
    if abs(delta) < float(min_pts):
        return None
    nb, ob = f.get("quality_breakdown") or {}, old.get("quality_breakdown") or {}
    total_w = sum(int(e.get("weight") or 0) for e in nb.values()) or 100
    drivers = []
    for dim, e in nb.items():
        if not ob:
            break
        o = ob.get(dim) or {}
        s_new = e.get("score") if e.get("score") is not None else neutral
        s_old = o.get("score") if o.get("score") is not None else neutral
        pts = round((float(s_new) - float(s_old)) * int(e.get("weight") or 0) / total_w, 1)
        counted_changed = (e.get("score") is None) != (o.get("score") is None)
        if abs(pts) >= 0.1 or counted_changed:
            drivers.append({"dim": dim, "pts": pts, "score_from": o.get("score"), "score_to": e.get("score"),
                            "status_from": o.get("status"), "status_to": e.get("status"),
                            "raw_from": o.get("raw"), "raw_to": e.get("raw"), "method": e.get("method"),
                            "peer_median": e.get("peer_median")})
    drivers.sort(key=lambda d: -abs(d["pts"]))
    return {"date": date_s or today_ict().isoformat(), "from": q_old, "to": q_new, "delta": delta,
            "verdict_from": old.get("verdict"), "verdict_to": f.get("verdict"), "drivers": drivers[:5]}


def _move_raw(dim, v, method=None):
    if v is None:
        return "-"
    v = float(v)
    if dim == "aum":
        return f"{v:,.0f} ลบ."
    if dim == "peer_ret" and method == "percentile":
        return f"อันดับ {v:.0f}%"
    return f"{v:+.2f}%" if dim in ("td", "peer_ret") else f"{v:.2f}%"


def move_driver_text(d):
    lab = SCORE_DIM_TH.get(d.get("dim"), d.get("dim"))
    if d.get("score_from") is None and d.get("score_to") is not None:
        head = f"{lab} เริ่มนับ"
    elif d.get("score_from") is not None and d.get("score_to") is None:
        head = f"{lab} ไม่มีข้อมูล (นับเป็นกลาง)"
    else:
        head = lab
    rf, rt = d.get("raw_from"), d.get("raw_to")
    raw = (_move_raw(d["dim"], rt, d.get("method")) if rf is None or rf == rt
           else f"{_move_raw(d['dim'], rf, d.get('method'))} → {_move_raw(d['dim'], rt, d.get('method'))}")
    med = f" (ค่ากลางกลุ่ม {float(d['peer_median']):.2f}%)" if d.get("dim") == "mdd" and d.get("peer_median") is not None else ""
    return f"{head}: {raw}{med} ({float(d.get('pts') or 0):+.1f} คะแนน)"


def move_reason_text(mv, n=2):
    return " · ".join(move_driver_text(d) for d in (mv.get("drivers") or [])[:n])


def attach_score_moves(new_funds, prev_funds, rules, today=None):
    """v4.7.3: store a `score_move` on every fund whose Quality Score moved >= score_move_alert_pts since the previous
    live run, and keep it for score_move_keep_days so the web can list recent moves. Returns the number of new moves."""
    today = today or today_ict()
    q = rules.get("quality_score_v4") or {}
    min_pts = float(q.get("score_move_alert_pts", 3.0))
    keep = int(q.get("score_move_keep_days", 14))
    neutral = float(q.get("missing_dimension_score", DEFAULT_QUALITY_V4["missing_dimension_score"]))
    cut = (today - datetime.timedelta(days=keep)).isoformat()
    by_key = {(f.get("uid") or norm_code(f.get("code"))): f for f in prev_funds or []}
    by_norm = {norm_code(f.get("code")): f for f in prev_funds or []}
    n = 0
    for f in new_funds:
        old = by_key.get(f.get("uid") or norm_code(f.get("code"))) or by_norm.get(norm_code(f.get("code")))
        mv = explain_score_move(f, old, neutral, min_pts, today.isoformat()) if old else None
        if mv:
            f["score_move"] = mv
            n += 1
        elif old and str((old.get("score_move") or {}).get("date") or "") >= cut:
            f["score_move"] = old["score_move"]
        else:
            f.pop("score_move", None)
    return n


def generate_changelog(prev_funds, new_funds, prev_changelog, run_mode, prev_mode, stats=None,
                       schema_changed=False):
    now_s = now_ict_str()
    day = now_ict().strftime("%Y%m%d")
    events = []

    def ev(etype, f, title, detail, key=None):
        code = f.get("code", "AUTO-RADAR") if f else "AUTO-RADAR"
        events.append({
            "id": f"evt-{etype.lower()}-{key or norm_code(code)}-{day}",
            "timestamp": now_s, "type": etype, "code": code,
            "amc": (f or {}).get("amc", "SEC Open Data"),
            "category": (f or {}).get("category", "SYSTEM"),
            "title": title, "detail": detail,
        })

    switching_to_live = run_mode in LIVE_MODES and prev_mode not in LIVE_MODES
    bootstrap = not prev_funds or switching_to_live

    if schema_changed and prev_funds and not switching_to_live:
        title, detail = UPGRADE_NOTES.get(SCHEMA_VERSION, (f"อัปเกรดระบบเป็น {SCHEMA_VERSION}", "คะแนนอาจเปลี่ยนจากการอัปเกรดเกณฑ์"))
        vc = {v: sum(1 for f in new_funds if f.get("verdict") == v) for v in VERDICT_ORDER}
        ev("SYSTEM_SYNC", None, title,
           f"{detail} | ผ่าน {vc['PASS']} · เฝ้าระวัง {vc['CAUTION']} · ข้อมูลไม่พอ {vc['INCOMPLETE']} · "
           f"ไม่ผ่านด่านโครงสร้าง {vc['HARD_FAIL']} (จาก {len(new_funds)} กอง)",
           key=f"schema-{norm_code(SCHEMA_VERSION)}")
    elif bootstrap:
        radar = sorted([f for f in new_funds if not f.get("in_portfolio")],
                       key=lambda f: (VERDICT_ORDER.get(f.get("verdict"), 9), -(f.get("quality_score") or -1), f["code"]))
        for f in radar[:15]:
            ev("NEW_FUND", f, f"พบกองทุนในขอบเขต Auto-Radar: {f['code']}",
               f"หมวด {f['category']} ({f['share_class']}) — {quality_text(f)}")
        n_port = sum(1 for f in new_funds if f.get("in_portfolio"))
        title = ("สลับเป็นข้อมูลจริงจาก SEC API v2" if switching_to_live
                 else f"เริ่มต้นระบบ Auto-Discovery ({run_mode.upper()})")
        extra = f" | สแกน {stats.get('profiles_seen')} คลาส" if stats and stats.get("profiles_seen") else ""
        ev("SYSTEM_SYNC", None, title,
           f"โหลด {len(new_funds)} กองทุน (ในพอร์ต {n_port}){extra} — เกณฑ์ v4.0.1 (ด่านโครงสร้าง + คะแนนคุณภาพ)", key=run_mode)
    else:
        def key_of(f):
            return f.get("uid") or norm_code(f.get("code"))
        prev_map = {key_of(f): f for f in prev_funds}
        prev_norm = {norm_code(f.get("code")): f for f in prev_funds}
        new_keys = set()
        new_count = 0
        for f in new_funds:
            k = key_of(f)
            new_keys.add(k)
            old = prev_map.get(k) or prev_norm.get(norm_code(f.get("code")))
            code = f["code"]
            if old is None:
                new_count += 1
                if new_count <= 30:
                    rd = f.get("regis_date") or ""
                    recent = bool(rd) and rd >= (now_ict().date() - datetime.timedelta(days=120)).isoformat()
                    title = (f"กองทุนเปิดใหม่ (จดทะเบียน {rd}): {code}" if recent
                             else f"เพิ่มเข้าเรดาร์ (สแกนครบตามรอบ): {code}")
                    ev("NEW_FUND", f, title, f"{f['category']} / {f['share_class']} — {quality_text(f)}")
                continue
            mine = bool(f.get("in_portfolio"))
            alert = "WATCH" if mine else "RADAR_INFO"     # alerts are for what you hold; the rest is radar news
            q_new, q_old = f.get("quality_score"), old.get("quality_score")
            v_new, v_old = f.get("verdict"), old.get("verdict")
            mv = f.get("score_move") if (f.get("score_move") or {}).get("date") == now_ict().date().isoformat() else None
            if mine and mv:
                # v4.7.3: held funds alert from score_move_alert_pts (was a fixed 10 points) and say why
                why = move_reason_text(mv)
                ev("SCORE_UP" if mv["delta"] > 0 else "WATCH", f, f"คะแนนคุณภาพเปลี่ยน (กองในพอร์ต): {code}",
                   f"{float(mv['from']):.1f} → {float(mv['to']):.1f} ({mv['delta']:+.1f}, {v_new})" + (f" — {why}" if why else ""))
            elif mine and q_new is not None and q_old is not None and abs(q_new - q_old) >= 10:
                ev("SCORE_UP" if q_new > q_old else "WATCH", f, f"คะแนนคุณภาพเปลี่ยน (กองในพอร์ต): {code}",
                   f"จาก {q_old:.0f} เป็น {q_new:.0f} ({v_new})")
            elif not mine and {v_new, v_old} == {"PASS", "CAUTION"}:
                # radar funds: only a PASS <-> CAUTION flip is news (peer re-ranking alone is noise)
                ev("SCORE_UP" if v_new == "PASS" else "RADAR_INFO", f, f"ผลประเมินเปลี่ยน: {code}",
                   f"{v_old} → {v_new} (คะแนนคุณภาพ {q_old if q_old is None else round(q_old)} → "
                   f"{q_new if q_new is None else round(q_new)})", key=f"v-{norm_code(code)}")
            if v_new == "HARD_FAIL" and v_old != "HARD_FAIL":
                reasons = f.get("hard_fail_reasons") or [g["name"] for g in f["gates"] if g["status"] == "HARD_FAIL"]
                ev(alert, f, f"{'[HARD-FAIL] ' if mine else 'ไม่ผ่านด่านโครงสร้าง: '}{code}",
                   f"ไม่ผ่าน: {', '.join(reasons)}{' — เปิดแผน 1-2-3' if mine else ''}", key=f"hf-{norm_code(code)}")
            aum, old_aum = f.get("aum_thb_m"), old.get("aum_thb_m")
            if aum is not None and aum < 50 and (old_aum is None or old_aum >= 50):
                ev(alert, f, f"{'[HARD-FAIL] ' if mine else ''}AUM ต่ำกว่าเกณฑ์เลิกกอง ก.ล.ต.: {code}",
                   f"AUM เหลือ {aum:,.1f} ลบ. (< 50 ลบ.){' — เปิดแผน 1-2-3 รับมือ Hard-Fail ทันที' if mine else ''}",
                   key=f"aum50-{norm_code(code)}")
            elif mine and aum is not None and aum < 300 and (old_aum is None or old_aum >= 300):
                ev("WATCH", f, f"แจ้งเตือนขนาดกองทุน (AUM): {code}",
                   f"AUM ลดลงมาอยู่ที่ {aum:,.1f} ลบ. (ต่ำกว่าเกณฑ์เฝ้าระวัง 300 ลบ.)", key=f"aum300-{norm_code(code)}")
            mf, old_mf = f.get("master_fund_sec"), old.get("master_fund_sec")
            if mf and old_mf and norm_code(mf) != norm_code(old_mf):
                ev(alert, f, f"[เปลี่ยน MASTER] {code}",
                   f"เปลี่ยนจาก {old_mf} เป็น {mf} — ตรวจสอบ Fact Sheet ดัชนี/ค่าเงิน/ค่าธรรมเนียม"
                   f"{' และใช้แผน 1-2-3' if mine else ''}", key=f"mf-{norm_code(code)}")
        if new_count > 30:
            ev("NEW_FUND", None, f"และกองทุนใหม่อีก {new_count - 30} กอง", "ดูทั้งหมดในแท็บ Screener", key="more-new")
        removed = [f for f in prev_funds if key_of(f) not in new_keys
                   and norm_code(f.get("code")) not in {norm_code(x.get("code")) for x in new_funds}]
        if removed:
            ev("WATCH", None, f"กองทุนหลุดขอบเขต {len(removed)} กอง",
               ", ".join(f["code"] for f in removed[:10]) + (" …" if len(removed) > 10 else ""), key="removed")

    seen = set()
    merged = []
    mine_codes = {norm_code(f.get("code")) for f in new_funds if f.get("in_portfolio")}
    for e in events + [migrate_changelog_entry(x, mine_codes) for x in (prev_changelog or [])]:
        if e.get("id") in seen:
            continue
        seen.add(e.get("id"))
        merged.append(e)
    return merged[:CHANGELOG_KEEP]


def migrate_changelog_entry(e, mine_codes):
    """v4.0.11: older runs labelled every master change '[HARD-FAIL]' and alerted on any radar fund's score move."""
    e = dict(e)
    mine = norm_code(e.get("code")) in mine_codes
    title = e.get("title") or ""
    if title.startswith("[HARD-FAIL] ตรวจพบการเปลี่ยน Master Fund:"):
        e["title"] = "[เปลี่ยน MASTER] " + title.split(":", 1)[1].strip()
        if not mine:
            e["type"] = "RADAR_INFO"
    elif not mine and e.get("type") == "WATCH" and (title.startswith("คะแนนคุณภาพเปลี่ยน") or title.startswith("[HARD-FAIL]")
                                                    or title.startswith("แจ้งเตือนขนาดกองทุน (AUM)")):
        e["type"] = "RADAR_INFO"
    elif not mine and e.get("type") == "SCORE_UP" and title.startswith("คะแนนคุณภาพเปลี่ยน"):
        e["type"] = "RADAR_INFO"
    return e


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def load_dotenv():
    """Local convenience only: read ROOT/.env (gitignored). Never overrides real env vars."""
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


SNAPSHOT_FIELDS = ("code", "proj_id", "category", "share_class", "fx_class", "verdict", "quality_score",
                   "data_confidence_pct", "all_in_cost_pct", "ter_pct", "master_ter_pct", "td_pct", "max_dd_5y_pct",
                   "aum_thb_m", "nav", "nav_date", "overlap_profile")


def write_monthly_snapshot(data_dir: Path, payload: dict, today=None):
    """v4.4.2: first live run of each month keeps data/snapshots/universe_YYYY-MM.json — what the screener said at that
    time, so the Quality Score can later be checked against returns that came after it (no look-ahead).
    Existing files are never rewritten. Returns the path written, or None."""
    today = today or today_ict()
    path = data_dir / "snapshots" / f"universe_{today.strftime('%Y-%m')}.json"
    if path.exists():
        return None
    doc = {
        "month": today.strftime("%Y-%m"),
        "created_at": now_ict_str(),
        "schema_version": payload.get("schema_version"),
        "last_sync": payload.get("last_sync"),
        "fields": list(SNAPSHOT_FIELDS),
        "funds": [{**{k: f.get(k) for k in SNAPSHOT_FIELDS},
                   "quality_parts": {d: e.get("score") for d, e in (f.get("quality_breakdown") or {}).items() if isinstance(e, dict)} or None,
                   "v5_score": (f.get("v5") or {}).get("score"), "v5_verdict": (f.get("v5") or {}).get("verdict")}
                  for f in payload.get("funds") or []],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"))
            fh.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return path


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # Windows console safety
        except Exception:
            pass
    load_dotenv()
    parser = argparse.ArgumentParser(description="Thai Fund 12-Gate Auto-Discovery & Sync (SEC API v2)")
    parser.add_argument("--mode", choices=["discover", "daily", "demo", "rescore"], default="demo")
    parser.add_argument("--force", action="store_true", help="ข้าม sanity guard / ยอมเขียนทับข้อมูลจริงด้วย demo")
    parser.add_argument("--dry-run", action="store_true", help="คำนวณแต่ไม่เขียนไฟล์")
    parser.add_argument("--limit", type=int, default=None, help="จำกัดจำนวนกองนอกพอร์ต (ทดสอบ)")
    parser.add_argument("--data-dir", default=str(DATA_DIR))
    parser.add_argument("--delay", type=float, default=None, help="หน่วงระหว่าง request (วินาที) แทนค่าใน config")
    args = parser.parse_args()

    data_dir = Path(args.data_dir)
    rules = load_json(CONFIG_DIR / "radar_rules.json")
    portfolio = load_json(CONFIG_DIR / "portfolio.json", default={})
    overrides = Overrides(load_json(CONFIG_DIR / "manual_overrides.json", default={}))
    pins = Pins(portfolio, overrides)

    prev_doc = load_json(data_dir / "universe.json", default={}) or {}
    prev_funds = prev_doc.get("funds", [])
    prev_mode = prev_doc.get("sync_mode")
    prev_changelog = load_json(data_dir / "changelog.json", default=[]) or []
    prev_by_uid = {f["uid"]: f for f in prev_funds if f.get("uid")}
    prev_by_norm = {norm_code(f.get("code")): f for f in prev_funds}
    today = today_ict()
    today_iso = today.isoformat()

    api_key = os.environ.get("SEC_API_KEY", "").strip()
    api_key2 = os.environ.get("SEC_API_KEY_SECONDARY", "").strip() or None
    base_url = os.environ.get("SEC_API_BASE", "").strip() or rules["sec_api"].get("base_url", "https://api.sec.or.th")
    stats = {}

    if args.mode == "rescore":
        if not prev_funds:
            print("[ERROR] --mode rescore ต้องมีข้อมูลเดิมใน data/universe.json", file=sys.stderr)
            sys.exit(3)
        funds = [dict(f) for f in prev_funds]
        effective = prev_mode if prev_mode in LIVE_MODES else "rescore"
        stats = prev_doc.get("stats") or {}
    elif args.mode == "demo" or not api_key:
        if args.mode != "demo":
            if prev_mode in LIVE_MODES and not args.force:
                print(f"[ERROR] ไม่พบ SEC_API_KEY แต่ data/universe.json เป็นข้อมูลจริง (sync_mode={prev_mode}) — "
                      "ไม่เขียนทับด้วย demo. ตรวจ GitHub Secret หรือรันด้วย --force ถ้าตั้งใจ", file=sys.stderr)
                sys.exit(4)
            print("[INFO] ไม่พบ SEC_API_KEY — รันโหมด demo (baseline จาก manual_overrides.json)")
        funds = build_demo(overrides, today_iso)
        effective = "demo"
    else:
        api = SecApi(api_key, base_url=base_url, secondary_key=api_key2,
                     delay_sec=args.delay if args.delay is not None else rules["sec_api"].get("request_delay_sec", 0.35),
                     max_retries=rules["sec_api"].get("max_retries", 4),
                     page_size=rules["sec_api"].get("page_size", 100))
        effective = args.mode
        nav_updates = {}
        try:
            live_prev = [f for f in prev_funds if prev_mode in LIVE_MODES]
            # v4.9.2: match against the funds already in universe.json, not only the ones pinned last run. Otherwise a
            # change to portfolio.json turns the next daily run into a full-market sweep for funds we already have.
            prev_pins = pinned_in(live_prev, pins)
            if args.mode == "daily" and live_prev and all(p in prev_pins for p in pins.codes):
                funds, stats = refresh_daily(api, rules, live_prev, today, nav_updates=nav_updates)
            else:
                if args.mode == "daily":
                    print(f"[INFO] ยังไม่มีข้อมูลของบางกองในพอร์ต ({', '.join(p for p in pins.codes if p not in prev_pins) or 'ยังไม่เคยซิงก์จริง'}) — สลับเป็น discover")
                    effective = "discover"
                funds, stats = discover(api, rules, pins, overrides, prev_by_uid if prev_mode in LIVE_MODES else {},
                                        today, limit=args.limit, nav_updates=nav_updates)
        except SecAuthError as e:
            print(f"[ERROR] {e}", file=sys.stderr)
            print("        -> ตรวจ key ที่ https://secopendata.sec.or.th (Profile > Subscriptions) แล้วอัปเดต GitHub Secret SEC_API_KEY",
                  file=sys.stderr)
            sys.exit(2)
        except SecApiError as e:
            print(f"[ERROR] SEC API ล้มเหลว — ไม่เขียนไฟล์ (ข้อมูลเดิมยังอยู่ครบ): {e}", file=sys.stderr)
            sys.exit(3)
        stats["api_calls"] = api.calls
        stats["api_errors"] = api.errors

    funds = finalize(funds, rules, overrides, pins, prev_by_uid, prev_by_norm, effective, today_iso, today=today,
                     perf_seed=load_perf_seed())

    import score_v5  # noqa: E402  (v4.7.4: next formula, calculated beside the frozen one)
    v5_mode = score_v5.attach_v5(funds, prev_funds, rules, load_json(data_dir / "nav_monthly_cache.json", default={}) or {}, today)
    print(f"[OK] formula v5: {v5_mode or 'off'}")

    if args.mode != "rescore" and effective in LIVE_MODES:
        problems = check_sanity(funds, stats, prev_funds, prev_mode, pins, rules)
        if problems:
            for p in problems:
                print(f"[GUARD] {p}", file=sys.stderr)
            if not args.force:
                print("[ERROR] ข้อมูลรอบนี้ไม่ผ่าน sanity guard — ไม่เขียนไฟล์ (ใช้ --force ถ้าตรวจแล้วว่าถูก)", file=sys.stderr)
                sys.exit(3)
            print("[WARN] --force: เขียนไฟล์ทั้งที่ guard ไม่ผ่าน", file=sys.stderr)

    if args.mode != "rescore" and effective in LIVE_MODES and prev_funds and prev_mode in LIVE_MODES:
        n_moves = attach_score_moves(funds, prev_funds, rules, today)
        print(f"[OK] score moves >= {(rules.get('quality_score_v4') or {}).get('score_move_alert_pts', 3.0)} pts: {n_moves}")
    elif args.mode != "rescore":
        for f in funds:
            f.pop("score_move", None)
    changelog = generate_changelog(prev_funds, funds, prev_changelog, effective, prev_mode, stats,
                                   schema_changed=bool(prev_doc) and prev_doc.get("schema_version") != SCHEMA_VERSION)
    data_source = (
        prev_doc.get("data_source") or "SEC Open Data API v2"
        if args.mode == "rescore"
        else ("SEC Open Data API v2" if effective in LIVE_MODES else "manual_overrides.json (demo)")
    )
    payload = {
        "schema_version": SCHEMA_VERSION,
        "framework": rules["framework"],
        "last_sync": prev_doc.get("last_sync") if args.mode == "rescore" and prev_doc.get("last_sync") else now_ict_str(),
        "sync_mode": effective,
        "data_source": data_source,
        "scope_categories": rules["scope"]["included_categories"],
        "total_funds": len(funds),
        "stats": stats or None,
        "funds": funds,
    }

    n_nodata = sum(f.get("score_nodata", 0) for f in funds)
    print(f"[OK] mode={effective} funds={len(funds)} portfolio={sum(1 for f in funds if f['in_portfolio'])} "
          f"NO_DATA gates={n_nodata} events={len(changelog)}"
          + (f" api_calls={stats.get('api_calls')}" if stats.get("api_calls") else ""))
    if stats.get("held_back"):
        print(f"[WARN] SEC ส่งข้อมูลไม่ครบ {stats['held_back']} กอง — ใช้ราคา/ขนาดกองล่าสุดที่เชื่อถือได้ไปก่อน")
    if stats.get("endpoint_hits"):
        print(f"     endpoint hits: {stats['endpoint_hits']}")
    if args.dry_run:
        print("[DRY-RUN] ไม่เขียนไฟล์")
        return
    save_json(data_dir / "universe.json", payload)
    save_json(data_dir / "changelog.json", changelog)
    if args.mode != "rescore" and effective in LIVE_MODES:
        snap = write_monthly_snapshot(data_dir, payload)
        if snap:
            print(f"[OK] monthly snapshot {snap.name}")
    # Structural signals (for the Structural News tab): only live runs compared with a previous live run
    if args.mode != "rescore" and effective in LIVE_MODES and prev_funds and prev_mode in LIVE_MODES:
        sig_path = data_dir / "structural_signals.json"
        prev_sig = load_json(sig_path, default={}) or {}
        new_sig = detect_structural_signals(prev_funds, funds, today)
        save_json(sig_path, {
            "schema_version": "1.0-structural-signals", "last_update": now_ict_str(),
            "note": "การเปลี่ยนแปลงเชิงโครงสร้างจาก SEC Open Data (เทียบกับรอบซิงก์ก่อนหน้า)",
            "items": merge_signals(new_sig, prev_sig, today),
        })
        print(f"     structural signals: {len(new_sig)} new "
              f"({sum(1 for x in new_sig if x['relevance'] != 'RADAR')} in/related to portfolio)")
    if args.mode != "rescore" and effective in LIVE_MODES and locals().get("nav_updates"):
        try:
            import build_quant_matrix as bqm  # noqa: E402
            cache_path = data_dir / "nav_monthly_cache.json"
            cache_doc = load_json(cache_path, default={"schema_version": bqm.CACHE_SCHEMA_VERSION, "projects": {}}) or {"projects": {}}
            for pid, rows in nav_updates.items():
                bqm.ingest_nav_rows_to_cache(cache_doc, pid, rows)
            save_json(cache_path, bqm._strip_cache_internal(cache_doc))
        except Exception as e:
            print(f"[WARN] nav_monthly_cache update skipped: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
