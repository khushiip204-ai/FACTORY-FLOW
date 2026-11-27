# FactoryFlow: order to audit

A small demo system for the NIT Tiruchirappalli winter internship task. It connects a sales order, stock checks, a GST-style invoice, dispatch, production, costing and reports. All example customers, suppliers, products and credentials are dummy data.

## Run it in one command with Docker

Install Docker Desktop, open a terminal in this directory, then run:

```bash
docker compose up --build
```

Open <http://localhost:5000>. Stop the server with Ctrl+C. Data persists in the `factory_data` Docker volume. To start the benchmark from its original values **and permanently delete this demo's saved transactions**, run `docker compose down -v` and then start it again. Never use that reset on data you need to keep.

### Without Docker

Requires Python 3.10+ and pip. In Windows PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

On macOS/Linux use `python3 -m venv .venv`, then `source .venv/bin/activate`. The app creates `factory.db` on its first start. Close the server and rename or remove **only the demo database** to reseed it; this removes its saved transactions. Set `DATABASE_PATH` to use a different SQLite file. Do not publish `factory.db` or real personal data.

### Demo logins

| Username | Role | Password |
|---|---|---|
| `sales_a` | Salesman A | `demo1234` |
| `sales_b` | Salesman B | `demo1234` |
| `admin` | Factory admin | `demo1234` |
| `production` | Production supervisor | `demo1234` |
| `auditor` | Read-only auditor | `demo1234` |
| `accountant` | Accountant; approves supplier requests and reads reports | `demo1234` |
| `owner` | Read-only owner | `demo1234` |

These credentials and the default secret are for **local dummy-data demonstrations only**. When an existing demo database is opened, the app adds its new tables and warning-limit column without resetting transactions; an existing user named accountant is not modified or granted permission automatically. Back up existing data first. The Flask development server is not production deployment; change credentials, secret, server configuration and security controls before any real deployment.

## Technology choice

Python and Flask keep the web application readable and easy to explain; server-rendered pages work on both desktop and phone. SQLite is a real relational database, requires no separate database server for the demo and supports transactions; the included Docker Compose command starts the application with persistent data. Money is stored as integer paise, and quantities as integer grams, millilitres or whole pieces/packets.

## Run the mandatory benchmark

Start with a freshly seeded database. Use the current date in forms (the opening seed is dated 2026-01-01).

1. Sign in as `production`. Under Purchases, record 60 kg flour at ₹45 per kg using the sample supplier.
2. Open Production; select Murukku 200 g, enter 1 batch and 188 good packets. Enter flour 40 kg; oil 10.5 L; spice mix 1.2 kg; pouches **194 pieces**; cartons **9 pieces**. Enter `6 pouches damaged` in wastage details. The 194 pouches comprise 188 used for good packets plus 6 damaged. Set labour ₹1,200 and gas/power ₹600. Save.
3. Sign in as `sales_a`. Create Retailer A's order for 150 packets.
4. Sign in as `admin`. Open the order, approve it, create its invoice and record dispatch. Download the invoice PDF.
5. Sign in as `sales_b` and create Distributor B's order for 120 packets. Open it as admin to see a 32-packet shortage and a one-batch plan with a material check. A shortage prevents approval; the system rechecks stock at dispatch as well.
6. As admin, open Invoices and record ₹4,000 against Retailer A's invoice. Show the outstanding amount.
7. Show Production run #1, Stock and the dated reports. Download the reports. Show the same ordering form at phone width during the video.

### Expected values

| Check | Value |
|---|---:|
| Flour closing stock | 120 kg |
| Oil closing stock | 19.5 L |
| Spice closing stock | 3.8 kg |
| Pouches closing stock | 306 pieces |
| Cartons closing stock | 21 pieces |
| Finished stock after production | 238 packets |
| Finished stock after Retailer A dispatch | 88 packets |
| Yield variance | −6%, flagged |
| Oil consumption variance | +5%, flagged |
| Retailer A invoice | ₹7,500 + ₹187.50 CGST + ₹187.50 SGST = ₹7,875 |
| Retailer A outstanding | ₹3,875 |
| Distributor B shortage | 32 packets; IGST applies if subsequently invoiced |
| Estimated cost per packet | ₹31.54 |

**Cost explanation:** The prototype uses the latest recorded purchase price per material. Flour is valued at ₹45/kg after the 60 kg purchase. Actual material and packaging costs are: flour ₹1,800; oil ₹1,470; spice ₹240; pouches ₹485; cartons ₹135 = ₹4,130. Add ₹1,200 labour and ₹600 gas/power = ₹5,930. Divide by 188 good packets = ₹31.5425…, rounded to **₹31.54**. Actual carton use is 9, as specified in the benchmark, even though a standard batch recipe plans 10. Wastage cost is included in actual consumption.

## Feature coverage

- **Minimum:** role-specific logins; product, customer, material and BOM setup; mobile-friendly order entry; editable order quantity/price before approval; stock checks; PDF invoice; production and ledger-backed balances; variance; sales and stock CSV export.
- **Should have:** purchase/supplier records; payments and outstanding ageing; costing and margin; GST summary; 3% variance alerts; owner overview.
- **Chosen extensions:** pending-order shortage → suggested whole batches → ingredient/packaging availability check; admin-set material low-stock limits; estimated cost of extra material use; actual order progress history; production-supervisor supplier requests reviewed by a separate accountant account. The supervisor decides what to produce. Suggestions assume the expected yield; actual output may be lower.
- **Low-stock warning:** a positive limit for each raw or packaging item can be set by admin in Stock. At or below the limit, Stock and Overview display a warning. A zero limit disables the warning. Fresh demo thresholds are 20 kg flour, 10 L oil, 1 kg spice, 100 pouches and 5 cartons; these illustrative values are editable. Existing databases get zero until configured.
- **Estimated extra material cost:** `max(actual - planned, 0) × rate saved with the run`. This is extra use, not proof of wastage, and is already included in run costs.
- **Order progress:** actual submitted, edited, approved, invoiced, dispatched, rejected and invoice-cancellation events are recorded with user and UTC timestamp. For older orders without these records, the current status is shown without inventing history.
- **Supplier requests:** the production supervisor submits details, and only the demo accountant with an explicit approval permission may approve or reject. Only approved requests become active suppliers. The seed's Sample supplier is an already-approved demo supplier; the original auditor remains read-only. Purchase entry accepts active suppliers only.
- **Reports:** date-filtered sales, GST, purchases, stock summary and ledger, production, collections and outstanding, with CSV/PDF export. Sales rows retain customer and product names. Production report overhead fields repeat on each material row and must not be summed across rows.

## Assumptions and known gaps

- This is an evaluation prototype, **not real GST-compliant invoicing software**. The PDF uses a placeholder seller GSTIN and address, does not validate GSTINs, and lacks many production tax, document and filing controls. Set genuine supplier/customer data and obtain appropriate verification before any real use. The outward GST report is an internal summary, not a government filing or an official GSTR-1/GSTR-3B export.
- The sample business is in Tamil Nadu. Customer state `Tamil Nadu` or `TN` gets CGST/SGST; other entered state names get IGST. This simplified rule does not cover all Indian place-of-supply cases. Tax is rounded to paise per order line, with any odd paise split across CGST/SGST.
- Costs use latest purchase rate, not FIFO or weighted average. Each run snapshots the rate used. A full batch is the smallest planning unit; ingredients scale with batch count. Enter packaging actuals including damaged items, and describe wastage in the note.
- kg↔g and litres↔ml are supported for material entry. Finished products are stored as packets; order entry accepts cartons using the product's packets-per-carton value. Counted packaging is stored in pieces.
- The app does not reserve stock when an order is approved. It checks at approval and again at dispatch, so competing approvals can later be prevented from dispatching. There is no partial dispatch or returns workflow.
- Posted invoices and production runs cannot be edited or deleted in the UI. An unpaid, undispatched invoice can be cancelled using an audited credit note; cancelling after dispatch or payment is blocked because returns and refund handling are not implemented. Sales and GST reports include a negative credit-note row; verify report conventions before relying on them.
- There is no offline sync, batch/expiry tracking, multilingual UI, low-stock purchasing automation or accounting-software integration. WIP, physical stock adjustments, configurable production-variance tolerance, password management and complete audit-log screens are also not implemented. The 3% production variance tolerance differs from the editable material low-stock limits. The cost uses run-specific overheads rather than monthly allocation.
- This repository is a starting prototype. Review all code, test it yourself, confirm the exact submission deadline and create your own demonstration video. The repository must be uploaded to a public GitHub/GitLab account separately; this local copy is not a submitted application.

## Test

```bash
python -m unittest discover -s tests -v
```

Tests cover the benchmark, role access, form-driven actions, IGST, refusal to consume unavailable stock, invoice cancellation, reports, unit conversion, low-stock limits, supplier approval, order history and extra material cost. See `FINAL_TEST_GUIDE.md` for a manual walkthrough. The user should also manually review mobile layout, PDFs and the complete video walkthrough before submitting.

## Demo Video

[Watch the FactoryFlow Demo Video](https://drive.google.com/file/d/13DNCVSS7xPyDRjNqIWAkwKuZ5fVGUTp7/view?usp=sharing)
