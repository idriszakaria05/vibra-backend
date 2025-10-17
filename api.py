from flask import Flask, jsonify, send_from_directory, request, redirect, url_for, render_template, flash, make_response
from flask_cors import CORS
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
import threading
import fft
import json

from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle
from reportlab.lib import colors
from io import BytesIO
from datetime import datetime
import logging
from contextlib import contextmanager
from pytz import timezone
import os

# === Zona waktu lokal ===
tz_jakarta = timezone("Asia/Jakarta")

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__, static_folder="static")
CORS(app)

# === Flask-Login ===
app.config['SECRET_KEY'] = '09d90f9762eb7d5c221e848f7197ebd076ac083e11a4dba5a8b1ac95db1f168b'
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'auth'
login_manager.login_message_category = "info"

# === Path Database SQLite ===
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "vibra.db")

# === Model Pengguna ===
class User(UserMixin):
    def __init__(self, id, username, password_hash):
        self.id = id
        self.username = username
        self.password_hash = password_hash

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


# === Context Manager untuk koneksi SQLite ===
@contextmanager
def get_db_connection(dictionary=True):
    db = None
    try:
        db = sqlite3.connect(DB_PATH)
        db.row_factory = sqlite3.Row if dictionary else None
        cursor = db.cursor()
        yield db, cursor
    except sqlite3.Error as err:
        logger.error(f"Database error: {err}")
        yield None, None
    finally:
        if db:
            db.commit()
            db.close()


# === Load user untuk Flask-Login ===
@login_manager.user_loader
def load_user(user_id):
    with get_db_connection(dictionary=True) as (db, cursor):
        if not cursor:
            return None
        cursor.execute("SELECT id, username, password FROM users WHERE id = ?", (user_id,))
        user_data = cursor.fetchone()
        if user_data:
            return User(
                id=user_data["id"],
                username=user_data["username"],
                password_hash=user_data["password"]
            )
    return None


# === Auth ===
@app.route("/auth", methods=["GET", "POST"])
def auth():
    if current_user.is_authenticated:
        return redirect(url_for('serve_index'))

    if request.method == 'POST':
        form_type = request.form.get('form_type')
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()

        if not username or not password:
            flash("Username dan password harus diisi.", "danger")
            return render_template("login.html")

        with get_db_connection(dictionary=True) as (db, cursor):
            if not cursor:
                flash("Koneksi database gagal.", "danger")
                return render_template("login.html")

            if form_type == 'login':
                cursor.execute("SELECT id, username, password FROM users WHERE username = ?", (username,))
                user_data = cursor.fetchone()
                if user_data and check_password_hash(user_data["password"], password):
                    user = User(id=user_data["id"], username=user_data["username"], password_hash=user_data["password"])
                    login_user(user)
                    flash("Login berhasil!", "success")
                    next_page = request.args.get('next')
                    return redirect(next_page or url_for('serve_index'))
                else:
                    flash("Username atau password salah.", "danger")

            elif form_type == 'register':
                hashed_password = generate_password_hash(password)
                cursor.execute("SELECT id FROM users WHERE username = ?", (username,))
                if cursor.fetchone():
                    flash("Username sudah digunakan. Mohon pilih username lain.", "warning")
                    return render_template("login.html")

                cursor.execute("INSERT INTO users (username, password) VALUES (?, ?)", (username, hashed_password))
                flash("Akun berhasil dibuat. Silakan login.", "success")
                return render_template("login.html")

    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    flash("Anda telah logout.", "success")
    return redirect(url_for('auth'))


@app.route("/")
def serve_index():
    if not current_user.is_authenticated:
        return redirect(url_for('auth'))
    return render_template("motor_spec.html")


@app.route("/index")
@app.route("/index.html")
@login_required
def index():
    motor_id = request.args.get("motor_id", type=int)
    return render_template("index.html", motor_id=motor_id)



@app.route("/trend")
@login_required
def serve_trend():
    return render_template("trend.html")


@app.route("/record")
@login_required
def serve_record():
    return render_template("record.html")


@app.route("/motor_spec")
@login_required
def serve_motor():
    return render_template("motor_spec.html")


@app.route('/favicon.ico')
def favicon():
    return send_from_directory('static', 'favicon.ico')

@app.route("/api/hasil_fft", methods=["POST"])
def add_fft_for_motor():
    data = request.get_json()
    motor_id = data.get("motor_id")

    if not motor_id:
        return jsonify({"error": "motor_id diperlukan"}), 400

    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("INSERT INTO hasil_fft (motor_id) VALUES (?)", (motor_id,))
    conn.commit()
    conn.close()

    return jsonify({"message": "Data hasil_fft ditambahkan", "motor_id": motor_id})


# === API Example: Latest Data ===
@app.route("/latest")
@login_required
def latest():
    with get_db_connection(dictionary=True) as (db, cursor):
        if not cursor:
            return jsonify({"error": "Koneksi database gagal"}), 500
        cursor.execute("SELECT * FROM data_raw ORDER BY time DESC LIMIT 1")
        data = cursor.fetchone()
        if not data:
            return jsonify({
                "p_x": 0,
                "p_y": 0,
                "p_z": 0,
                "t": 0,
                "dateString": "-"
            })
        waktu = data["time"]
        data = dict(data)
        data["dateString"] = waktu if waktu else "-"
        return jsonify(data)

# (kode API lain tetap sama persis seperti yang kamu punya)
# === dst ===
# === API ===

@app.route("/historyTrend/<int:motor_id>/<int:axis>")
@login_required
def history(motor_id, axis):
    """
    Ambil data history peak per motor berdasarkan ID motor dan axis (1,2,3)
    """
    axis_mapping = {1: "p_x", 2: "p_y", 3: "p_z"}
    if axis not in axis_mapping:
        return jsonify({"error": "Sumbu tidak valid"}), 400

    column = axis_mapping[axis]

    with get_db_connection(dictionary=True) as (db, cursor):
        if not cursor:
            return jsonify({"error": "Koneksi database gagal"}), 500
        try:
            query = f"""
                SELECT time, {column} AS peak 
                FROM data_raw
                WHERE motor_id = ? 
                ORDER BY time DESC 
                LIMIT 10
            """
            cursor.execute(query, (motor_id,))
            data = cursor.fetchall()
            for d in data:
                if d.get("time"):
                    d["dateString"] = d["time"].astimezone(tz_jakarta).strftime("%Y-%m-%d %H:%M:%S")
                else:
                    d["dateString"] = "-"

            return jsonify(data)
        except Exception as e:
            logger.error(f"Error fetching history data for motor {motor_id}: {e}")
            return jsonify({"error": "Terjadi kesalahan server"}), 500


@app.route("/distribution")
@login_required
def distribution():
    with get_db_connection(dictionary=True) as (db, cursor):
        if not cursor:
            return jsonify({"error": "Koneksi database gagal"}), 500
        try:
            # Cek apakah tabel hasil_fft ada
            cursor.execute("""
                SELECT name FROM sqlite_master 
                WHERE type='table' AND name='hasil_fft'
            """)
            if not cursor.fetchone():
                return jsonify({"error": "Tabel hasil_fft tidak ditemukan"}), 500

            # Query utama
            cursor.execute("""
                SELECT hasil_analisa, COUNT(*) AS total 
                FROM hasil_fft 
                GROUP BY hasil_analisa
            """)
            data = cursor.fetchall()

            # ✅ Konversi sqlite3.Row ke dict
            result = [dict(row) for row in data]

            return jsonify(result)

        except Exception as e:
            import traceback
            logger.error(f"Error fetching distribution data: {e}")
            traceback.print_exc()
            return jsonify({"error": str(e)}), 500
        

    try:
        motor_id = 1  # default motor ID

        with get_db_connection(dictionary=True) as (db, cursor):
            if not cursor:
                return jsonify({"error": "Koneksi database gagal"}), 500

            query = """
                SELECT id, p_x, p_y, p_z, v_x, v_y, v_z, t, hasil_analisa, waktu
                FROM hasil_fft
                WHERE motor_id = ?
                ORDER BY waktu DESC
                LIMIT 1
            """
            cursor.execute(query, (motor_id,))
            row = cursor.fetchone()

            if not row:
                # kembalikan struktur default supaya frontend tidak crash
                return jsonify({
                    "id": None,
                    "p_x": 0, "p_y": 0, "p_z": 0,
                    "v_x": 0, "v_y": 0, "v_z": 0,
                    "t": 0,
                    "hasil_analisa": "-",
                    "waktu": None,
                    "motor_id": motor_id
                }), 200

            data = dict(row)
            data["motor_id"] = motor_id
            # pastikan angka -> number, bukan None untuk frontend
            for k in ("p_x","p_y","p_z","v_x","v_y","v_z","t"):
                if data.get(k) is None:
                    data[k] = 0
            return jsonify(data), 200

    except Exception as e:
        app.logger.exception("Error fetching latest motor data")
        return jsonify({"error": str(e)}), 5
    
    
    
    
    
    

# ======================
# 🔹 RAW DATA UNTUK DONUT
# ======================
@app.route("/raw_data", methods=["GET"])
@login_required
def raw_data():
    try:
        with get_db_connection(dictionary=True) as (db, cursor):
            cursor.execute("""
                SELECT hasil_analisa
                FROM hasil_fft
            """)
            rows = cursor.fetchall()

            hasil = [r["hasil_analisa"] for r in rows if r["hasil_analisa"]]
            return jsonify({"hasil_analisa": hasil}), 200

    except Exception as e:
        app.logger.exception("Error fetching raw data")
        return jsonify({"error": str(e)}), 500


# ======================
# 🔹 DATA TERBARU UNTUK VISUALISASI MOTOR
# ======================
@app.route("/latest_motor_data", methods=["GET"])
@login_required
def latest_motor_data():
    try:
        motor_id = 1  # default motor ID

        with get_db_connection(dictionary=True) as (db, cursor):
            cursor.execute("""
                SELECT 
                    v_x, v_y, v_z,
                    p_x, p_y, p_z,
                    t, hasil_analisa, waktu
                FROM hasil_fft
                WHERE motor_id = ?
                ORDER BY waktu DESC
                LIMIT 1
            """, (motor_id,))

            row = cursor.fetchone()
            if not row:
                return jsonify({
                    "v_x": 0,
                    "v_y": 0,
                    "v_z": 0,
                    "p_x": 0,
                    "p_y": 0,
                    "p_z": 0,
                    "t": 0,
                    "hasil_analisa": "No Data",
                    "waktu": None
                }), 200

            return jsonify(dict(row)), 200

    except Exception as e:
        app.logger.exception("Error fetching latest motor data")
        return jsonify({"error": str(e)}), 500


@app.route("/set_active_motor/<int:motor_id>", methods=["POST"])
@login_required
def set_active_motor(motor_id):
    """
    Simpan ID motor aktif saat user klik nama motor di UI.
    File kecil ini akan dibaca oleh proses FFT.
    """
    try:
        with open("active_motor.json", "w") as f:
            json.dump({"motor_id": motor_id}, f)
        return jsonify({"message": "Motor aktif diubah", "motor_id": motor_id})
    except Exception as e:
        app.logger.exception("Gagal set motor aktif")
        return jsonify({"error": str(e)}), 500


   
@app.route("/raw_data1")
@login_required
def raw_data1():
    try:
        with get_db_connection(dictionary=True) as (db, cursor):
            if not cursor:
                return jsonify({"error": "Koneksi database gagal"}), 500

            # Ambil 20 data terakhir
            query = """
                SELECT 
                    p_x, p_y, p_z,
                    v_x, v_y, v_z
                FROM hasil_fft
                ORDER BY id DESC
                LIMIT 20
            """
            cursor.execute(query)
            rows = cursor.fetchall()

            if not rows:
                return jsonify({
                    "peak": {"x": [], "y": [], "z": []},
                    "velocity": {"x": [], "y": [], "z": []}
                })

            # Balik urutan agar data lama -> baru
            rows = list(reversed(rows))

            # Pisahkan nilai
            peak_x = [r["p_x"] for r in rows]
            peak_y = [r["p_y"] for r in rows]
            peak_z = [r["p_z"] for r in rows]

            vel_x = [r["v_x"] for r in rows]
            vel_y = [r["v_y"] for r in rows]
            vel_z = [r["v_z"] for r in rows]

            return jsonify({
                "peak": {"x": peak_x, "y": peak_y, "z": peak_z},
                "velocity": {"x": vel_x, "y": vel_y, "z": vel_z}
            })

    except Exception as e:
        app.logger.exception("Error fetching raw data")
        return jsonify({"error": str(e)}), 500


    
@app.route("/get_latest_velocity", methods=["GET"])
@login_required
def get_latest_velocity():
    try:
        # Ambil motor_id aktif
        motor_id = 1
        if not motor_id:
            return jsonify({"error": "Motor aktif tidak ditemukan"}), 400

        with get_db_connection(dictionary=True) as (db, cursor):
            if not cursor:
                return jsonify({"error": "Koneksi database gagal"}), 500

            # Ambil data velocity terbaru berdasarkan motor_id aktif
            cursor.execute("""
                SELECT v_x AS V_X, v_y AS V_Y, v_z AS V_Z, waktu
                FROM hasil_fft
                WHERE motor_id = ?
                ORDER BY waktu DESC
                LIMIT 1
            """, (motor_id,))

            row = cursor.fetchone()

            if not row:
                return jsonify({
                    "V_X": 0,
                    "V_Y": 0,
                    "V_Z": 0,
                    "waktu": None,
                    "motor_id": motor_id
                }), 200

            # Kirim hasil ke frontend
            data = dict(row)
            data["motor_id"] = motor_id
            return jsonify(data), 200

    except Exception as e:
        app.logger.exception("Error get_latest_velocity")
        return jsonify({"error": str(e)}), 500



@app.route("/record_data")
@login_required
def record_data():
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')

    query = """
        SELECT id, p_x, p_y, p_z,
               v_x, v_y, v_z,
               t, r_x, r_y, r_z,
               hasil_analisa, waktu
        FROM hasil_fft
    """
    params = []
    if start_date and end_date:
        query += " WHERE DATE(waktu) BETWEEN ? AND ?"
        params.extend([start_date, end_date])
    query += " ORDER BY id DESC LIMIT 1"  # batasi agar cepat

    def safe_format_waktu(value):
        """Aman memformat nilai waktu dalam berbagai tipe."""
        if not value:
            return "-"
        try:
            if not isinstance(value, str):
                return value.strftime("%Y-%m-%d %H:%M:%S")

            # Coba parsing dengan berbagai format umum
            for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S"):
                try:
                    dt = datetime.strptime(value, fmt)
                    return dt.strftime("%Y-%m-%d %H:%M:%S")
                except ValueError:
                    continue
            return value
        except Exception as e:
            logger.error(f"❌ Gagal format waktu: {value} ({e})")
            return str(value)

    try:
        with get_db_connection(dictionary=True) as (db, cursor):
            if not cursor:
                return jsonify({"error": "Koneksi database gagal"}), 500

            cursor.execute(query, params)
            data = cursor.fetchall()

            if not data:
                logger.info("⚠️ Tidak ada data ditemukan di hasil_fft.")
                return jsonify([])

            hasil = []
            for d in data:
                row = dict(d)
                hasil.append({
                    "id": row.get("id"),
                    "p_x": float(row["p_x"]) if row.get("p_x") is not None else 0.0,
                    "p_y": float(row["p_y"]) if row.get("p_y") is not None else 0.0,
                    "p_z": float(row["p_z"]) if row.get("p_z") is not None else 0.0,
                    "v_x": float(row["v_x"]) if row.get("v_x") is not None else 0.0,
                    "v_y": float(row["v_y"]) if row.get("v_y") is not None else 0.0,
                    "v_z": float(row["v_z"]) if row.get("v_z") is not None else 0.0,
                    "t": float(row["t"]) if row.get("t") is not None else 0.0,
                    "r_x": float(row["r_x"]) if row.get("r_x") is not None else 0.0,
                    "r_y": float(row["r_y"]) if row.get("r_y") is not None else 0.0,
                    "r_z": float(row["r_z"]) if row.get("r_z") is not None else 0.0,
                    "hasil_analisa": row.get("hasil_analisa") or "-",
                    "waktu": safe_format_waktu(row.get("waktu")),
                })

            logger.info(f"✅ Berhasil ambil {len(hasil)} record dari hasil_fft.")
            return jsonify(hasil)

    except Exception as e:
        import traceback
        logger.error("❌ Error fetching record data:", exc_info=True)
        traceback.print_exc()
        return jsonify({"error": f"Server error: {e}"}), 500

@app.route("/download_pdf", methods=["GET"])
@login_required
def download_pdf():
    try:
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date')

        query = """
            SELECT id, p_x, p_y, p_z,
                   v_x, v_y, v_z,
                   t, r_x, r_y, r_z,
                   hasil_analisa, waktu
            FROM hasil_fft
        """
        params = []
        if start_date and end_date:
            query += " WHERE DATE(waktu) BETWEEN ? AND ?"
            params.extend([start_date, end_date])
        query += " ORDER BY id DESC"

        with get_db_connection(dictionary=True) as (db, cursor):
            if not cursor:
                return jsonify({"error": "Koneksi database gagal"}), 500

            cursor.execute(query, params)
            data = cursor.fetchall()

            if not data:
                return jsonify({"error": "Tidak ada data untuk rentang tanggal tersebut."}), 404

            buffer = BytesIO()
            doc = SimpleDocTemplate(buffer, pagesize=letter)

            # === Header tabel ===
            table_data = [[
                "ID", "P_X", "P_Y", "P_Z",
                "V_X", "V_Y", "V_Z",
                "T (°C)",
                "R_X", "R_Y", "R_Z",
                "Hasil Analisa", "Waktu"
            ]]

            # === Isi tabel ===
            for row in data:
                try:
                    if isinstance(row['waktu'], str):
                        waktu_fmt = datetime.strptime(row['waktu'], "%Y-%m-%d %H:%M:%S").strftime("%Y-%m-%d %H:%M:%S")
                    elif row['waktu']:
                        waktu_fmt = row['waktu'].strftime("%Y-%m-%d %H:%M:%S")
                    else:
                        waktu_fmt = "N/A"
                except Exception:
                    waktu_fmt = str(row['waktu']) or "N/A"

                table_data.append([
                    str(row['id']),
                    f"{row['p_x']:.2f}" if row['p_x'] is not None else "N/A",
                    f"{row['p_y']:.2f}" if row['p_y'] is not None else "N/A",
                    f"{row['p_z']:.2f}" if row['p_z'] is not None else "N/A",
                    f"{row['v_x']:.2f}" if row['v_x'] is not None else "N/A",
                    f"{row['v_y']:.2f}" if row['v_y'] is not None else "N/A",
                    f"{row['v_z']:.2f}" if row['v_z'] is not None else "N/A",
                    f"{row['t']:.2f}" if row['t'] is not None else "N/A",
                    f"{row['r_x']:.2f}" if row['r_x'] is not None else "N/A",
                    f"{row['r_y']:.2f}" if row['r_y'] is not None else "N/A",
                    f"{row['r_z']:.2f}" if row['r_z'] is not None else "N/A",
                    row['hasil_analisa'] or "N/A",
                    waktu_fmt
                ])

            # === Styling tabel ===
            table = Table(table_data)
            table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.whitesmoke),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.black),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('GRID', (0, 0), (-1, -1), 0.5, colors.black),
            ]))

            doc.build([table])
            buffer.seek(0)

            response = make_response(buffer.getvalue())
            response.headers['Content-Type'] = 'application/pdf'
            filename = f"VibraForge_Record_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
            response.headers['Content-Disposition'] = f'attachment; filename={filename}'
            return response

    except Exception as e:
        logger.error(f"Error generating PDF: {e}", exc_info=True)
        return jsonify({"error": "Gagal membuat PDF. Cek log server untuk detail."}), 500


@app.route("/api/motor_spec", methods=["POST"])
@login_required
def save_motor_spec():
    try:
        data = request.get_json()
        nama_motor = data.get("nama_motor")
        daya = data.get("daya")
        foundation = data.get("foundation", "Rigid")
        tegangan = data.get("tegangan")
        arus = data.get("arus")
        frekuensi = data.get("frekuensi")
        rpm = data.get("rpm")
        cosphi = data.get("cosphi")

        if not nama_motor or daya is None:
            return jsonify({"error": "nama_motor dan daya wajib diisi"}), 400

        # Hitung group
        if daya < 15:
            machine_group = 1
        elif daya <= 75:
            machine_group = 2
        else:
            machine_group = 3 if foundation == "Rigid" else 4

        with get_db_connection() as (db, cursor):
            cursor.execute("""
                INSERT INTO motor_spec
                (nama_motor, daya, foundation, machine_group, tegangan, arus, frekuensi, rpm, cosphi, health_percent)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """, (nama_motor, daya, foundation, machine_group, tegangan, arus, frekuensi, rpm, cosphi))
            insert_id = cursor.lastrowid
        return jsonify({"message": "Data motor disimpan", "id": insert_id, "machine_group": machine_group}), 201
    except Exception as e:
        logger.error(f"Error saving motor spec: {e}")
        return jsonify({"error": "Gagal menyimpan data motor"}), 500

@app.route("/api/motor_spec/<int:motor_id>", methods=["GET"])
@login_required
def get_motor_spec_by_id(motor_id):
    try:
        with get_db_connection(dictionary=True) as (db, cursor):
            cursor.execute("SELECT * FROM motor_spec WHERE id=?", (motor_id,))
            row = cursor.fetchone()
            if not row:
                return jsonify({"error": "Motor tidak ditemukan"}), 404
            return jsonify(dict(row))
    except Exception as e:
        logger.error(f"Error get_motor_spec_by_id: {e}")
        return jsonify({"error": "Terjadi kesalahan server"}), 500

@app.route("/api/motor_spec", methods=["GET"])
@login_required
def get_all_motor_spec():
    try:
        with get_db_connection(dictionary=True) as (db, cursor):
            cursor.execute("SELECT * FROM motor_spec ORDER BY id DESC")
            data = [dict(row) for row in cursor.fetchall()]
            return jsonify(data)
    except Exception as e:
        logger.error(f"Error get_all_motor_spec: {e}")
        return jsonify({"error": "Gagal mengambil data motor"}), 500

# ====================================
# === API BARU: GET & INSERT BERDASARKAN MOTOR_ID ===
# ====================================

@app.route("/api/motor_data/<int:motor_id>", methods=["GET"])
@login_required
def get_motor_data(motor_id):
    """Ambil semua data hasil FFT atau vibrasi berdasarkan motor_id"""
    try:
        with get_db_connection(dictionary=True) as (db, cursor):
            cursor.execute("""
                SELECT id, motor_id, vibration_value, hasil_analisa, waktu
                FROM hasil_fft
                WHERE motor_id = ?
                ORDER BY waktu DESC
            """, (motor_id,))
            rows = [dict(row) for row in cursor.fetchall()]
            return jsonify(rows)
    except Exception as e:
        logger.error(f"Error get_motor_data: {e}")
        return jsonify({"error": "Gagal ambil data motor"}), 500
    
@app.route("/velocityTrend/<int:motor_id>/<int:axis>")
@login_required
def velocity_trend(motor_id, axis):
    """
    axis: 1 = X, 2 = Y, 3 = Z
    """
    axis_map = {1: "v_x", 2: "v_y", 3: "v_z"}
    column = axis_map.get(axis)
    if not column:
        return jsonify([])

    try:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        # Ambil 50 data terbaru, urutkan dari lama ke baru
        cursor.execute(f"""
            SELECT time, {column} AS value
            FROM hasil_fft
            WHERE motor_id = ?
            ORDER BY time DESC
            LIMIT 50
        """, (motor_id,))

        rows = cursor.fetchall()[::-1]  # balik urutan supaya dari lama ke baru

        # Filter data kosong
        data = [
            {"time": row["time"], "value": row["value"]}
            for row in rows if row["value"] is not None
        ]

        return jsonify(data)

    except Exception as e:
        print("Error velocityTrend:", e)
        return jsonify([]), 500
    finally:
        conn.close()

@app.route("/api/motor_data/<int:motor_id>", methods=["POST"])
@login_required
def insert_motor_data(motor_id):
    """Tambah data hasil FFT / vibrasi ke tabel hasil_fft berdasarkan motor_id"""
    try:
        data = request.get_json()
        vibration_value = data.get("vibration_value")
        hasil_analisa = data.get("hasil_analisa", "-")

        if vibration_value is None:
            return jsonify({"error": "vibration_value wajib diisi"}), 400

        now_str = datetime.now(tz_jakarta).strftime("%Y-%m-%d %H:%M:%S")

        with get_db_connection() as (db, cursor):
            cursor.execute("""
                INSERT INTO hasil_fft (motor_id, vibration_value, hasil_analisa, waktu)
                VALUES (?, ?, ?, ?)
            """, (motor_id, vibration_value, hasil_analisa, now_str))
            insert_id = cursor.lastrowid

        return jsonify({
            "message": "Data hasil FFT berhasil ditambahkan",
            "insert_id": insert_id,
            "motor_id": motor_id,
            "vibration_value": vibration_value,
            "hasil_analisa": hasil_analisa,
            "waktu": now_str
        }), 201
    except Exception as e:
        logger.error(f"Error insert_motor_data: {e}")
        return jsonify({"error": "Gagal menambahkan data motor"}), 500


@app.route("/getLatestMotorId")
@login_required
def get_latest_motor_id():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT motor_id FROM hasil_fft ORDER BY waktu DESC LIMIT 1")
    row = cursor.fetchone()
    conn.close()
    return jsonify({"motor_id": row[0] if row else None})


# === API Utama: Klasifikasi Getaran & Perhitungan Health ISO 10816 ===
# === API Utama: Klasifikasi Getaran & Perhitungan Health ISO 10816 ===
@app.route("/api/vibration_classify", methods=["POST"])
@login_required
def vibration_classify():
    """
    Klasifikasi zone getaran (A/B/C/D) berdasarkan ISO 10816 dan hitung health % motor.
    Gunakan RMS velocity (mm/s) hasil gabungan dari X, Y, Z.
    JSON body contoh:
    {
      "motor_id": 1,
      "vrms_x": 2.1,
      "vrms_y": 2.4,
      "vrms_z": 2.7
    }
    Response contoh:
    {
      "motor_id": 1,
      "vibration_value": 2.42,
      "zone": "B",
      "health_percent": 75.0
    }
    """
    try:
        payload = request.get_json()
        if not payload:
            return jsonify({"error": "JSON body kosong"}), 400

        motor_id = payload.get("motor_id")
        vrms_x = payload.get("vrms_x")
        vrms_y = payload.get("vrms_y")
        vrms_z = payload.get("vrms_z")

        if not motor_id or vrms_x is None or vrms_y is None or vrms_z is None:
            return jsonify({"error": "motor_id, vrms_x, vrms_y, vrms_z wajib diisi"}), 400

        # Hitung RMS gabungan (mm/s)
        vibration_value = ( (vrms_x**2 + vrms_y**2 + vrms_z**2) / 3 )**0.5

        if vibration_value < 0:
            return jsonify({"error": "vibration_value harus >= 0"}), 400

        with get_db_connection(dictionary=True) as (db, cursor):
            if not cursor:
                return jsonify({"error": "Koneksi database gagal"}), 500

            # 1. Simpan log getaran ke motor_vibration_log
            cursor.execute("""
                INSERT INTO motor_vibration_log (motor_id, vibration_value, vrms_x, vrms_y, vrms_z, recorded_at)
                VALUES (?, ?, ?, ?, ?, NOW())
            """, (motor_id, vibration_value, vrms_x, vrms_y, vrms_z))
            db.commit()

            # 2. Ambil spesifikasi motor
            cursor.execute("""
                SELECT machine_group, foundation
                FROM motor_spec
                WHERE id = ?
            """, (motor_id,))
            motor = cursor.fetchone()
            if not motor:
                return jsonify({"error": "Motor tidak ditemukan"}), 404

            machine_group = motor["machine_group"]
            foundation = motor["foundation"]

            # 3. Cari batas ISO 10816
            cursor.execute("""
                SELECT zone, v_min, v_max
                FROM iso10816_limits
                WHERE machine_group = ?
                  AND foundation = ?
                  AND ? >= v_min AND ? <= v_max
                LIMIT 1
            """, (machine_group, foundation, vibration_value, vibration_value))
            iso_limit = cursor.fetchone()

            if not iso_limit:
                # Jika diluar range
                health_percent = 0.0
                zone = "Out of Range"
                cursor.execute("""
                    UPDATE motor_spec SET health_percent = ? WHERE id = ?
                """, (health_percent, motor_id))
                db.commit()

                return jsonify({
                    "motor_id": motor_id,
                    "vibration_value": round(vibration_value, 2),
                    "zone": zone,
                    "health_percent": health_percent
                }), 200

            # 4. Hitung health %
            v_min = iso_limit["v_min"]
            v_max = iso_limit["v_max"]
            zone = iso_limit["zone"]

            if v_max == v_min:
                health_percent = 100.0
            else:
                health_percent = round(100 * (v_max - vibration_value) / (v_max - v_min), 1)
                health_percent = max(0, min(100, health_percent))

            # 5. Update motor_spec
            cursor.execute("""
                UPDATE motor_spec SET health_percent = ? WHERE id = ?
            """, (health_percent, motor_id))
            db.commit()

            return jsonify({
                "motor_id": motor_id,
                "vrms_x": round(vrms_x, 3),
                "vrms_y": round(vrms_y, 3),
                "vrms_z": round(vrms_z, 3),
                "vibration_value": round(vibration_value, 3),
                "zone": zone,
                "health_percent": health_percent
            }), 200

    except Exception as e:
        logger.error(f"Error vibration_classify: {e}")
        return jsonify({"error": "Terjadi kesalahan server"}), 500


@app.route("/api/motor_health/<int:motor_id>", methods=["GET"])
@login_required
def get_motor_health(motor_id):
    try:
        with get_db_connection(dictionary=True) as (db, cursor):
            if not cursor:
                return jsonify({"error": "Koneksi database gagal"}), 500

            # Ambil data motor
            cursor.execute("""
                SELECT id, nama_motor, health_percent, machine_group, foundation
                FROM motor_spec WHERE id = ?
            """, (motor_id,))
            motor = cursor.fetchone()
            if not motor:
                return jsonify({"error": "Motor tidak ditemukan"}), 404

            # Ambil log getaran terbaru
            cursor.execute("""
                SELECT vibration_value, recorded_at
                FROM motor_vibration_log 
                WHERE motor_id = ? 
                ORDER BY recorded_at DESC LIMIT 1
            """, (motor_id,))
            latest_log = cursor.fetchone()
            latest_vibration = latest_log["vibration_value"] if latest_log else None
            recorded_at = latest_log["recorded_at"] if latest_log else None

            # Tentukan status dari iso10816_limits
            status = "Unknown"
            if latest_vibration is not None:
                cursor.execute("""
                    SELECT status 
                    FROM iso10816_limits
                    WHERE machine_group = ? AND foundation = ?
                      AND ? BETWEEN v_min AND v_max
                    LIMIT 1
                """, (
                    motor["machine_group"],
                    motor["foundation"],
                    latest_vibration
                ))
                iso = cursor.fetchone()
                if iso:
                    status = iso["status"]

            return jsonify({
                "motor_id": motor["id"],
                "nama_motor": motor["nama_motor"],
                "machine_group": motor["machine_group"],
                "foundation": motor["foundation"],
                "health_percent": float(motor["health_percent"]),
                "latest_vibration": round(latest_vibration, 2) if latest_vibration else None,
                "status": status,
                "recorded_at": recorded_at.strftime("%Y-%m-%d %H:%M:?") if recorded_at else None
            }), 200

    except Exception as e:
        logger.error(f"Error get_motor_health: {e}")
        return jsonify({"error": "Terjadi kesalahan server"}), 500




# === API: Hapus motor_spec ===
@app.route("/api/motor_spec/<int:motor_id>", methods=["DELETE"])
@login_required
def delete_motor_spec(motor_id):
    """
    Hapus data motor_spec berdasarkan id
    """
    try:
        with get_db_connection() as (db, cursor):
            if not cursor:
                return jsonify({"error": "Koneksi database gagal"}), 500

            cursor.execute("DELETE FROM motor_spec WHERE id = ?", (motor_id,))
            db.commit()

            # Jika tidak ada baris yang terhapus
            if cursor.rowcount == 0:
                return jsonify({"error": "Data motor tidak ditemukan"}), 404

            return jsonify({"message": "Data motor berhasil dihapus"}), 200

    except Exception as e:
        logger.error(f"Error deleting motor spec: {e}")
        return jsonify({"error": "Gagal menghapus data"}), 500
    
@app.route("/api/motor_list")
@login_required
def motor_list():
    try:
        with get_db_connection(dictionary=True) as (db, cursor):
            cursor.execute("SELECT id, nama_motor FROM motor_spec ORDER BY id ASC")
            motors = cursor.fetchall()
        return jsonify(motors)
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    
    
def run_fft_background():
    """
    Jalankan fft.py secara otomatis di thread terpisah
    agar tidak mengganggu Flask main thread.
    """
    try:
        logger.info("Menjalankan fft.py di background...")
        fft.main()  # Pastikan fft.py punya fungsi main()
    except Exception as e:
        logger.error(f"Gagal menjalankan fft.py: {e}")

if __name__ == "__main__":
    # Jalankan FFT di thread background
    fft_thread = threading.Thread(target=run_fft_background, daemon=True)
    fft_thread.start()

    # Jalankan Flask API
    logger.info("Menjalankan server Flask...")
    app.run(host="0.0.0.0", port=5000, debug=True)


