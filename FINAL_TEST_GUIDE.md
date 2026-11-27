# FactoryFlow final test walkthrough

Use dummy data only. Start with a fresh demo database to repeat the assignment benchmark. Do not erase an existing database you want to keep; Docker volumes persist between runs. Start Docker Desktop and run `docker compose up --build` in this folder, then open http://localhost:5000. Docker availability has not been verified in the build environment.

All demo passwords are `demo1234`. Accounts: `production`, `accountant`, `auditor`, `sales_a`, `sales_b`, `admin`, `owner`.

## Benchmark

1. Log in as `production`. Record flour purchase of 60 kg at ₹45/kg with Sample supplier.
2. Record one Murukku 200 g batch: 40 kg flour, 10.5 L oil, 1.2 kg spice, 194 pouches, 9 cartons, 188 good packets, note 6 damaged pouches, labour ₹1,200 and gas/power ₹600. Check oil +5%, yield -6%, cost ₹31.54; extra oil 0.5 L and estimated cost ₹70.
3. Sign in as `sales_a`; submit 150 packets for Retailer A. As `admin`, approve, create invoice and dispatch; total ₹7,875. Open the order progress history.
4. As `sales_b`, submit 120 packets for Distributor B. Check shortage of 32. As admin open the order and show the suggested batch and materials check.
5. As admin, record ₹4,000 payment on Retailer A invoice. Check outstanding ₹3,875.
6. Show Stock: flour 120 kg, oil 19.5 L, spice 3.8 kg, pouches 306, cartons 21, finished product 88. As auditor, show dated reports and exports.

## New features

- **Low stock:** As admin, open Stock and set oil's warning limit to 20 L. Since 19.5 L remains after the run, Stock and Overview show a warning. Set it back to 10 L afterwards. A value of 0 turns the warning off.
- **Supplier approval:** As production, use Supplier requests to submit a fictional supplier. It is not in the purchase list yet. As accountant, approve it. As production, verify it appears in Purchases. Reject another request and verify it is not active. Auditor cannot approve.
- **Order progress:** Open the first order as its salesman or admin. The events show the real user and UTC time when submitted, approved, invoiced and dispatched. Old orders created before this update may not have earlier event history.
- **Extra-material cost:** The production run shows 0.5 L extra oil × ₹140/L = ₹70 estimated additional use. This is not automatically confirmed waste and is already included in total production cost.

## Before submission

Run `python -m unittest discover -s tests -v`. Review the interface, downloaded PDF and mobile view yourself. Create a public GitHub/GitLab repository, and record your own max-8-minute demo using the benchmark steps. Put the video link in README. The sample PDF is not a legally verified GST-compliant invoice; see the README's known gaps. This package is not itself a submitted application.
