# Design note: FactoryFlow

## Data model

- `users` holds demo accounts and roles. `user_permissions` grants supplier approval separately from read-only auditor access; `supplier_requests` holds pending decisions with submitter, reviewer and timestamps. `customers` and approved `suppliers` are business contacts.
- `items` stores raw materials, packaging and finished products. Each finished product may have one `recipes` row with a standard yield; `recipe_lines` lists material quantities for one batch.
- `purchases` records receipts; `runs` and `run_lines` store actual production and a snapshot of the recipe quantities and cost rates used.
- `orders` and `order_lines` hold customer requests; `order_events` stores actual status changes with user and UTC time; `invoices`, `payments` and `credit_notes` store billing events.
- `stock_ledger` has one signed quantity per movement, its item, date, source type and source ID. `audit_log` records the user and time of key actions.

Relationships: one recipe → many recipe lines; one order → many order lines and at most one invoice; one invoice → many payments and at most one credit note; one run → many run lines and ledger movements. Item IDs connect recipes, purchases, order lines and stock movements. Foreign keys enforce these references.

## Stock and production

Current balance = sum of all ledger movement quantities for the item. The seed loads opening movements. A purchase inserts a positive movement. A production run inserts negative movements for actual materials and a positive movement for good finished packets. Dispatch inserts a negative finished-goods movement. Purchase, run and dispatch operations occur in SQLite transactions so stock and source records succeed or roll back together. The order's stock is checked again when dispatching; approval does not reserve it. Raw and packaging items have an admin-set integer base-unit low-stock limit; a positive limit warns when the balance is at or below it, and zero disables the warning.

For `b` full batches: planned material = recipe quantity × `b`; expected yield = recipe yield × `b`. Actual consumption is entered by the supervisor. Consumption variance = `(actual - planned) / planned × 100`; yield variance = `(actual good output - expected) / expected × 100`. An absolute variance over 3% is flagged. For shortage `S`, suggested batches = ceiling(`S / expected yield per batch`). The planner compares scaled BOM amounts against current balances but does not automatically start production.

The database stores kg in grams, L in millilitres, and countable items in whole pieces or packets. Input conversion is explicit: 1 kg = 1,000 g and 1 L = 1,000 ml. Carton orders use the product's packet count per carton. Money is integer paise; rates and tax are rounded half-up to paise.

## Costing and tax

Material cost for a run uses actual quantities multiplied by the latest recorded purchase rate at that time; this rate is snapshotted on each run line. Labour and other overheads are entered per run. Cost per good packet = `(material + packaging + labour + overhead) / good output`, rounded to paise. Margin is the current selling price before tax minus this estimated cost, not a complete profit calculation. Extra-material cost is max(actual − planned, 0) times the rate saved on the run line, rounded half-up. It is an estimate of extra consumption, not proof of wastage, and is already included in run cost.

Invoice taxable value is quantity × unit price. The prototype applies the configured GST percentage, splits it into CGST/SGST for Tamil Nadu customers, and uses IGST for other states. Financial-year invoice numbers are generated sequentially within a write transaction. A credit note preserves an unpaid undispatched invoice instead of deleting it. See README for the important limits of this simplified tax model.
