import os
import sqlite3
import threading
import webbrowser
import time
import secrets
from api import app  # Import Flask app kamu
import fft

DB_PATH = os.path.join(os.path.dirname(__file__), "vibra.db")

# === Generate SECRET_KEY baru setiap start ===
app.config["SECRET_KEY"] = secrets.token_hex(32)

# === Auto-create Database ===
def init_database():
    """Membuat database SQLite otomatis jika belum ada."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    # ===== Buat tabel users =====
    c.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE,
        password TEXT NOT NULL
    )
    """)
    
    # ===== Buat Tabel Data Mentah =====
    c.execute("""CREATE TABLE IF NOT EXISTS data_raw (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    time TEXT,
    p_x REAL,
    p_y REAL,
    p_z REAL,
    r_x REAL,
    r_y REAL,
    r_z REAL,
    t REAL,
    v_x REAL,
    v_y REAL,
    v_z REAL,
    motor_id INTEGER
    );
    """)
    
    # ===== Buat tabel hasil_fft =====
    # ===== Buat tabel hasil_fft =====
    c.execute("""CREATE TABLE IF NOT EXISTS hasil_fft (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    motor_id INTEGER,
    p_x REAL,
    p_y REAL,
    p_z REAL,
    r_x REAL,
    r_y REAL,
    r_z REAL,
    t REAL,
    v_x REAL,
    v_y REAL,  
    v_z REAL,
    hasil_analisa TEXT NOT NULL,
    waktu TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    is_predicted INTEGER DEFAULT 0,
    FOREIGN KEY (motor_id) REFERENCES motor_spec(id)
        ON DELETE CASCADE ON UPDATE CASCADE
    )
    """)


    # ===== Buat tabel motor_spec =====
    c.execute("""
    CREATE TABLE IF NOT EXISTS motor_spec (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nama_motor TEXT NOT NULL,
        daya REAL,
        tegangan INTEGER,
        arus REAL,
        frekuensi INTEGER,
        rpm INTEGER,
        cosphi REAL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        machine_group INTEGER,
        foundation TEXT CHECK(foundation IN ('Rigid','Flexible')),
        health_percent REAL DEFAULT 100
    )
    """)

    # ===== Buat tabel iso10816_limits =====
    c.execute("""
    CREATE TABLE IF NOT EXISTS iso10816_limits (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        machine_group INTEGER NOT NULL,
        foundation TEXT CHECK(foundation IN ('Rigid','Flexible')) NOT NULL,
        zone TEXT CHECK(zone IN ('A','B','C','D')) NOT NULL,
        v_min REAL NOT NULL,
        v_max REAL NOT NULL
    )
    """)

    # ===== Buat tabel hasil_velocity =====
    c.execute("""
    CREATE TABLE IF NOT EXISTS hasil_velocity (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        vrms_x REAL,
        vrms_y REAL,
        vrms_z REAL,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    """)

    # ===== Buat tabel motor_vibration_log =====
    c.execute("""
    CREATE TABLE IF NOT EXISTS motor_vibration_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        motor_id INTEGER NOT NULL,
        vibration_value REAL NOT NULL,
        vrms_x REAL NOT NULL,
        vrms_y REAL NOT NULL,
        vrms_z REAL NOT NULL,
        recorded_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (motor_id) REFERENCES motor_spec(id)
            ON DELETE CASCADE ON UPDATE CASCADE
    )
    """)

    # ===== Isi default data ISO10816 jika kosong =====
    c.execute("SELECT COUNT(*) FROM iso10816_limits")
    if c.fetchone()[0] == 0:
        c.executescript("""
        INSERT INTO iso10816_limits (machine_group, foundation, zone, v_min, v_max) VALUES
        (1,'Rigid','A',0,1.4),(1,'Rigid','B',1.4,2.3),(1,'Rigid','C',2.3,4.5),(1,'Rigid','D',4.5,999),
        (1,'Flexible','A',0,1.8),(1,'Flexible','B',1.8,2.8),(1,'Flexible','C',2.8,4.5),(1,'Flexible','D',4.5,999),
        (2,'Rigid','A',0,1.8),(2,'Rigid','B',1.8,2.8),(2,'Rigid','C',2.8,4.5),(2,'Rigid','D',4.5,999),
        (2,'Flexible','A',0,2.3),(2,'Flexible','B',2.3,3.5),(2,'Flexible','C',3.5,4.5),(2,'Flexible','D',4.5,999),
        (3,'Rigid','A',0,1.4),(3,'Rigid','B',1.4,2.3),(3,'Rigid','C',2.3,4.5),(3,'Rigid','D',4.5,999),
        (3,'Flexible','A',0,1.8),(3,'Flexible','B',1.8,2.8),(3,'Flexible','C',2.8,4.5),(3,'Flexible','D',4.5,999),
        (4,'Rigid','A',0,1.8),(4,'Rigid','B',1.8,2.8),(4,'Rigid','C',2.8,4.5),(4,'Rigid','D',4.5,999),
        (4,'Flexible','A',0,2.3),(4,'Flexible','B',2.3,3.5),(4,'Flexible','C',3.5,4.5),(4,'Flexible','D',4.5,999);
        """)
        print("✅ Data ISO10816 dimasukkan ke database.")

    conn.commit()
    conn.close()
    print("✅ Database berhasil dibuat / diperbarui:", DB_PATH)
    
def run_fft_background():
    """
    Jalankan fft.py secara otomatis di thread terpisah
    agar tidak mengganggu Flask main thread.
    """
    try:
        print("Menjalankan fft.py di background...")
        fft.main()  # Pastikan fft.py punya fungsi main()
    except Exception as e:
        print(f"Gagal menjalankan fft.py: {e}")




# === Jalankan Flask Server ===
def run_flask():
    app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False)


if __name__ == "__main__":
    print("🟡 Menyiapkan database...")
    init_database()  # ⬅️ pastikan ada baris ini

    print("🟢 Menjalankan server Flask...")
    threading.Thread(target=run_flask, daemon=True).start()

    time.sleep(2)
    webbrowser.open("http://127.0.0.1:5000")
    
    # Jalankan FFT di thread background
    fft_thread = threading.Thread(target=run_fft_background, daemon=True)
    fft_thread.start()

    while True:
        time.sleep(1)
