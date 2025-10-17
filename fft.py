import time
import json
import sqlite3
import traceback
from datetime import datetime
import pytz
from influxdb_client import InfluxDBClient
import numpy as np
import torch
import pickle
import os

# ================================
# 🔧 Konfigurasi Dasar
# ================================
tz_jakarta = pytz.timezone("Asia/Jakarta")
DB_PATH = "vibra.db"

url = "https://us-east-1-1.aws.cloud2.influxdata.com"
token = "XPKeX3UcBC9TkYmFYgHf3j5eDWMlTAFjV1zzB72RvOUfOn7LtvPGHCwyEJiefTWMVs8kTXBhU8zdD3RPlH-WyQ=="
org = "Politeknik Perkapalan Negeri Surabaya"
bucket = "vibra"

client_influx = InfluxDBClient(url=url, token=token, org=org)

# === Konversi Zone ANFIS ===
ZONE_MAPPING = {
    1: "Good/Normal",
    2: "Satisfactory", 
    3: "Unsatisfactory",
    4: "Unacceptable/Danger"
}

def get_db_connection():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

db = get_db_connection()

# === Variabel Global untuk Model ANFIS ===
anfis_model = None

def get_active_motor_id():
    try:
        with open("active_motor.json", "r") as f:
            data = json.load(f)
            return data.get("motor_id")
    except Exception:
        return None

# ================================
# 🧠 FUNGSI ANFIS REAL DENGAN MODEL TRAINED
# ================================
def load_anfis_model():
    """Memuat model ANFIS yang sudah ditraining"""
    global anfis_model
    try:
        model_path_pt = "anfis_best.pt"
        model_path_pkl = "anfis_velocity_zone.pkl"
        
        model = None
        
        # Load model architecture dari .pkl (jika ada)
        if os.path.exists(model_path_pkl):
            with open(model_path_pkl, 'rb') as f:
                model = pickle.load(f)
            print(f"[{datetime.now()}] ✅ Model ANFIS architecture berhasil dimuat")
        
        # Load model weights dari .pt
        if os.path.exists(model_path_pt):
            if model is None:
                # Jika tidak ada architecture, buat model default
                model = create_anfis_model()
            
            # Load state dict
            if torch.cuda.is_available():
                checkpoint = torch.load(model_path_pt)
            else:
                checkpoint = torch.load(model_path_pt, map_location=torch.device('cpu'))
                
            if isinstance(checkpoint, dict):
                if 'model_state_dict' in checkpoint:
                    model.load_state_dict(checkpoint['model_state_dict'])
                elif 'state_dict' in checkpoint:
                    model.load_state_dict(checkpoint['state_dict'])
                else:
                    model.load_state_dict(checkpoint)
            else:
                model.load_state_dict(checkpoint)
            
            print(f"[{datetime.now()}] ✅ Model ANFIS weights berhasil dimuat")
            anfis_model = model
            return model
        else:
            print(f"[{datetime.now()}] ❌ File model ANFIS tidak ditemukan")
            return None
            
    except Exception as e:
        print(f"[{datetime.now()}] ❌ Error loading ANFIS model: {e}")
        return None

def create_anfis_model():
    """Fungsi untuk membuat model ANFIS default"""
    class SimpleANFIS(torch.nn.Module):
        def __init__(self, input_dim=7, output_dim=4):
            super(SimpleANFIS, self).__init__()
            self.fc1 = torch.nn.Linear(input_dim, 32)
            self.fc2 = torch.nn.Linear(32, 16)
            self.fc3 = torch.nn.Linear(16, output_dim)
            self.relu = torch.nn.ReLU()
            
        def forward(self, x):
            x = self.relu(self.fc1(x))
            x = self.relu(self.fc2(x))
            x = self.fc3(x)
            return x
    
    return SimpleANFIS(input_dim=7, output_dim=4)

def predict_with_anfis(features):
    """Melakukan prediksi menggunakan model ANFIS yang sudah ditraining"""
    global anfis_model
    
    if anfis_model is None:
        print(f"[{datetime.now()}] ⚠️ Model ANFIS belum dimuat, menggunakan prediksi dasar")
        return predict_basic(features)
    
    try:
        # Pastikan features adalah numpy array dengan tipe float
        features_array = np.array(features, dtype=np.float32)
        
        # Konversi ke tensor
        input_tensor = torch.FloatTensor(features_array).unsqueeze(0)
        
        # Set model ke evaluation mode
        anfis_model.eval()
        
        with torch.no_grad():
            output = anfis_model(input_tensor)
            
            # Gunakan softmax untuk mendapatkan probabilities
            probabilities = torch.nn.functional.softmax(output, dim=1)
            
            # Dapatkan predicted class (zone)
            predicted_class = torch.argmax(output, dim=1).item() + 1  # +1 karena zone dimulai dari 1
            
            # Dapatkan confidence score
            confidence = torch.max(probabilities).item()
            
            # Konversi zone ke label
            zone_label = ZONE_MAPPING.get(predicted_class, f"Zone {predicted_class}")
            
            return zone_label, predicted_class, confidence
            
    except Exception as e:
        print(f"[{datetime.now()}] ⚠️ Error during ANFIS prediction: {e}")
        return predict_basic(features)

def predict_basic(features):
    """Fallback prediction jika ANFIS gagal"""
    p_x, p_y, p_z, v_x, v_y, v_z, t = features
    
    # Hitung vibration magnitude
    vibration_magnitude = np.sqrt(p_x**2 + p_y**2 + p_z**2)
    
    # Hitung RMS velocity
    velocities = [v_x, v_y, v_z]
    rms_velocity = np.sqrt(np.mean(np.array(velocities)**2))
    
    # Logika dasar berdasarkan vibration dan velocity
    if vibration_magnitude > 100 or rms_velocity > 10:
        return "Unacceptable/Danger", 4, 0.95
    elif vibration_magnitude > 50 or rms_velocity > 5:
        return "Unsatisfactory", 3, 0.85
    elif vibration_magnitude > 20 or rms_velocity > 2.5:
        return "Satisfactory", 2, 0.75
    elif t > 60:
        return "Satisfactory", 2, 0.80
    else:
        return "Good/Normal", 1, 0.90

def calculate_velocity_stats(v_x, v_y, v_z):
    """Hitung statistik velocity"""
    velocities = [v for v in [v_x, v_y, v_z] if v is not None]
    
    if not velocities:
        return 0, 0, 0, 0
    
    velocities_array = np.array(velocities)
    
    avg_velocity = np.mean(velocities_array)
    max_velocity = np.max(velocities_array)
    min_velocity = np.min(velocities_array)
    rms_velocity = np.sqrt(np.mean(velocities_array**2))
    
    return avg_velocity, max_velocity, min_velocity, rms_velocity

def save_to_anfis_table(motor_id, features, zone_label, zone_number, confidence):
    """Simpan hasil ANFIS ke database"""
    try:
        cursor = db.cursor()
        
        # Ekstrak features
        p_x, p_y, p_z, v_x, v_y, v_z, t = features
        
        # Hitung statistik
        avg_velocity, max_velocity, min_velocity, rms_velocity = calculate_velocity_stats(v_x, v_y, v_z)
        vibration_magnitude = np.sqrt(p_x**2 + p_y**2 + p_z**2)
        
        # Simpan ke tabel anfis_results
        cursor.execute("""
            INSERT INTO anfis_results (
                motor_id, p_x, p_y, p_z, v_x, v_y, v_z,
                avg_velocity, max_velocity, min_velocity, rms_velocity,
                vibration_magnitude, suhu, hasil_analisa, zone, confidence
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            motor_id, p_x, p_y, p_z, v_x, v_y, v_z,
            avg_velocity, max_velocity, min_velocity, rms_velocity,
            vibration_magnitude, t, zone_label, zone_number, confidence
        ))
        
        db.commit()
        print(f"[ANFIS] ✅ Data disimpan ke tabel ANFIS: {zone_label} (Confidence: {confidence:.3f})")
        
    except Exception as e:
        print(f"[ERROR] Gagal menyimpan data ke tabel ANFIS: {e}")

# ================================
# 💾 Simpan Data Mentah (Influx → SQLite)
# ================================
def save_influx_to_db(record):
    try:
        print(f"[DEBUG] Data diterima dari Influx:")
        for k, v in record.items():
            print(f"   {k}: {v}")

        # Dapatkan motor_id yang aktif
        motor_id = get_active_motor_id() or 1  # Default ke 4 jika tidak ada
        if not motor_id:
            print("⚠️ Tidak ada motor aktif, lewati penyimpanan.")
            return

        # --- Simpan ke data_raw ---
        cursor = db.cursor()
        cursor.execute("""
            INSERT INTO data_raw (time, p_x, p_y, p_z, r_x, r_y, r_z, t, v_x, v_y, v_z, motor_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            record.get("_time"),
            record.get("p_x"), record.get("p_y"), record.get("p_z"),
            record.get("r_x"), record.get("r_y"), record.get("r_z"),
            record.get("t"),
            record.get("v_x"), record.get("v_y"), record.get("v_z"),
            motor_id
        ))
        db.commit()

        print(f"[{datetime.now()}] ✅ Data raw disimpan ke DB untuk motor {motor_id}.")

        # --- Ekstrak data untuk ANFIS ---
        p_x = record.get("p_x") or 0
        p_y = record.get("p_y") or 0
        p_z = record.get("p_z") or 0
        v_x = record.get("v_x") or 0
        v_y = record.get("v_y") or 0
        v_z = record.get("v_z") or 0
        t = record.get("t") or 0

        # --- Siapkan features untuk ANFIS ---
        anfis_features = [p_x, p_y, p_z, v_x, v_y, v_z, t]
        
        # --- Jalankan analisa ANFIS ---
        zone_label, zone_number, confidence = predict_with_anfis(anfis_features)
        
        print(f"[ANFIS] 🎯 Hasil Analisis: {zone_label} (Zone {zone_number}, Confidence: {confidence:.3f})")

        cursor.execute("""
            INSERT INTO hasil_fft (
            motor_id, p_x, p_y, p_z,
            r_x, r_y, r_z, t,
            v_x, v_y, v_z,
            hasil_analisa
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
        motor_id,
        p_x, p_y, p_z,
        record.get("r_x"), record.get("r_y"), record.get("r_z"),
        t,
        v_x, v_y, v_z,
        zone_label
        ))


        # --- Simpan ke tabel ANFIS ---
        save_to_anfis_table(motor_id, anfis_features, zone_label, zone_number, confidence)

        db.commit()
        cursor.close()

        print(f"[DB] ✅ Data lengkap disimpan: {zone_label}")

    except Exception as e:
        print(f"[ERROR] Gagal simpan data dari Influx ke DB: {e}")
        traceback.print_exc()

# ================================
# 🔄 Loop Realtime Ambil dari InfluxDB
# ================================
def run_realtime():
    print("🚀 Mulai ambil data dari InfluxDB dengan ANFIS Real-time...")
    print("🧠 Sistem ANFIS aktif - setiap data baru akan langsung dianalisis")

    while True:
        query = f'''
        from(bucket: "{bucket}")
          |> range(start: -1m)
          |> filter(fn: (r) => r._measurement == "vibration")
          |> pivot(rowKey:["_time"], columnKey:["_field"], valueColumn:"_value")
          |> keep(columns: ["_time", "t", "v_x", "p_x", "r_x", "v_y", "p_y", "r_y", "v_z", "p_z", "r_z"])
          |> sort(columns: ["_time"], desc: true)
          |> limit(n:1)
        '''
        try:
            tables = client_influx.query_api().query(query, org=org)
            data_found = False

            for table in tables:
                for record in table.records:
                    data_found = True
                    print(f"[INFO] 📥 Data baru ditemukan di Influx: {record.get_time()}")
                    save_influx_to_db(record.values)

            if not data_found:
                print("[INFO] ⏳ Tidak ada data baru dari InfluxDB")

        except Exception as e:
            print(f"[ERROR] Gagal ambil data dari Influx: {e}")
            traceback.print_exc()

        time.sleep(2)

# ================================
# 🚀 Fungsi main()
# ================================
def main():
    try:
        # Load model ANFIS terlebih dahulu
        print("🔧 Memuat model ANFIS...")
        load_anfis_model()
        
        # Jalankan real-time monitoring
        run_realtime()
        
    except KeyboardInterrupt:
        print("\n🛑 Dihentikan oleh pengguna.")
    except Exception as e:
        print(f"❌ Error utama: {e}")
        traceback.print_exc()
    finally:
        client_influx.close()
        db.close()
        print("🔚 Koneksi database ditutup.")

if __name__ == "__main__":
    main()