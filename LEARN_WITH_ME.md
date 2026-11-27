# Understand your project: beginner's guide

## What does the project do?

FactoryFlow is one web application for a snack factory. A salesman records an order. The admin verifies it, makes an invoice and records dispatch. The supervisor records materials used and packets produced. Stock changes are saved in a ledger, and the owner/accountant can inspect reports.

## Explain the main files

- `schema.sql`: creates the tables and their relationships in SQLite.
- `db.py`: opens the database and loads the exact sample data when it is first created.
- `domain.py`: business rules and calculations: production, balances, shortages, invoices, tax, dispatch, payments and credit notes.
- `app.py`: Flask routes connect web forms to those business rules and control who may access each page.
- `templates/`: the HTML screens that users see. Flask fills them with values from the database.
- `static/style.css`: colours, spacing and responsive layout.
- `tests/test_benchmark.py`: checks the example calculations, access, forms, reports and unit conversion.
- `README.md` and `DESIGN.md`: setup, assumptions, limitations and design.

## How does a stock balance work?

The `stock_ledger` table records movements, not a number that a user simply overwrites. For flour, the opening movement is +100 kg, purchase is +60 kg and production is −40 kg. The sum is 120 kg. Each movement stores a source type and source ID to trace it back to a purchase, run or dispatch.

## Why use a transaction?

A production run creates the production record, reduces several materials and adds finished stock. If one step fails, saving only some of the changes would be wrong. A database transaction makes the changes succeed together or roll back together. SQLite `BEGIN IMMEDIATE` also serialises these writes so two requests do not both spend the same available stock.

## Why integer paise and grams?

Binary floating-point calculations can introduce small rounding errors. ₹50 is represented as 5,000 paise; 40 kg is represented as 40,000 g. Calculations use integers and decimal rounding when dividing. The final screen converts the stored units back to rupees, kilograms or litres.

## Our extra feature

If an order needs 120 packets but only 88 exist, the shortage is 32. The system suggests one 200-packet full batch and checks each recipe material against stock. This is a suggestion, not an automatic production decision. Afterwards the production detail view shows expected versus actual use and yield.

## Questions to practise answering

1. What is a BOM? A recipe listing the standard materials and expected output for a batch.
2. Why a ledger? It provides a traceable history from which stock can be derived.
3. What happens if two approved orders compete for the same stock? The app rechecks at dispatch; it does not reserve stock at approval.
4. Why is oil variance 5%? `(10.5 − 10) / 10 × 100 = 5%`.
5. Why is yield variance −6%? `(188 − 200) / 200 × 100 = −6%`.
6. What valuation method did you choose? Latest purchase rate; the rate used is stored with each production line.
7. Does this file real GST returns? No. Tax calculations and reports are a simplified prototype and the invoice contains placeholder supplier details.
8. What if someone asks you to change the pack size? Explain that products hold their packet count per carton and are connected to a recipe; read the files and practise making a change before your interview.

Do not memorise only these answers. Run the application, read the source, change a small feature and repeat the benchmark until you can explain each stage in your own words.

## Four features selected for the final review

1. **Low-stock warning:** An admin sets a material limit in the Stock screen. The balance is still calculated from the ledger. The app warns when the balance is at or below a positive limit; 0 disables the warning. It does not automatically buy anything.
2. **Estimated extra-material cost:** Compare actual use to planned use and, if actual is higher, multiply the difference by the rate captured for that run. For oil, 0.5 L × ₹140/L = ₹70. This is extra use, not necessarily waste, and is already included in total run cost.
3. **Order timeline:** Each successfully submitted, edited, approved, invoiced, dispatched, rejected or cancelled order event records an actor and UTC timestamp. Older orders may lack earlier events; the UI does not invent them.
4. **Supplier approval:** A production supervisor submits a name and optional contact/notes. The accountant approves or rejects. Only an approved request creates an active supplier. The demo auditor remains read-only. The accountant has a separate supplier-approval permission in `user_permissions`.

Try explaining why the supplier approval and order status event must be committed in the same database transaction as the underlying record. Then open `FINAL_TEST_GUIDE.md` and practise the scenario yourself.
