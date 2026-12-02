# Thai Fund 12-Gate Monitor & Auto-Radar (v4.0.3)

เว็บแอปติดตามพอร์ตและสแกนกองทุนรวมไทยอัตโนมัติด้วยเกณฑ์ **v2.8 Apple-to-Apple 12-Gate**
ทำงานแบบ Self-Updating ผ่าน GitHub Actions + **SEC Open Data API v2** + GitHub Pages (ฟรี ไม่มีค่าเซิร์ฟเวอร์)

## มีอะไรใหม่ใน v4.0.3 (หน้าเว็บอย่างเดียว ไม่เปลี่ยนข้อมูล)

- Combiner และ Quant X-Ray ย้ายไปอยู่แท็บของตัวเอง "3. Combiner & X-Ray" (แท็บอื่นเลื่อนเป็น 4–7)
- แก้กล่อง/ปุ่มสีขาวอ่อนบนธีมมืดที่อ่านตัวหนังสือไม่ออก (ผ่านการตรวจ contrast ทุกแท็บ)
- ชุดแนะนำ: กรอบสีฟ้า + "✓ ใช้อยู่" ย้ายตามชุดที่กด "ใช้ชุดนี้" จริง, กองที่ต่างจากชุดคุณภาพสูงสุดเป็นตัวสีฟ้า, ชุดแนะนำทั้ง 4 ไม่เปลี่ยนตามเมื่อสลับชุด
- Correlation Heatmap: ส่วน "อ่านผลชุดนี้" อัตโนมัติ + วิธีอ่านตาราง + คำอธิบายเมื่อชี้แต่ละช่อง

## มีอะไรใหม่ใน v4.0.2

- **ชุดแนะนำอัตโนมัติ 4 แบบ** ในแท็บพอร์ต (คุณภาพสูงสุด · ต้นทุนต่ำสุด · บลจ. เดียว · hedge/ไม่ hedge) วางเทียบกันพร้อม X-Ray จาก NAV จริง กด "ใช้ชุดนี้" หรือบันทึกเป็นชุด A/B ได้
- กฎ "ห้ามซ้อนเกิน 80%" ใช้เฉพาะฝั่งหุ้น/ทอง/กองผสม — กองตราสารหนี้ไทยสองช่อง (กันชน RMF + Thai ESG) ซ้อนกันได้
- กองรับไม้ต่อเมื่อ E-Class เต็มเพดาน: เลือกจากกองหลักที่ซ้อน ≥ 80% (เช่น MSCI World ↔ MSCI ACWI) และเรียงตามผลประเมิน
- TER ที่ SEC ไม่มีให้ของคลาสนั้น → ใช้ค่าสูงสุดของคลาสอื่นในกองเดียวกัน (`ter_est_pct`) ติดป้าย "TER ประมาณ" โดยไม่ทับค่าจริง
- คลาสปันผลของ Thai ESG/ESGX (-D) ถูกซ่อนเหมือน D-Class · ป้าย "คลาส USD" บนกองที่ซื้อขายเป็นดอลลาร์
- quant-backfill ดึง NAV กอง PASS ก่อน CAUTION ก่อน "ข้อมูลไม่พอ" · หา NAV ย้อนหลังได้ถึง 120 วัน และเก็บ `diag_nav` เมื่อหา NAV ของคลาสไม่เจอ

## อัปเดต v4.0.4

- **ตราสารหนี้กันชนไม่เลือกกองตลาดเงินเอง** — กองตราสารหนี้ที่ SEC ให้ระดับความเสี่ยง 1–2 (ตลาดเงิน เช่น "ธนบดี") จัดกลุ่ม `MONEY_MARKET` แม้ชื่อจะเป็นพันธบัตรรัฐบาล · Combiner มีตัวเลือก "ประเภทกันชน" (ค่าเริ่มต้น = ตราสารหนี้ ไม่รวมตลาดเงิน)
- **คลาสที่ SEC ไม่มี NAV = ข้อมูลไม่พอ** — เช่นคลาส E ที่ยังไม่เปิดขาย/ยังไม่มีผู้ถือ ไม่ถูกจัดอันดับหรือเลือกเข้าชุด (ดูเหตุผลในหน้ารายละเอียดกอง) · ถ้า SEC ส่ง NAV ระดับกองชุดเดียว ("main") จะใช้กับคลาสนั้น
- **กองรับไม้ต่อ E-Class รักษาค่าเงินเดิม** — กอง hedge รับไม้ต่อด้วยกอง hedge, ไม่ hedge ด้วยไม่ hedge (ถ้าไม่มีจะขึ้นเตือน)
- **คลาสสกุล USD** ตรวจจากชื่อกองด้วย (เช่น SCBUSDGOLD = "โกลด์ USD")

## ระบบประเมิน v4.0.1 (ผลประเมินชุดเดียว)

ผลประเมินของทุกกองมีชุดเดียว ใช้เหมือนกันทั้งการ์ด, Screener, Compare, Builder และ changelog:

1. **HARD FAIL (ด่านโครงสร้าง)** — จ่ายปันผล/คลาส D · AUM < 50 ลบ. · สถานะ SEC / Term Fund · ตราสารหนี้ต่างประเทศ (flag 1) ที่เป็นคลาส USD, นโยบาย "ไม่ป้องกัน" หรือ hedge จริงต่ำกว่า 90%
   (นโยบาย "ป้องกันทั้งหมด" = ผ่าน แม้สถิติ ณ สิ้นเดือนจะต่ำกว่า 90% · SEC รายงาน 0.0 = ถือว่ายังไม่มีข้อมูล · กองตราสารหนี้ไทยที่ลงต่างประเทศบางส่วน (flag 4) ไม่ใช่ด่านโครงสร้าง)
2. **ข้อมูลไม่พอ** — ความครบถ้วนข้อมูล < 60% (`quality_score_v4.min_confidence_pct`) ยังไม่ใช้จัดอันดับ
3. **PASS / CAUTION** — คะแนนคุณภาพ ≥ 70 (`verdict_pass_min_quality`) / ต่ำกว่า

- คะแนนคุณภาพ 40/25/15/10/10 เหมือน v4.0 · **MDD เทียบเฉพาะกองที่ตามดัชนีเดียวกัน** (ตราสารหนี้/ผสม: กลุ่มเดียวกัน + ระดับความเสี่ยงเดียวกัน) และเฉพาะกองอายุ ≥ 3 ปี
- G1 TER, G2 Front-end, G9 MDD ไม่ทำให้ตกทันที (หักในคะแนนแทน) · G5 กับตราสารหนี้/ทองคำ = "ไม่เกี่ยว" · **G10 = Portfolio Fit ไม่นับคะแนน**
- หมวด `GLOBAL_US_INDEX` = ดัชนีหลักถ่วงตามมูลค่าตลาด (MSCI World/ACWI, S&P 500, US Total) · หมวดใหม่ `REGIONAL_INDEX` = Nasdaq-100, ญี่ปุ่น, จีน, EM, ยุโรป, เวียดนาม และ factor/ธีม (ระบบแยกให้อัตโนมัติทุกรอบซิงก์)
- Builder / E-Class overflow ไม่เลือกคลาส USD และเลือกตัวแทนจากหมวดเดียวกันเท่านั้น
- กองที่ไม่มี TER: ระบบลองจับคู่ชื่อคลาสแบบยืดหยุ่น และบันทึก `diag_fee` ไว้ใน universe.json เพื่อตรวจสาเหตุ

## มีอะไรใหม่ใน v3.1

| เรื่อง | v3.0 | v3.1 |
|---|---|---|
| SEC API | `api.sec.or.th/FundFactsheet` (พอร์ทัลเก่า เลิกใช้แล้ว) | `api.sec.or.th/v2/fund/...` key เดียวใช้ได้ทุก endpoint |
| ข้อมูลคลาส (E)/(A) | ดึงระดับโครงการ จับคู่ SCBWORLD(E) ไม่เจอ | ดึงระดับคลาส (`fund_class_name`) + ใช้ชนิดหน่วย/นโยบายปันผลจาก SEC |
| API ล่ม / key ผิด | เขียนทับด้วยข้อมูลว่างแล้ว push | exit ≠ 0 → workflow fail ไม่ push, ข้อมูลเดิมอยู่ครบ |
| ข้อมูลที่กรอกเอง | หายตอนสลับเป็น API | แยกอยู่ใน `config/manual_overrides.json` ไม่หาย |
| เพดาน 300 กอง | อาจตัดกองในพอร์ตทิ้ง และกองที่เกิน 300 ไม่เคยถูกสแกน | กองในพอร์ตดึงเสมอ ที่เหลือหมุนเวียนรอบละ 300 (ใหม่ก่อน → ข้อมูลเก่าสุด) ครบทั้งตลาด (~900 คลาส) ใน ~3–4 สัปดาห์ |
| Gate 6/7/8/10/11 | PASS ไว้ก่อนแม้ไม่มีข้อมูล | ไม่มีข้อมูล = `NO_DATA` (สีเทา) คำนวณจาก SEC ถ้ามี |
| ยอดเงินในพอร์ต | อยู่ใน `portfolio.json` / `index.html` (เปิดเผยใน repo) | ไม่อยู่ใน repo — กรอกในหน้าเว็บ เก็บใน localStorage เท่านั้น |

> หมายเหตุ: repo สาธารณะยังเห็น **รายชื่อกอง** ที่ติดตาม (ไม่เห็นยอดเงิน) ถ้าไม่อยากให้เห็นแม้แต่รายชื่อ ต้องใช้ private repo (GitHub Pages บน private repo ต้องใช้แพ็กเกจเสียเงิน)

## ขั้นตอนติดตั้ง

### 1) ขึ้น GitHub (ยังไม่ต้องมี key)
1. สร้าง repo ใหม่ (Public) แล้วอัปโหลดทุกไฟล์ในโฟลเดอร์นี้ **รวมโฟลเดอร์ `.github/`**
   - แนะนำใช้ `git` หรือ GitHub Desktop: `git init && git add . && git commit -m "init" && git branch -M main && git remote add origin <url> && git push -u origin main`
   - ถ้าลากไฟล์ผ่านเว็บ ให้ตรวจว่ามีไฟล์ `.github/workflows/auto_radar.yml` ขึ้นไปด้วย
2. `Settings → Pages → Source: Deploy from a branch → main / (root)` → Save
3. `Actions → Auto-Radar & Daily 12-Gate Sync → Run workflow → mode: demo` เพื่อทดสอบ pipeline

### 2) สมัคร SEC API Key (ฟรี)
1. เข้า **https://secopendata.sec.or.th** → สมัครสมาชิก / เข้าสู่ระบบ (อย่าใช้ `api-portal.sec.or.th` ซึ่งเป็นพอร์ทัลเก่า)
2. มุมขวาบน → **Profile (View profile)** → หัวข้อ **Subscriptions** → กด **Subscribe** ที่ **Fund API** (product `sec-openapi-normal`)
3. คัดลอก **Primary key** (มี Secondary key สำรองด้วย ใช้โควตาร่วมกัน)

### 3) ทดสอบ key ในเครื่องก่อน (สำคัญ)
```powershell
# Windows PowerShell (ที่โฟลเดอร์โปรเจกต์)
$env:SEC_API_KEY = "<primary key>"
python scripts\probe_sec_api.py
```
```bash
# macOS / Linux
SEC_API_KEY="<primary key>" python3 scripts/probe_sec_api.py
```
หรือคัดลอก `.env.example` เป็น `.env` แล้วใส่ key (ไฟล์ `.env` ถูก .gitignore ไว้แล้ว)

สคริปต์จะ: ตรวจ key → ค้นกองในพอร์ตจาก SEC → แสดง `proj_id` / `fund_class_name` จริง → ลองเรียกทุก endpoint
แล้วบันทึกผลที่ `probe_output/probe_report.txt` (ไม่ขึ้น GitHub, ไม่มี key อยู่ในไฟล์)

นำบรรทัด `=> แนะนำใส่ใน manual_overrides.json ...` ไปใส่ใน `config/manual_overrides.json` ของแต่ละกอง เช่น
```json
"SCBWORLD(E)": { "sec_proj_id": "M0xxx_25xx", "sec_fund_class_name": "SCBWORLD(E)", ... }
```

ลองรันจริงแบบไม่เขียนไฟล์: `python scripts/discover_and_sync.py --mode discover --dry-run --limit 20`

### 4) เปิดใช้งานอัตโนมัติ
1. `Settings → Secrets and variables → Actions → New repository secret` ชื่อ `SEC_API_KEY` (ใส่ `SEC_API_KEY_SECONDARY` เพิ่มได้)
2. `Actions → Run workflow → mode: discover`
3. หลังจากนั้นทำงานเอง: **จ.–ศ. 20:30 น.** อัปเดต NAV/AUM + คะแนน, **อา. 09:00 น.** กวาดหากองใหม่ทั้งตลาด

## เมื่อ workflow fail (ตั้งใจให้ fail แทนการเขียนข้อมูลผิด)

| exit | ความหมาย | ทำอย่างไร |
|---|---|---|
| 2 | key ผิด / หมดอายุ / ยังไม่ Subscribe | ตรวจที่ secopendata.sec.or.th แล้วอัปเดต Secret |
| 3 | API ล่ม หรือข้อมูลผิดปกติ (กองในพอร์ตหาย, จำนวนกองลดฮวบ, error > 20%) | ดู log บรรทัด `[GUARD]` — ถ้า API ล่มรอรอบถัดไป, ถ้ากองในพอร์ตหาไม่เจอให้เพิ่ม `aliases`/`sec_proj_id` |
| 4 | ไม่มี key แต่ข้อมูลเดิมเป็นข้อมูลจริง | ตรวจว่า Secret ยังอยู่ (จะไม่เขียนทับด้วย demo) |

ถ้าตรวจแล้วว่าข้อมูลถูกจริง กด Run workflow แล้วติ๊ก **force**

## ไฟล์สำคัญ

| ไฟล์ | หน้าที่ |
|---|---|
| `config/radar_rules.json` | ขอบเขตการกวาด, เกณฑ์ 12-Gate, endpoint ของ SEC API, sanity guard |
| `config/portfolio.json` | รหัสกองในพอร์ต (ไม่มียอดเงิน) |
| `config/manual_overrides.json` | ข้อมูลที่ตรวจเองจาก Fact Sheet + การจับคู่รหัสกองกับ SEC |
| `scripts/discover_and_sync.py` | ตัวกวาด/ให้คะแนนหลัก (`--mode discover|daily|demo`, `--dry-run`, `--force`, `--limit`) |
| `scripts/sec_api.py` | client ของ SEC API v2 (retry, pagination, แยก error key ผิด) |
| `scripts/probe_sec_api.py` | ตรวจ key + ดูโครงสร้าง JSON จริง (รันในเครื่อง) |
| `data/*.json` | ผลลัพธ์ที่หน้าเว็บอ่าน (bot อัปเดตเอง) |

### manual_overrides.json ใช้อย่างไร
- ฟิลด์ตัวเลขจาก SEC (NAV, AUM, TER, ค่าธรรมเนียม, Drawdown, ระดับความเสี่ยง) **SEC ชนะ** ค่าในไฟล์เป็นแค่ค่าสำรอง
- ฟิลด์ดุลยพินิจ (`fx_status`, `domicile_status`, `td_status`, `aimc_status`, `overlap_status`, `ops_status`, `*_note`, `category`, `share_class`) **ไฟล์นี้ชนะ** — ลบฟิลด์ออกถ้าอยากให้ระบบคำนวณจาก SEC เอง
- Gate 10 (Look-Through Overlap): SEC ไม่มีข้อมูลหุ้นข้างใน ระบบจึง**ประเมินระดับประเทศ/ภูมิภาค**จากดัชนีของกอง (master fund / ดัชนีชี้วัด / ชื่อกอง) เทียบกับทุกกองในพอร์ต — ซ้อน ≥ 80% = CAUTION (ปรับได้ที่ `overlap_model` ใน `radar_rules.json`) ถ้าระบบระบุดัชนีไม่ได้ ใส่ `"overlap_index": "MSCI_WORLD"` (หรือ profile อื่น) หรือ `overlap_status` เองได้

## แท็บ Portfolio (v3.3–3.4)
- **แก้พอร์ตได้เอง:** เพิ่ม / ✎ เปลี่ยน / ✕ ลบกอง และตั้ง "DCA %" ต่อกอง — เก็บในเบราว์เซอร์ (localStorage) เท่านั้น ป้าย "พอร์ตหลัก", Gate 10, คำแนะนำ Rebalance และเพดาน E-Class คำนวณตามพอร์ตนี้
- **Portfolio Builder (ตามกฎ):** ตั้งเป้าหุ้น/ตราสารหนี้, สัดส่วนหุ้นโลก:สหรัฐ, hedge ค่าเงิน, RMF/Thai ESG แล้วระบบคัดกองที่ดีที่สุดต่อช่องจากคะแนน 12-Gate (ไม่นับ Gate 10 เพื่อไม่เข้าข้างกองที่ถืออยู่) และไม่เลือกกองที่ซ้อนกันเกินเกณฑ์ — กด "สลับแบบไม่ขาย" เพื่อเพิ่มกองใหม่และพัก DCA กองเดิม หรือ "แทนที่พอร์ตทั้งหมด"
- **คัดลอกข้อมูลให้ AI วิเคราะห์:** สรุปพอร์ต (เป็น % ไม่มียอดบาท) + ผล Builder + ตัวเลือก ไปวางถาม AI ได้ทันที
- เปลี่ยนกองถาวร: กด "คัดลอกรายชื่อให้ bot" แล้ววางทับ `tracked_core_funds` ใน `config/portfolio.json` → push เพื่อให้ bot เฝ้า Hard-Fail ของกองใหม่
- ทั้งหมดเป็นเครื่องมือคัดกรองตามเกณฑ์ที่ตั้งเอง ไม่ใช่คำแนะนำการลงทุน

## ทดสอบในเครื่อง
```bash
python3 scripts/discover_and_sync.py --mode demo     # ไม่ต้องมี key
```
