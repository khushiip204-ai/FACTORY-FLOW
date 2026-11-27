"""Business rules: quantities use grams/ml or whole pieces; money uses paise."""
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from math import ceil

class RuleError(ValueError):
    pass

def positive_int(raw, label, allow_zero=False):
    try:
        x = int(str(raw))
        if str(x) != str(raw).strip() or x < (0 if allow_zero else 1): raise ValueError()
        return x
    except (ValueError, TypeError): raise RuleError(f'{label} must be a whole number {"at least zero" if allow_zero else "greater than zero"}.')

def decimal_to_int(raw, scale, label, allow_zero=False):
    try:
        n = Decimal(str(raw))
        if not n.is_finite() or n < (0 if allow_zero else Decimal('0.0000000001')) or n * scale != (n * scale).to_integral_value(): raise ValueError()
        return int(n * scale)
    except (InvalidOperation, ValueError, TypeError): raise RuleError(f'{label} must be a valid {"non-negative" if allow_zero else "positive"} amount with supported precision.')

def scale(unit): return 1000 if unit in ('kg','L') else 1

def convert_to_base(raw, stock_unit, input_unit):
    choices={'kg':{'kg':1000,'g':1}, 'L':{'L':1000,'ml':1}, 'piece':{'piece':1}, 'packet':{'packet':1}}
    if input_unit not in choices.get(stock_unit,{}): raise RuleError(f'Unit {input_unit} does not match {stock_unit}.')
    return decimal_to_int(raw,choices[stock_unit][input_unit],'Quantity',True)

def canonical_qty(raw, stock_unit, input_unit):
    base=convert_to_base(raw,stock_unit,input_unit)
    return str(Decimal(base)/scale(stock_unit))

def display_qty(qty, unit):
    if unit in ('kg','L'):
        return format(Decimal(qty)/1000, 'f').rstrip('0').rstrip('.') if qty % 1000 else str(qty//1000)
    return str(qty)

def money(paise): return f'{Decimal(paise)/100:,.2f}'
def rounded(numerator, denominator): return int((Decimal(numerator)/Decimal(denominator)).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
def item_cost(qty, rate, unit): return rounded(qty*rate, scale(unit))
def today(): return date.today().isoformat()

def balance(db,item_id):
    return db.execute('SELECT COALESCE(SUM(delta_base),0) FROM stock_ledger WHERE item_id=?',(item_id,)).fetchone()[0]

def audit(db, actor, action, details): db.execute('INSERT INTO audit_log(actor,action,details) VALUES(?,?,?)',(actor,action,details))
def order_event(db,actor,order_id,event): db.execute('INSERT INTO order_events(order_id,event,actor) VALUES(?,?,?)',(order_id,event,actor))

def purchase(db, actor, item_id, supplier_id, qty_text, rate_text, day):
    item=db.execute("SELECT * FROM items WHERE id=? AND kind IN ('raw','packaging')",(item_id,)).fetchone()
    if not item: raise RuleError('Choose a valid material.')
    if not db.execute('SELECT 1 FROM suppliers WHERE id=?',(supplier_id,)).fetchone(): raise RuleError('Choose a valid supplier.')
    qty=decimal_to_int(qty_text,scale(item['unit']),'Quantity'); rate=decimal_to_int(rate_text,100,'Rate',True)
    cur=db.execute('INSERT INTO purchases(day,supplier_id,item_id,qty_base,rate_paise,actor) VALUES(?,?,?,?,?,?)',(day,supplier_id,item_id,qty,rate,actor)); pid=cur.lastrowid
    db.execute("INSERT INTO stock_ledger(day,item_id,delta_base,source_type,source_id,actor) VALUES(?,?,?,'purchase',?,?)",(day,item_id,qty,pid,actor))
    db.execute('UPDATE items SET last_rate_paise=? WHERE id=?',(rate,item_id)); audit(db,actor,'purchase',f'Purchase {pid}')
    return pid

def recipe(db,product_id):
    rec=db.execute('SELECT * FROM recipes WHERE product_id=?',(product_id,)).fetchone()
    if not rec: raise RuleError('This product needs a recipe before production.')
    lines=db.execute('SELECT i.*, l.qty_base FROM recipe_lines l JOIN items i ON i.id=l.item_id WHERE l.recipe_id=? ORDER BY i.id',(rec['id'],)).fetchall()
    if not lines: raise RuleError('This product recipe has no material lines.')
    return rec,lines

def plan(db,product_id,shortage):
    rec,lines=recipe(db,product_id); batches=(shortage+rec['yield_packets']-1)//rec['yield_packets']
    return batches,[(i, i['qty_base']*batches,balance(db,i['id'])) for i in lines]

def production(db, actor, product_id, batches, actual_output, inputs, labour, overhead, note, day):
    product=db.execute("SELECT * FROM items WHERE id=? AND kind='finished'",(product_id,)).fetchone()
    if not product: raise RuleError('Choose a valid finished product.')
    batches=positive_int(batches,'Batches'); actual_output=positive_int(actual_output,'Good packets',True)
    labour=decimal_to_int(labour,100,'Labour',True); overhead=decimal_to_int(overhead,100,'Other overhead',True)
    rec,lines=recipe(db,product_id); parsed=[]; total=0
    for line in lines:
        qty=decimal_to_int(inputs.get(str(line['id']),''),scale(line['unit']),line['name'],True)
        if qty>balance(db,line['id']): raise RuleError(f"Not enough {line['name']} in stock.")
        cost=item_cost(qty,line['last_rate_paise'],line['unit']); total+=cost
        parsed.append((line,qty,cost))
    cur=db.execute('INSERT INTO runs(day,product_id,batches,expected,actual,labour_paise,overhead_paise,material_paise,waste_note,actor) VALUES(?,?,?,?,?,?,?,?,?,?)',(day,product_id,batches,rec['yield_packets']*batches,actual_output,labour,overhead,total,note,actor)); run=cur.lastrowid
    for item,qty,cost in parsed:
        db.execute('INSERT INTO run_lines VALUES(?,?,?,?,?,?)',(run,item['id'],item['qty_base']*batches,qty,item['last_rate_paise'],cost))
        if qty: db.execute("INSERT INTO stock_ledger(day,item_id,delta_base,source_type,source_id,actor) VALUES(?,?,?,'production',?,?)",(day,item['id'],-qty,run,actor))
    if actual_output: db.execute("INSERT INTO stock_ledger(day,item_id,delta_base,source_type,source_id,actor) VALUES(?,?,?,'production',?,?)",(day,product_id,actual_output,run,actor))
    audit(db,actor,'production',f'Production run {run} posted')
    return run

def create_order(db,actor,customer_id,lines,day):
    if not db.execute('SELECT 1 FROM customers WHERE id=?',(customer_id,)).fetchone(): raise RuleError('Choose a valid customer.')
    if not lines: raise RuleError('Enter at least one product quantity.')
    cur=db.execute("INSERT INTO orders(created,customer_id,salesman_id,status) VALUES(?,?,?,'submitted')",(day,customer_id,actor)); oid=cur.lastrowid
    for product_id,qty in lines:
        item=db.execute("SELECT * FROM items WHERE id=? AND kind='finished'",(product_id,)).fetchone()
        if not item: raise RuleError('Choose a valid product.')
        qty=positive_int(qty,'Quantity')
        db.execute('INSERT INTO order_lines(order_id,product_id,qty,price_paise) VALUES(?,?,?,?)',(oid,product_id,qty,item['selling_paise']))
    audit(db,actor,'order',f'Order {oid} submitted'); order_event(db,actor,oid,'Order submitted'); return oid

def check_stock(db,order_id):
    lines=db.execute('SELECT ol.*, i.name FROM order_lines ol JOIN items i ON i.id=ol.product_id WHERE order_id=?',(order_id,)).fetchall()
    return [(l,balance(db,l['product_id']),max(0,l['qty']-balance(db,l['product_id']))) for l in lines]

def approve(db,actor,order_id):
    order=db.execute('SELECT * FROM orders WHERE id=?',(order_id,)).fetchone()
    if not order or order['status']!='submitted': raise RuleError('Only submitted orders can be approved.')
    if any(short for _,_,short in check_stock(db,order_id)): raise RuleError('This order cannot be approved because stock is insufficient.')
    db.execute("UPDATE orders SET status='approved' WHERE id=?",(order_id,)); audit(db,actor,'approve',f'Order {order_id} approved'); order_event(db,actor,order_id,'Order approved')

def make_invoice(db,actor,order_id,day):
    order=db.execute('SELECT o.*, c.state FROM orders o JOIN customers c ON c.id=o.customer_id WHERE o.id=?',(order_id,)).fetchone()
    if not order or order['status']!='approved': raise RuleError('Only approved orders can be invoiced.')
    lines=db.execute('SELECT ol.*, i.gst_bp FROM order_lines ol JOIN items i ON i.id=ol.product_id WHERE ol.order_id=?',(order_id,)).fetchall()
    taxable=sum(l['qty']*l['price_paise'] for l in lines)
    tax=sum(rounded(l['qty']*l['price_paise']*l['gst_bp'],10000) for l in lines)
    intra=order['state'].strip().lower() in ('tamil nadu','tn')
    cgst=rounded(tax,2) if intra else 0; sgst=tax-cgst if intra else 0; igst=0 if intra else tax
    d=date.fromisoformat(day); start=d.year if d.month>=4 else d.year-1; prefix=f'INV-{start}-{str(start+1)[-2:]}-'
    nums=[int(r[0].split('-')[-1]) for r in db.execute('SELECT invoice_no FROM invoices WHERE invoice_no LIKE ?',(prefix+'%',))]
    number=prefix+f'{max(nums,default=0)+1:04d}'
    db.execute('INSERT INTO invoices(invoice_no,order_id,day,taxable_paise,cgst_paise,sgst_paise,igst_paise,total_paise) VALUES(?,?,?,?,?,?,?,?)',(number,order_id,day,taxable,cgst,sgst,igst,taxable+tax))
    iid=db.execute('SELECT last_insert_rowid()').fetchone()[0]; db.execute("UPDATE orders SET status='invoiced' WHERE id=?",(order_id,)); audit(db,actor,'invoice',f'Invoice {number} posted'); order_event(db,actor,order_id,'Invoice created'); return iid

def dispatch(db,actor,order_id,day):
    order=db.execute('SELECT * FROM orders WHERE id=?',(order_id,)).fetchone()
    if not order or order['status']!='invoiced': raise RuleError('Only invoiced orders can be dispatched.')
    shortages=check_stock(db,order_id)
    if any(short for _,_,short in shortages): raise RuleError('Stock has changed and is now insufficient for dispatch.')
    for line,available,short in shortages:
        db.execute("INSERT INTO stock_ledger(day,item_id,delta_base,source_type,source_id,actor) VALUES(?,?,?,'dispatch',?,?)",(day,line['product_id'],-line['qty'],order_id,actor))
    db.execute("UPDATE orders SET status='dispatched' WHERE id=?",(order_id,)); audit(db,actor,'dispatch',f'Order {order_id} dispatched'); order_event(db,actor,order_id,'Order dispatched')

def pay(db,actor,invoice_id,amount,day):
    inv=db.execute('SELECT * FROM invoices WHERE id=?',(invoice_id,)).fetchone()
    if not inv or inv['status']!='posted': raise RuleError('Active invoice not found.')
    amount=decimal_to_int(amount,100,'Payment'); paid=db.execute('SELECT COALESCE(SUM(amount_paise),0) FROM payments WHERE invoice_id=?',(invoice_id,)).fetchone()[0]
    if amount>inv['total_paise']-paid: raise RuleError('Payment cannot exceed the remaining balance.')
    cur=db.execute('INSERT INTO payments(invoice_id,day,amount_paise,actor) VALUES(?,?,?,?)',(invoice_id,day,amount,actor)); audit(db,actor,'payment',f'Payment {cur.lastrowid} for invoice {inv["invoice_no"]}')

def cancel_invoice(db,actor,invoice_id,reason,day):
    inv=db.execute('SELECT i.*,o.status order_status FROM invoices i JOIN orders o ON o.id=i.order_id WHERE i.id=?',(invoice_id,)).fetchone()
    if not inv or inv['status']!='posted': raise RuleError('Only posted invoices may be cancelled.')
    if inv['order_status']!='invoiced': raise RuleError('This prototype cannot cancel an invoice after dispatch; a documented returns workflow is required.')
    if db.execute('SELECT 1 FROM payments WHERE invoice_id=?',(invoice_id,)).fetchone(): raise RuleError('This prototype cannot cancel an invoice with payments; a documented refund workflow is required.')
    if not reason.strip(): raise RuleError('Enter the reason for cancellation.')
    number='CN-'+inv['invoice_no'][4:]
    db.execute('INSERT INTO credit_notes(credit_no,invoice_id,day,reason,actor) VALUES(?,?,?,?,?)',(number,invoice_id,day,reason.strip(),actor))
    db.execute("UPDATE invoices SET status='cancelled' WHERE id=?",(invoice_id,))
    db.execute("UPDATE orders SET status='rejected' WHERE id=?",(inv['order_id'],))
    audit(db,actor,'credit note',f'{number} cancels {inv["invoice_no"]}: {reason.strip()}'); order_event(db,actor,inv['order_id'],'Invoice cancelled with a credit note')


def supplier_request(db,actor,name,contact,notes):
    name=name.strip();contact=contact.strip();notes=notes.strip()
    if not name or len(name)>100 or len(contact)>100 or len(notes)>250: raise RuleError('Enter a supplier name and valid contact details.')
    if db.execute('SELECT 1 FROM suppliers WHERE lower(name)=lower(?)',(name,)).fetchone(): raise RuleError('This supplier is already active.')
    if db.execute("SELECT 1 FROM supplier_requests WHERE lower(name)=lower(?) AND status='pending'",(name,)).fetchone(): raise RuleError('This supplier is already waiting for approval.')
    cur=db.execute('INSERT INTO supplier_requests(name,contact,notes,submitted_by) VALUES(?,?,?,?)',(name,contact,notes,actor))
    audit(db,actor,'supplier request',f'Supplier request {cur.lastrowid} submitted')
    return cur.lastrowid

def supplier_decision(db,actor,request_id,decision):
    if not db.execute("SELECT 1 FROM user_permissions WHERE user_id=? AND permission='approve_supplier'",(actor,)).fetchone(): raise RuleError('Only the accountant can review suppliers.')
    req=db.execute('SELECT * FROM supplier_requests WHERE id=?',(request_id,)).fetchone()
    if not req or req['status']!='pending': raise RuleError('This request is no longer pending.')
    if decision not in ('approve','reject'): raise RuleError('Choose approve or reject.')
    supplier_id=None
    if decision=='approve':
        if db.execute('SELECT 1 FROM suppliers WHERE lower(name)=lower(?)',(req['name'],)).fetchone(): raise RuleError('This supplier is already active.')
        supplier_id=db.execute('INSERT INTO suppliers(name) VALUES(?)',(req['name'],)).lastrowid
    status='approved' if decision=='approve' else 'rejected'
    db.execute('UPDATE supplier_requests SET status=?,reviewed_by=?,reviewed_at=CURRENT_TIMESTAMP,supplier_id=? WHERE id=?',(status,actor,supplier_id,request_id))
    audit(db,actor,'supplier decision',f'Supplier request {request_id} {status}')

def set_reorder_level(db,actor,item_id,raw):
    item=db.execute("SELECT * FROM items WHERE id=? AND kind IN ('raw','packaging')",(item_id,)).fetchone()
    if not item: raise RuleError('Choose a valid material.')
    level=decimal_to_int(raw,scale(item['unit']),'Low-stock limit',True)
    previous=item['reorder_level_base']
    db.execute('UPDATE items SET reorder_level_base=? WHERE id=?',(level,item_id))
    audit(db,actor,'stock warning limit',f'{item["name"]}: {previous} to {level} base units')
