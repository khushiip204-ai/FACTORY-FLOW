import csv
import io
import os
import secrets
from xml.sax.saxutils import escape
from datetime import date
from functools import wraps
from decimal import Decimal
from flask import Flask, Response, abort, flash, redirect, render_template, request, send_file, session, url_for
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from werkzeug.security import check_password_hash
import db as database
import domain as d

app=Flask(__name__)
app.secret_key=os.environ.get('FLASK_SECRET_KEY','local-demo-secret-change-me')
app.config.update(SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Lax')
database.initialise()

def conn(): return database.connect()
@app.context_processor
def common(): return {'user':session.get('user'),'today':d.today(),'csrf':session.get('csrf','')}
app.jinja_env.filters['qty']=d.display_qty
app.jinja_env.filters['money']=d.money
app.jinja_env.globals['rounded']=d.rounded
app.jinja_env.globals['item_cost']=d.item_cost

def role(*roles):
    def outer(fn):
        @wraps(fn)
        def inner(*args,**kwargs):
            if not session.get('user'): return redirect(url_for('login'))
            if session['user']['role'] not in roles: abort(403)
            return fn(*args,**kwargs)
        return inner
    return outer

@app.before_request
def protect():
    if request.method=='POST' and (not session.get('csrf') or not secrets.compare_digest(session['csrf'],request.form.get('csrf',''))): abort(400,'Invalid form token. Reload the page and try again.')

@app.route('/login',methods=['GET','POST'])
def login():
    session.setdefault('csrf',secrets.token_urlsafe(32))
    if request.method=='POST':
        with conn() as db: u=db.execute('SELECT * FROM users WHERE username=?',(request.form.get('username','').strip(),)).fetchone()
        if u and check_password_hash(u['password_hash'],request.form.get('password','')):
            with conn() as db: can_approve=bool(db.execute("SELECT 1 FROM user_permissions WHERE user_id=? AND permission='approve_supplier'",(u['id'],)).fetchone())
            session.clear(); session['user']={'id':u['id'],'username':u['username'],'role':u['role'],'can_approve_suppliers':can_approve}; session['csrf']=secrets.token_urlsafe(32)
            return redirect(url_for('index'))
        flash('Username or password is incorrect.','error')
    return render_template('login.html')

@app.post('/logout')
def logout(): session.clear(); return redirect(url_for('login'))

def fail(exc):
    if isinstance(exc,(d.RuleError,ValueError)): flash(str(exc),'error')
    else: raise exc

def day():
    value=request.form.get('day',d.today())
    try: date.fromisoformat(value)
    except ValueError: raise d.RuleError('Enter a valid date.')
    return value

@app.get('/')
@role('salesman','admin','production','auditor','owner')
def index():
    with conn() as db:
        stocks=db.execute('SELECT i.*, COALESCE(SUM(l.delta_base),0) balance FROM items i LEFT JOIN stock_ledger l ON l.item_id=i.id GROUP BY i.id ORDER BY i.kind,i.name').fetchall()
        orders=db.execute("SELECT COUNT(*) FROM orders WHERE status='submitted'").fetchone()[0]
        outstanding=db.execute('SELECT COALESCE(SUM(i.total_paise-(SELECT COALESCE(SUM(p.amount_paise),0) FROM payments p WHERE p.invoice_id=i.id)),0) FROM invoices i WHERE i.status="posted"').fetchone()[0]
        runs=db.execute('SELECT r.*,i.name FROM runs r JOIN items i ON i.id=r.product_id ORDER BY r.id DESC LIMIT 5').fetchall()
    return render_template('dashboard.html',stocks=stocks,orders=orders,outstanding=outstanding,runs=runs)

@app.route('/purchases',methods=['GET','POST'])
@role('admin','production')
def purchases():
    db=conn()
    try:
        if request.method=='POST':
            try:
                db.execute('BEGIN IMMEDIATE'); item=db.execute('SELECT * FROM items WHERE id=?',(int(request.form['item_id']),)).fetchone()
                if not item: raise d.RuleError('Choose a valid material.')
                canonical=d.canonical_qty(request.form['quantity'],item['unit'],request.form.get('quantity_unit') or item['unit'])
                d.purchase(db,session['user']['id'],item['id'],int(request.form['supplier_id']),canonical,request.form['rate'],day()); db.commit(); flash('Purchase recorded and stock updated.'); return redirect(url_for('purchases'))
            except (d.RuleError,ValueError,KeyError) as e: db.rollback(); fail(e)
        items=db.execute("SELECT * FROM items WHERE kind IN ('raw','packaging') ORDER BY name").fetchall(); suppliers=db.execute('SELECT * FROM suppliers ORDER BY name').fetchall()
        purchases=db.execute('SELECT p.*,i.name,i.unit,s.name supplier FROM purchases p JOIN items i ON i.id=p.item_id JOIN suppliers s ON s.id=p.supplier_id ORDER BY p.id DESC').fetchall()
        return render_template('purchases.html',items=items,suppliers=suppliers,purchases=purchases)
    finally: db.close()

@app.route('/production',methods=['GET','POST'])
@role('admin','production')
def production():
    db=conn()
    try:
        products=db.execute("SELECT i.* FROM items i JOIN recipes r ON r.product_id=i.id WHERE i.kind='finished' ORDER BY i.name").fetchall()
        pid=request.values.get('product_id',type=int) or (products[0]['id'] if products else None)
        rec=lines=None
        if pid:
            try: rec,lines=d.recipe(db,pid)
            except d.RuleError as e: flash(str(e),'error')
        if request.method=='POST':
            try:
                actual={str(line['id']):d.canonical_qty(request.form.get('item_'+str(line['id']),''),line['unit'],request.form.get('unit_'+str(line['id'])) or line['unit']) for line in lines}
                db.execute('BEGIN IMMEDIATE'); rid=d.production(db,session['user']['id'],pid,request.form['batches'],request.form['output'],actual,request.form['labour'],request.form['overhead'],request.form.get('note',''),day()); db.commit(); flash('Production recorded; material and finished stock updated.'); return redirect(url_for('run_detail',run_id=rid))
            except (d.RuleError,ValueError,KeyError,TypeError) as e: db.rollback(); fail(e)
        runs=db.execute('SELECT r.*,i.name FROM runs r JOIN items i ON i.id=r.product_id ORDER BY r.id DESC').fetchall()
        return render_template('production.html',products=products,pid=pid,rec=rec,lines=lines,runs=runs)
    finally: db.close()

@app.get('/production/<int:run_id>')
@role('admin','production','owner','auditor')
def run_detail(run_id):
    with conn() as db:
        run=db.execute('SELECT r.*,i.name,i.selling_paise FROM runs r JOIN items i ON i.id=r.product_id WHERE r.id=?',(run_id,)).fetchone()
        if not run: abort(404)
        lines=db.execute('SELECT l.*,i.name,i.unit FROM run_lines l JOIN items i ON i.id=l.item_id WHERE run_id=? ORDER BY i.id',(run_id,)).fetchall()
    return render_template('run.html',run=run,lines=lines)

@app.route('/orders',methods=['GET','POST'])
@role('salesman','admin')
def orders():
    db=conn()
    try:
        products=db.execute("SELECT * FROM items WHERE kind='finished' ORDER BY name").fetchall(); customers=db.execute('SELECT * FROM customers ORDER BY name').fetchall()
        if request.method=='POST':
            try:
                quantities=[]
                for p in products:
                    raw=request.form.get('qty_'+str(p['id']),'').strip()
                    if raw not in ('','0'):
                        q=d.positive_int(raw,'Quantity'); unit=request.form.get('unit_'+str(p['id']),'packet')
                        if unit not in ('packet','carton'): raise d.RuleError('Choose packets or cartons.')
                        quantities.append((p['id'],str(q*(p['carton_size'] if unit=='carton' else 1))))
                db.execute('BEGIN IMMEDIATE'); oid=d.create_order(db,session['user']['id'],int(request.form['customer_id']),quantities,day()); db.commit(); flash('Order submitted.'); return redirect(url_for('order_detail',order_id=oid))
            except (d.RuleError,ValueError,KeyError) as e: db.rollback(); fail(e)
        query='SELECT o.*,c.name customer,u.username salesman FROM orders o JOIN customers c ON c.id=o.customer_id JOIN users u ON u.id=o.salesman_id'
        args=()
        if session['user']['role']=='salesman': query+=' WHERE o.salesman_id=?'; args=(session['user']['id'],)
        rows=db.execute(query+' ORDER BY o.id DESC',args).fetchall()
        sales=[]
        if session['user']['role']=='salesman':
            sales=db.execute("SELECT c.name,COALESCE(SUM(i.taxable_paise),0) taxable,COUNT(i.id) invoices FROM invoices i JOIN orders o ON o.id=i.order_id JOIN customers c ON c.id=o.customer_id WHERE o.salesman_id=? AND i.status='posted' GROUP BY c.id ORDER BY c.name",(session['user']['id'],)).fetchall()
        return render_template('orders.html',products=products,customers=customers,orders=rows,sales=sales)
    finally: db.close()

@app.get('/orders/<int:order_id>')
@role('salesman','admin','owner','auditor','production')
def order_detail(order_id):
    with conn() as db:
        order=db.execute('SELECT o.*,c.name customer,c.state,u.username salesman FROM orders o JOIN customers c ON c.id=o.customer_id JOIN users u ON u.id=o.salesman_id WHERE o.id=?',(order_id,)).fetchone()
        if not order: abort(404)
        if session['user']['role']=='salesman' and order['salesman_id']!=session['user']['id']: abort(403)
        checks=d.check_stock(db,order_id); plans={}
        for line,available,short in checks:
            if short:
                try: plans[line['product_id']]=d.plan(db,line['product_id'],short)
                except d.RuleError: pass
        inv=db.execute('SELECT * FROM invoices WHERE order_id=?',(order_id,)).fetchone()
        events=db.execute('SELECT e.*,u.username FROM order_events e LEFT JOIN users u ON u.id=e.actor WHERE e.order_id=? ORDER BY e.id',(order_id,)).fetchall()
    return render_template('order.html',order=order,checks=checks,plans=plans,invoice=inv,events=events)

@app.post('/orders/<int:order_id>/action')
@role('admin')
def order_action(order_id):
    db=conn()
    try:
        db.execute('BEGIN IMMEDIATE'); action=request.form.get('action'); actor=session['user']['id']; date_value=day()
        if action=='approve': d.approve(db,actor,order_id)
        elif action=='reject':
            res=db.execute("UPDATE orders SET status='rejected' WHERE id=? AND status='submitted'",(order_id,))
            if not res.rowcount: raise d.RuleError('Only submitted orders can be rejected.')
            d.audit(db,actor,'reject',f'Order {order_id} rejected'); d.order_event(db,actor,order_id,'Order rejected')
        elif action=='invoice': d.make_invoice(db,actor,order_id,date_value)
        elif action=='dispatch': d.dispatch(db,actor,order_id,date_value)
        elif action=='edit':
            order=db.execute('SELECT status FROM orders WHERE id=?',(order_id,)).fetchone()
            if not order or order['status']!='submitted': raise d.RuleError('Only submitted orders can be edited.')
            for l in db.execute('SELECT * FROM order_lines WHERE order_id=?',(order_id,)).fetchall():
                q=d.positive_int(request.form.get('qty_'+str(l['id'])),'Quantity'); price=d.decimal_to_int(request.form.get('price_'+str(l['id'])),100,'Price',True)
                db.execute('UPDATE order_lines SET qty=?,price_paise=? WHERE id=?',(q,price,l['id']))
            d.audit(db,actor,'edit order',f'Order {order_id} quantities/prices edited'); d.order_event(db,actor,order_id,'Order details changed')
        else: raise d.RuleError('Unknown action.')
        db.commit(); flash('Order updated.')
    except (d.RuleError,ValueError,KeyError,TypeError) as e: db.rollback(); fail(e)
    finally: db.close()
    return redirect(url_for('order_detail',order_id=order_id))

@app.route('/invoices',methods=['GET','POST'])
@role('admin','auditor','owner')
def invoices():
    db=conn()
    try:
        if request.method=='POST':
            if session['user']['role']!='admin': abort(403)
            try:
                db.execute('BEGIN IMMEDIATE')
                if request.form.get('action')=='cancel':
                    d.cancel_invoice(db,session['user']['id'],int(request.form['invoice_id']),request.form.get('reason',''),day()); flash('Invoice cancelled with a credit note.')
                else:
                    d.pay(db,session['user']['id'],int(request.form['invoice_id']),request.form['amount'],day()); flash('Payment recorded.')
                db.commit(); return redirect(url_for('invoices'))
            except (d.RuleError,ValueError,KeyError) as e: db.rollback(); fail(e)
        rows=db.execute('SELECT i.*,c.name customer,COALESCE((SELECT SUM(amount_paise) FROM payments p WHERE p.invoice_id=i.id),0) paid FROM invoices i JOIN orders o ON o.id=i.order_id JOIN customers c ON c.id=o.customer_id ORDER BY i.id DESC').fetchall()
        return render_template('invoices.html',invoices=rows)
    finally: db.close()

def invoice_pdf_data(db,iid):
    inv=db.execute('SELECT i.*,c.name customer,c.state,c.gstin FROM invoices i JOIN orders o ON o.id=i.order_id JOIN customers c ON c.id=o.customer_id WHERE i.id=?',(iid,)).fetchone()
    if not inv: abort(404)
    lines=db.execute('SELECT l.*,i.name,i.hsn,i.gst_bp FROM order_lines l JOIN items i ON i.id=l.product_id WHERE l.order_id=?',(inv['order_id'],)).fetchall()
    return inv,lines

@app.get('/invoice/<int:iid>.pdf')
@role('admin','auditor','owner','salesman')
def invoice_pdf(iid):
    with conn() as db:
        inv,lines=invoice_pdf_data(db,iid)
        if session['user']['role']=='salesman':
            own=db.execute('SELECT salesman_id FROM orders WHERE id=?',(inv['order_id'],)).fetchone()[0]
            if own!=session['user']['id']: abort(403)
    out=io.BytesIO(); pdf=canvas.Canvas(out,pagesize=A4); y=800
    for text in ['TAX INVOICE - DEMO',f'Invoice: {inv["invoice_no"]}    Date: {inv["day"]}','Supplier: Sample Foods, Tamil Nadu', 'Supplier GSTIN: DEMO - enter a valid GSTIN before real use',f'Customer: {inv["customer"]}  |  Place of supply: {inv["state"]}',f'Customer GSTIN: {inv["gstin"] or "Not provided"}','', 'Product / HSN / quantity / unit rate / GST rate / taxable value']:
        pdf.drawString(42,y,text); y-=20
    for l in lines:
        pdf.drawString(42,y,f'{l["name"]} / {l["hsn"]} / {l["qty"]} / Rs {d.money(l["price_paise"])} / {d.money(l["gst_bp"])}% / Rs {d.money(l["qty"]*l["price_paise"])}'); y-=20
    y-=10
    for label,key in [('Taxable value','taxable_paise'),('CGST','cgst_paise'),('SGST','sgst_paise'),('IGST','igst_paise'),('Total','total_paise')]: pdf.drawString(42,y,f'{label}: Rs {d.money(inv[key])}'); y-=20
    pdf.drawString(42,y-10,'Prototype invoice: not for real tax filing.'); pdf.showPage(); pdf.save(); out.seek(0)
    return send_file(out,mimetype='application/pdf',as_attachment=True,download_name=f'{inv["invoice_no"]}.pdf')

@app.get('/stock')
@role('admin','production','auditor','owner')
def stock():
    with conn() as db:
        stocks=db.execute('SELECT i.*,COALESCE(SUM(l.delta_base),0) balance FROM items i LEFT JOIN stock_ledger l ON l.item_id=i.id GROUP BY i.id ORDER BY i.kind,i.name').fetchall()
        ledger=db.execute('SELECT l.*,i.name,i.unit,u.username FROM stock_ledger l JOIN items i ON i.id=l.item_id LEFT JOIN users u ON u.id=l.actor ORDER BY l.id DESC LIMIT 500').fetchall()
    return render_template('stock.html',stocks=stocks,ledger=ledger)

@app.route('/masters',methods=['GET','POST'])
@role('admin')
def masters():
    db=conn()
    try:
        if request.method=='POST':
            try:
                db.execute('BEGIN IMMEDIATE'); kind=request.form.get('kind'); name=request.form.get('name','').strip()
                if kind!='recipe' and not name: raise d.RuleError('Enter a name.')
                if kind=='customer': db.execute('INSERT INTO customers(name,state,gstin) VALUES(?,?,?)',(name,request.form.get('state','').strip(),request.form.get('gstin','').strip()))
                elif kind=='supplier': raise d.RuleError('A supervisor must request a supplier and the accountant must approve it.')
                elif kind=='material':
                    category=request.form.get('category'); unit=request.form.get('unit')
                    if category not in ('raw','packaging') or unit not in ('kg','L','piece'): raise d.RuleError('Choose a valid material type and unit.')
                    rate=d.decimal_to_int(request.form.get('rate'),100,'Rate',True)
                    db.execute('INSERT INTO items(name,kind,unit,last_rate_paise) VALUES(?,?,?,?)',(name,category,unit,rate))
                elif kind=='product':
                    price=d.decimal_to_int(request.form.get('price'),100,'Price',True); tax=d.decimal_to_int(request.form.get('gst'),100,'GST percentage',True)
                    if tax>10000: raise d.RuleError('GST percentage must be at most 100.')
                    carton=d.positive_int(request.form.get('carton_size','20'),'Packets per carton')
                    db.execute("INSERT INTO items(name,kind,unit,selling_paise,hsn,gst_bp,carton_size) VALUES(?,'finished','packet',?,?,?,?)",(name,price,request.form.get('hsn','').strip(),tax,carton))
                elif kind=='recipe':
                    pid=int(request.form['product_id']); expected=d.positive_int(request.form['yield_packets'],'Expected packets')
                    if not db.execute("SELECT 1 FROM items WHERE id=? AND kind='finished'",(pid,)).fetchone(): raise d.RuleError('Select a valid product.')
                    if db.execute('SELECT 1 FROM recipes WHERE product_id=?',(pid,)).fetchone(): raise d.RuleError('This product already has a recipe. Existing recipes cannot be overwritten in this prototype.')
                    cur=db.execute('INSERT INTO recipes(product_id,yield_packets) VALUES(?,?)',(pid,expected)); count=0
                    for item in db.execute("SELECT * FROM items WHERE kind IN ('raw','packaging')").fetchall():
                        raw=request.form.get('item_'+str(item['id']),'').strip()
                        if raw and raw!='0':
                            qty=d.decimal_to_int(raw,d.scale(item['unit']),item['name']); db.execute('INSERT INTO recipe_lines VALUES(?,?,?)',(cur.lastrowid,item['id'],qty)); count+=1
                    if not count: raise d.RuleError('Enter at least one recipe material.')
                else: raise d.RuleError('Unknown master-data action.')
                d.audit(db,session['user']['id'],'master data',f'Added {kind}: {name or request.form.get("product_id")}'); db.commit(); flash('Saved successfully.'); return redirect(url_for('masters'))
            except (d.RuleError,ValueError,KeyError) as e: db.rollback(); fail(e)
            except database.sqlite3.IntegrityError: db.rollback(); flash('That item name is already in use, or a field is invalid.','error')
        customers=db.execute('SELECT * FROM customers ORDER BY name').fetchall(); suppliers=db.execute('SELECT * FROM suppliers ORDER BY name').fetchall()
        materials=db.execute("SELECT * FROM items WHERE kind IN ('raw','packaging') ORDER BY name").fetchall(); products=db.execute("SELECT * FROM items WHERE kind='finished' ORDER BY name").fetchall()
        recipes=db.execute('SELECT r.*,i.name FROM recipes r JOIN items i ON i.id=r.product_id').fetchall()
        recipe_lines=db.execute('SELECT r.product_id,l.*,i.name,i.unit FROM recipe_lines l JOIN recipes r ON r.id=l.recipe_id JOIN items i ON i.id=l.item_id ORDER BY i.name').fetchall()
        return render_template('masters.html',customers=customers,suppliers=suppliers,materials=materials,products=products,recipes=recipes,recipe_lines=recipe_lines)
    finally: db.close()

@app.post('/stock/warning-limit')
@role('admin')
def stock_warning_limit():
    db=conn()
    try:
        db.execute('BEGIN IMMEDIATE')
        d.set_reorder_level(db,session['user']['id'],int(request.form.get('item_id','0')),request.form.get('threshold',''))
        db.commit();flash('Low-stock warning limit saved.')
    except (d.RuleError,ValueError) as e: db.rollback();fail(e)
    finally: db.close()
    return redirect(url_for('stock'))

@app.route('/supplier-requests',methods=['GET','POST'])
@role('production','auditor')
def supplier_requests():
    can_review=session['user'].get('can_approve_suppliers',False)
    if session['user']['role']=='auditor' and not can_review: abort(403)
    db=conn()
    try:
        if request.method=='POST':
            if session['user']['role']!='production': abort(403)
            try:
                db.execute('BEGIN IMMEDIATE')
                d.supplier_request(db,session['user']['id'],request.form.get('name',''),request.form.get('contact',''),request.form.get('notes',''))
                db.commit();flash('Supplier request sent to the accountant.');return redirect(url_for('supplier_requests'))
            except (d.RuleError,ValueError) as e: db.rollback();fail(e)
        query='SELECT r.*,u.username submitter,v.username reviewer FROM supplier_requests r JOIN users u ON u.id=r.submitted_by LEFT JOIN users v ON v.id=r.reviewed_by'
        args=()
        if not can_review: query+=' WHERE r.submitted_by=?';args=(session['user']['id'],)
        rows=db.execute(query+' ORDER BY r.id DESC',args).fetchall()
        return render_template('supplier_requests.html',requests=rows,can_review=can_review)
    finally: db.close()

@app.post('/supplier-requests/<int:request_id>/review')
@role('auditor')
def supplier_review(request_id):
    if not session['user'].get('can_approve_suppliers'): abort(403)
    db=conn()
    try:
        db.execute('BEGIN IMMEDIATE');d.supplier_decision(db,session['user']['id'],request_id,request.form.get('decision',''))
        db.commit();flash('Supplier request reviewed.')
    except (d.RuleError,ValueError) as e: db.rollback();fail(e)
    finally: db.close()
    return redirect(url_for('supplier_requests'))

def report_data(db,kind,start,end):
    if kind=='sales':
        headers=['Date','Invoice','Customer','Product','Quantity','Taxable Rs','CGST Rs','SGST Rs','IGST Rs','Invoice total Rs']
        # Tax and invoice total appear once per invoice; multi-line rows leave tax cells blank after the first line.
        rows=[]
        for inv in db.execute('SELECT i.*,c.name customer FROM invoices i JOIN orders o ON o.id=i.order_id JOIN customers c ON c.id=o.customer_id WHERE i.day BETWEEN ? AND ? ORDER BY i.day,i.id',(start,end)).fetchall():
            for n,l in enumerate(db.execute('SELECT ol.*,it.name FROM order_lines ol JOIN items it ON it.id=ol.product_id WHERE ol.order_id=? ORDER BY ol.id',(inv['order_id'],)).fetchall()):
                rows.append([inv['day'],inv['invoice_no'],inv['customer'],l['name'],l['qty'],d.money(l['qty']*l['price_paise']),d.money(inv['cgst_paise']) if n==0 else '',d.money(inv['sgst_paise']) if n==0 else '',d.money(inv['igst_paise']) if n==0 else '',d.money(inv['total_paise']) if n==0 else ''])
        for x in db.execute('SELECT cn.day,cn.credit_no,i.total_paise,c.name customer FROM credit_notes cn JOIN invoices i ON i.id=cn.invoice_id JOIN orders o ON o.id=i.order_id JOIN customers c ON c.id=o.customer_id WHERE cn.day BETWEEN ? AND ?',(start,end)).fetchall():
            rows.append([x['day'],x['credit_no'],x['customer'],'Credit note', '', '', '', '', '', '-'+d.money(x['total_paise'])])
    elif kind=='gst':
        headers=['Date','Invoice','Customer','Place of supply','Taxable Rs','CGST Rs','SGST Rs','IGST Rs','Total Rs']
        entries=db.execute('SELECT i.*,c.name customer,c.state FROM invoices i JOIN orders o ON o.id=i.order_id JOIN customers c ON c.id=o.customer_id WHERE i.day BETWEEN ? AND ? ORDER BY i.day,i.id',(start,end)).fetchall()
        rows=[[x['day'],x['invoice_no'],x['customer'],x['state'],*[d.money(x[k]) for k in ('taxable_paise','cgst_paise','sgst_paise','igst_paise','total_paise')]] for x in entries]
        for x in db.execute('SELECT cn.day,cn.credit_no,i.*,c.name customer,c.state FROM credit_notes cn JOIN invoices i ON i.id=cn.invoice_id JOIN orders o ON o.id=i.order_id JOIN customers c ON c.id=o.customer_id WHERE cn.day BETWEEN ? AND ?',(start,end)).fetchall():
            rows.append([x['day'],x['credit_no'],x['customer'],x['state'],*['-'+d.money(x[k]) for k in ('taxable_paise','cgst_paise','sgst_paise','igst_paise','total_paise')]])
    elif kind=='purchases':
        headers=['Date','Supplier','Material','Quantity','Unit','Rate Rs','Total Rs']
        entries=db.execute('SELECT p.*,i.name,i.unit,s.name supplier FROM purchases p JOIN items i ON i.id=p.item_id JOIN suppliers s ON s.id=p.supplier_id WHERE p.day BETWEEN ? AND ? ORDER BY p.day,p.id',(start,end)).fetchall()
        rows=[[x['day'],x['supplier'],x['name'],d.display_qty(x['qty_base'],x['unit']),x['unit'],d.money(x['rate_paise']),d.money(d.item_cost(x['qty_base'],x['rate_paise'],x['unit']))] for x in entries]
    elif kind=='stock':
        headers=['Item','Type','Opening balance','Receipts','Issues','Closing balance','Unit']
        items=db.execute('SELECT * FROM items ORDER BY kind,name').fetchall(); rows=[]
        for x in items:
            opening=db.execute('SELECT COALESCE(SUM(delta_base),0) FROM stock_ledger WHERE item_id=? AND day<?',(x['id'],start)).fetchone()[0]
            receipts=db.execute('SELECT COALESCE(SUM(delta_base),0) FROM stock_ledger WHERE item_id=? AND day BETWEEN ? AND ? AND delta_base>0',(x['id'],start,end)).fetchone()[0]
            issues=db.execute('SELECT COALESCE(-SUM(delta_base),0) FROM stock_ledger WHERE item_id=? AND day BETWEEN ? AND ? AND delta_base<0',(x['id'],start,end)).fetchone()[0]
            rows.append([x['name'],x['kind'],d.display_qty(opening,x['unit']),d.display_qty(receipts,x['unit']),d.display_qty(issues,x['unit']),d.display_qty(opening+receipts-issues,x['unit']),x['unit']])
    elif kind=='ledger':
        headers=['Date','Item','Movement','Unit','Source','Source ID','User']
        entries=db.execute('SELECT l.*,i.name,i.unit,u.username FROM stock_ledger l JOIN items i ON i.id=l.item_id LEFT JOIN users u ON u.id=l.actor WHERE l.day BETWEEN ? AND ? ORDER BY l.day,l.id',(start,end)).fetchall()
        rows=[[x['day'],x['name'],d.display_qty(x['delta_base'],x['unit']),x['unit'],x['source_type'],x['source_id'] or '',x['username'] or 'seed'] for x in entries]
    elif kind=='production':
        headers=['Date','Run','Product','Expected packets','Actual packets','Material','Planned','Actual','Unit','Variance %','Material cost Rs','Labour Rs','Other overhead Rs','Note']
        entries=db.execute('SELECT r.*,it.name product,l.planned,l.actual used,l.cost_paise,i.name material,i.unit FROM runs r JOIN items it ON it.id=r.product_id JOIN run_lines l ON l.run_id=r.id JOIN items i ON i.id=l.item_id WHERE r.day BETWEEN ? AND ? ORDER BY r.day,r.id',(start,end)).fetchall()
        rows=[[x['day'],x['id'],x['product'],x['expected'],x['actual'],x['material'],d.display_qty(x['planned'],x['unit']),d.display_qty(x['used'],x['unit']),x['unit'],f"{(x['used']-x['planned'])*100/x['planned']:.2f}",d.money(x['cost_paise']),d.money(x['labour_paise']),d.money(x['overhead_paise']),x['waste_note']] for x in entries]
    elif kind=='collections':
        headers=['Date','Invoice','Customer','Payment Rs']
        entries=db.execute('SELECT p.*,i.invoice_no,c.name customer FROM payments p JOIN invoices i ON i.id=p.invoice_id JOIN orders o ON o.id=i.order_id JOIN customers c ON c.id=o.customer_id WHERE p.day BETWEEN ? AND ? ORDER BY p.day,p.id',(start,end)).fetchall()
        rows=[[x['day'],x['invoice_no'],x['customer'],d.money(x['amount_paise'])] for x in entries]
    elif kind=='outstanding':
        headers=['Invoice date','Invoice','Customer','Invoice Rs','Paid through end date Rs','Outstanding Rs','Age in days at end date']
        entries=db.execute('SELECT i.*,c.name customer,COALESCE((SELECT SUM(p.amount_paise) FROM payments p WHERE p.invoice_id=i.id AND p.day<=?),0) paid FROM invoices i JOIN orders o ON o.id=i.order_id JOIN customers c ON c.id=o.customer_id WHERE i.day<=? ORDER BY i.day,i.id',(end,end)).fetchall()
        rows=[[x['day'],x['invoice_no'],x['customer'],d.money(x['total_paise']),d.money(x['paid']),d.money(x['total_paise']-x['paid']),(date.fromisoformat(end)-date.fromisoformat(x['day'])).days] for x in entries if x['total_paise']>x['paid'] and not db.execute('SELECT 1 FROM credit_notes WHERE invoice_id=? AND day<=?',(x['id'],end)).fetchone()]
    else: raise d.RuleError('Unknown report.')
    return headers,rows

@app.get('/reports')
@role('admin','auditor','owner')
def reports():
    kind=request.args.get('kind','sales'); start=request.args.get('start','2026-01-01'); end=request.args.get('end',d.today())
    try:
        date.fromisoformat(start); date.fromisoformat(end)
        if start>end: raise ValueError('Start date must be before the end date.')
        with conn() as db: headers,rows=report_data(db,kind,start,end)
    except (d.RuleError,ValueError) as e: flash(str(e),'error'); headers,rows=[],[]
    return render_template('reports.html',kind=kind,start=start,end=end,headers=headers,rows=rows)

@app.get('/reports/export/<format>')
@role('admin','auditor','owner')
def export_report(format):
    kind=request.args.get('kind','sales'); start=request.args.get('start','2026-01-01'); end=request.args.get('end',d.today())
    try:
        date.fromisoformat(start); date.fromisoformat(end)
        if start>end: raise ValueError()
        with conn() as db: headers,rows=report_data(db,kind,start,end)
    except (d.RuleError,ValueError): abort(400)
    if format=='csv':
        stream=io.StringIO(); writer=csv.writer(stream); writer.writerow(headers)
        # Prevent untrusted names being interpreted as spreadsheet formulas.
        def csv_safe(value):
            value=str(value)
            return "'"+value if value.lstrip().startswith(('=','+','@')) else value
        writer.writerows([[csv_safe(cell) for cell in row] for row in rows])
        return Response('\ufeff'+stream.getvalue(),mimetype='text/csv',headers={'Content-Disposition':f'attachment; filename={kind}-report.csv'})
    if format=='pdf':
        from reportlab.platypus import SimpleDocTemplate,Table,TableStyle,Paragraph,Spacer
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib.pagesizes import landscape
        out=io.BytesIO(); doc=SimpleDocTemplate(out,pagesize=landscape(A4),leftMargin=20,rightMargin=20,topMargin=25,bottomMargin=25)
        styles=getSampleStyleSheet(); data=[[Paragraph(escape(str(c)),styles['BodyText']) for c in headers]]
        for row in rows: data.append([Paragraph(escape(str(c)),styles['BodyText']) for c in row])
        table=Table(data,repeatRows=1); table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#e6edf6')),('GRID',(0,0),(-1,-1),0.3,colors.grey),('VALIGN',(0,0),(-1,-1),'TOP')]))
        doc.build([Paragraph(f'{kind.title()} report: {start} to {end}',styles['Title']),Spacer(1,12),table]); out.seek(0)
        return send_file(out,mimetype='application/pdf',as_attachment=True,download_name=f'{kind}-report.pdf')
    abort(404)

if __name__=='__main__': app.run(host='0.0.0.0',port=5000,debug=False)
