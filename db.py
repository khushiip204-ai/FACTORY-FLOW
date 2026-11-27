import os
import sqlite3
from pathlib import Path
from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parent
DB_PATH = os.environ.get('DATABASE_PATH', str(ROOT / 'factory.db'))

def connect():
    db = sqlite3.connect(DB_PATH, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('PRAGMA busy_timeout=15000')
    return db

def initialise():
    db = connect()
    try:
        db.executescript((ROOT / 'schema.sql').read_text())
        # Additive upgrades preserve the existing ledger and transactional data.
        if 'reorder_level_base' not in {r['name'] for r in db.execute('PRAGMA table_info(items)')}:
            db.execute('ALTER TABLE items ADD COLUMN reorder_level_base INTEGER NOT NULL DEFAULT 0 CHECK(reorder_level_base >= 0)')
        if db.execute('SELECT COUNT(*) FROM users').fetchone()[0]:
            with db:
                if not db.execute("SELECT 1 FROM users WHERE username='accountant'").fetchone():
                    cur=db.execute("INSERT INTO users(username,password_hash,role) VALUES(?,?,'auditor')",('accountant',generate_password_hash('demo1234')))
                    db.execute("INSERT INTO user_permissions(user_id,permission) VALUES(?,'approve_supplier')",(cur.lastrowid,))
            return
        with db:
            for username, role in [('sales_a','salesman'),('sales_b','salesman'),('admin','admin'),('production','production'),('auditor','auditor'),('owner','owner')]:
                db.execute('INSERT INTO users(username,password_hash,role) VALUES(?,?,?)', (username,generate_password_hash('demo1234'),role))
            cur=db.execute("INSERT INTO users(username,password_hash,role) VALUES(?,?,'auditor')",('accountant',generate_password_hash('demo1234')))
            db.execute("INSERT INTO user_permissions(user_id,permission) VALUES(?,'approve_supplier')",(cur.lastrowid,))
            items = [('Flour','raw','kg',4200,'',0,0),('Cooking oil','raw','L',14000,'',0,0),('Salt and spice mix','raw','kg',20000,'',0,0),('200 g pouch','packaging','piece',250,'',0,0),('Carton (20 packets)','packaging','piece',1500,'',0,0),('Murukku 200 g','finished','packet',0,'210690',500,5000)]
            db.executemany('INSERT INTO items(name,kind,unit,last_rate_paise,hsn,gst_bp,selling_paise) VALUES(?,?,?,?,?,?,?)',items)
            # Demo warning points: 20 kg flour, 10 L oil, 1 kg spice, 100 pouches, 5 cartons.
            db.executemany('UPDATE items SET reorder_level_base=? WHERE id=?',[(20000,1),(10000,2),(1000,3),(100,4),(5,5)])
            db.executemany('INSERT INTO customers(name,state,gstin) VALUES(?,?,?)',[('Retailer A','Tamil Nadu',''),('Distributor B','Karnataka','')])
            db.execute("INSERT INTO suppliers(name) VALUES('Sample supplier')")
            db.execute('INSERT INTO recipes(product_id,yield_packets) VALUES(6,200)')
            db.executemany('INSERT INTO recipe_lines(recipe_id,item_id,qty_base) VALUES(1,?,?)', [(1,40000),(2,10000),(3,1200),(4,200),(5,10)])
            db.executemany("INSERT INTO stock_ledger(day,item_id,delta_base,source_type,source_id) VALUES('2026-01-01',?,?,'opening',NULL)",[(1,100000),(2,30000),(3,5000),(4,500),(5,30),(6,50)])
    finally:
        db.close()
