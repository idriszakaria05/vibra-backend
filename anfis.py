import sqlite3
import pickle
import torch
import numpy as np
from datetime import datetime
import os
import time
import json

# === Path Database SQLite ===
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "vibra.db")

# === Konversi Zone ===
ZONE_MAPPING = {
    1: "Good/Normal",
    2: "Satisfactory", 
    3: "Unsatisfactory",
    4: "Unacceptable/Danger"
}

# === Fungsi Koneksi Database ===
def get_db_connection():
    """Membuka koneksi ke database SQLite"""
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        return conn
    except Exception as e:
        print(f"[{datetime.now()}] ❌ Gagal konek ke SQLite: {e}")
        return None

# === Fungsi Memuat Model ANFIS ===
def load_anfis_model(model_path_pt, model_path_pkl=None):
    """Memuat model ANFIS dari file .pt dan .pkl"""
    try:
        model = None
        
        # Load model architecture dari .pkl (jika ada)
        if model_path_pkl and os.path.exists(model_path_pkl):
            with open(model_path_pkl, 'rb') as f:
                model = pickle.load(f)
            print(f"[{datetime.now()}] ✅ Model ANFIS architecture berhasil dimuat dari {model_path_pkl}")
        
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
                    # Assume it's directly the state dict
                    model.load_state_dict(checkpoint)
            else:
                model.load_state_dict(checkpoint)
            
            print(f"[{datetime.now()}] ✅ Model ANFIS weights berhasil dimuat dari {model_path_pt}")
            return model
        else:
            print(f"[{datetime.now()}] ❌ File model {model_path_pt} tidak ditemukan")
            return None
            
    except Exception as e:
        print(f"[{datetime.now()}] ❌ Error loading model: {e}")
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

# === Fungsi Prediksi ===
def predict_with_anfis(model, features):
    """Melakukan prediksi menggunakan model ANFIS"""
    try:
        # Pastikan features adalah numpy array dengan tipe float
        features_array = np.array(features, dtype=np.float32)
        
        # Konversi ke tensor
        input_tensor = torch.FloatTensor(features_array).unsqueeze(0)
        
        # Set model ke evaluation mode
        model.eval()
        
        with torch.no_grad():
            output = model(input_tensor)
            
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
        print(f"[{datetime.now()}] ⚠️ Error during prediction: {e}")
        return "Error", 0, 0.0

# === Fungsi untuk Mendapatkan Data Real-time Terbaru ===
def get_latest_realtime_data():
    """Mendapatkan data real-time terbaru dari hasil_fft untuk analisis ANFIS"""
    conn = get_db_connection()
    if not conn:
        return None
        
    try:
        cursor = conn.cursor()
        
        # Ambil data terbaru yang belum dianalisis ANFIS
        cursor.execute("""
            SELECT id, motor_id, p_x, p_y, p_z, v_x, v_y, v_z, t, r_x, r_y, r_z
            FROM hasil_fft 
            WHERE anfis_processed = 0 
            ORDER BY waktu DESC 
            LIMIT 1
        """)
        
        row = cursor.fetchone()
        conn.close()
        
        if row:
            # Ekstrak fitur untuk ANFIS
            features = {
                'id': row['id'],
                'motor_id': row['motor_id'],
                'p_x': row['p_x'] or 0,
                'p_y': row['p_y'] or 0,
                'p_z': row['p_z'] or 0,
                'v_x': row['v_x'] or 0,
                'v_y': row['v_y'] or 0,
                'v_z': row['v_z'] or 0,
                't': row['t'] or 0,
                'r_x': row['r_x'] or 0,
                'r_y': row['r_y'] or 0,
                'r_z': row['r_z'] or 0
            }
            
            # Pilih fitur yang akan digunakan untuk ANFIS
            # Sesuaikan dengan fitur yang digunakan saat training
            anfis_features = [
                features['p_x'],      # Peak X
                features['p_y'],      # Peak Y  
                features['p_z'],      # Peak Z
                features['v_x'],      # Velocity X
                features['v_y'],      # Velocity Y
                features['v_z'],      # Velocity Z
                features['t']         # Temperature
            ]
            
            return features, anfis_features
        else:
            return None, None
            
    except Exception as e:
        print(f"[{datetime.now()}] ❌ Error getting real-time data: {e}")
        return None, None

# === Fungsi untuk Menyimpan Hasil ANFIS ===
def save_anfis_result(features, zone_label, zone_number, confidence):
    """Menyimpan hasil prediksi ANFIS ke database"""
    conn = get_db_connection()
    if not conn:
        return False
        
    try:
        cursor = conn.cursor()
        
        # Hitung statistik tambahan
        vibration_magnitude = np.sqrt(features['p_x']**2 + features['p_y']**2 + features['p_z']**2)
        velocities = [features['v_x'], features['v_y'], features['v_z']]
        avg_velocity = np.mean(velocities)
        max_velocity = np.max(velocities)
        min_velocity = np.min(velocities)
        rms_velocity = np.sqrt(np.mean(np.array(velocities)**2))
        
        # 1. Simpan ke tabel anfis_results
        cursor.execute("""
            INSERT INTO anfis_results (
                motor_id, p_x, p_y, p_z, v_x, v_y, v_z,
                avg_velocity, max_velocity, min_velocity, rms_velocity,
                vibration_magnitude, suhu, hasil_analisa, zone, confidence
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            features['motor_id'],
            features['p_x'], features['p_y'], features['p_z'],
            features['v_x'], features['v_y'], features['v_z'],
            avg_velocity, max_velocity, min_velocity, rms_velocity,
            vibration_magnitude, features['t'],
            zone_label, zone_number, confidence
        ))
        
        # 2. Update tabel hasil_fft - tandai sudah diproses ANFIS
        cursor.execute("""
            UPDATE hasil_fft 
            SET anfis_processed = 1, hasil_analisa_anfis = ?
            WHERE id = ?
        """, (zone_label, features['id']))
        
        conn.commit()
        conn.close()
        
        print(f"[{datetime.now()}] ✅ Hasil ANFIS disimpan: Motor {features['motor_id']} → {zone_label} (Confidence: {confidence:.3f})")
        return True
        
    except Exception as e:
        print(f"[{datetime.now()}] ❌ Error saving ANFIS result: {e}")
        return False

# === Fungsi untuk Setup Database ===
def setup_anfis_database():
    """Setup kolom database untuk ANFIS jika belum ada"""
    conn = get_db_connection()
    if not conn:
        return
        
    try:
        cursor = conn.cursor()
        
        # Cek dan tambah kolom anfis_processed di hasil_fft
        cursor.execute("PRAGMA table_info(hasil_fft)")
        columns = [col[1] for col in cursor.fetchall()]
        
        if 'anfis_processed' not in columns:
            cursor.execute("ALTER TABLE hasil_fft ADD COLUMN anfis_processed INTEGER DEFAULT 0")
            print(f"[{datetime.now()}] ✅ Kolom anfis_processed ditambahkan ke hasil_fft")
            
        if 'hasil_analisa_anfis' not in columns:
            cursor.execute("ALTER TABLE hasil_fft ADD COLUMN hasil_analisa_anfis TEXT")
            print(f"[{datetime.now()}] ✅ Kolom hasil_analisa_anfis ditambahkan ke hasil_fft")
        
        # Pastikan tabel anfis_results ada
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS anfis_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                motor_id INTEGER,
                p_x REAL, p_y REAL, p_z REAL,
                v_x REAL, v_y REAL, v_z REAL,
                avg_velocity REAL,
                max_velocity REAL,
                min_velocity REAL,
                rms_velocity REAL,
                vibration_magnitude REAL,
                suhu REAL,
                hasil_analisa TEXT,
                zone INTEGER,
                confidence REAL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (motor_id) REFERENCES motor_spec (id)
            )
        """)
        
        conn.commit()
        conn.close()
        print(f"[{datetime.now()}] ✅ Database setup untuk ANFIS completed")
        
    except Exception as e:
        print(f"[{datetime.now()}] ❌ Error setting up database: {e}")

# === Fungsi Utama untuk Analisis Real-time ===
def run_realtime_anfis_analysis(model):
    """Loop analisis real-time - trigger setiap data baru masuk"""
    print(f"[{datetime.now()}] 🚀 Memulai analisis ANFIS real-time...")
    print(f"[{datetime.now()}] 📊 Sistem akan menganalisis setiap data baru yang masuk")
    
    # Setup database terlebih dahulu
    setup_anfis_database()
    
    last_processed_id = 0
    
    while True:
        try:
            # Dapatkan data real-time terbaru
            features, anfis_features = get_latest_realtime_data()
            
            if features and anfis_features:
                # Cek apakah ini data baru (belum diproses)
                if features['id'] != last_processed_id:
                    print(f"[{datetime.now()}] 🔍 Data baru ditemukan: ID {features['id']}, Motor {features['motor_id']}")
                    
                    # Lakukan prediksi ANFIS
                    zone_label, zone_number, confidence = predict_with_anfis(model, anfis_features)
                    
                    if zone_label != "Error":
                        # Simpan hasil ke database
                        success = save_anfis_result(features, zone_label, zone_number, confidence)
                        
                        if success:
                            last_processed_id = features['id']
                            print(f"[{datetime.now()}] 🎯 ANALISIS SELESAI: {zone_label} (Zone {zone_number}, Confidence: {confidence:.3f})")
                            
                            # Tampilkan detail fitur
                            print(f"    📈 Fitur: P({features['p_x']:.2f}, {features['p_y']:.2f}, {features['p_z']:.2f}) "
                                  f"V({features['v_x']:.2f}, {features['v_y']:.2f}, {features['v_z']:.2f}) "
                                  f"T:{features['t']:.2f}°C")
                        else:
                            print(f"[{datetime.now()}] ❌ Gagal menyimpan hasil ANFIS")
                    else:
                        print(f"[{datetime.now()}] ⚠️ Prediksi ANFIS gagal")
                else:
                    # Data sudah diproses, tunggu data baru
                    pass
            else:
                # Tidak ada data baru
                print(f"[{datetime.now()}] ⏳ Menunggu data real-time baru...", end='\r')
                
        except Exception as e:
            print(f"[{datetime.now()}] ❌ Error dalam analisis ANFIS real-time: {e}")
            
        time.sleep(1)  # Cek setiap 1 detik

# === Fungsi untuk Process Historical Data ===
def process_historical_data(model, limit=1000):
    """Proses data historis yang belum dianalisis ANFIS"""
    conn = get_db_connection()
    if not conn:
        return
        
    try:
        cursor = conn.cursor()
        
        cursor.execute("""
            SELECT id, motor_id, p_x, p_y, p_z, v_x, v_y, v_z, t, r_x, r_y, r_z
            FROM hasil_fft
            WHERE anfis_processed = 0
            ORDER BY id ASC
            LIMIT ?
        """, (limit,))
        
        rows = cursor.fetchall()
        
        if rows:
            print(f"[{datetime.now()}] 🔍 Memproses {len(rows)} data historis...")
            
            processed_count = 0
            for row in rows:
                features = {
                    'id': row['id'],
                    'motor_id': row['motor_id'],
                    'p_x': row['p_x'] or 0,
                    'p_y': row['p_y'] or 0,
                    'p_z': row['p_z'] or 0,
                    'v_x': row['v_x'] or 0,
                    'v_y': row['v_y'] or 0,
                    'v_z': row['v_z'] or 0,
                    't': row['t'] or 0,
                    'r_x': row['r_x'] or 0,
                    'r_y': row['r_y'] or 0,
                    'r_z': row['r_z'] or 0
                }
                
                anfis_features = [
                    features['p_x'], features['p_y'], features['p_z'],
                    features['v_x'], features['v_y'], features['v_z'],
                    features['t']
                ]
                
                zone_label, zone_number, confidence = predict_with_anfis(model, anfis_features)
                
                if zone_label != "Error":
                    save_anfis_result(features, zone_label, zone_number, confidence)
                    processed_count += 1
                    
                    if processed_count % 10 == 0:
                        print(f"[{datetime.now()}] 📦 Diproses: {processed_count}/{len(rows)} data")
            
            print(f"[{datetime.now()}] ✅ Selesai memproses {processed_count} data historis")
        else:
            print(f"[{datetime.now()}] ✅ Tidak ada data historis yang perlu diproses")
            
    except Exception as e:
        print(f"[{datetime.now()}] ❌ Error dalam proses data historis: {e}")
    finally:
        conn.close()

# === Main Program ===
if __name__ == "__main__":
    # Path model ANFIS
    model_path_pt = os.path.join(BASE_DIR, "model_xanfis_long_training.pt")
    model_path_pkl = os.path.join(BASE_DIR, "model_xanfis_long_training.pkl")
    
    print(f"[{datetime.now()}] 🔧 Memuat model ANFIS...")
    print(f"   - PT file: {model_path_pt}")
    print(f"   - PKL file: {model_path_pkl}")
    
    anfis_model = load_anfis_model(model_path_pt, model_path_pkl)

    if anfis_model is not None:
        print(f"[{datetime.now()}] 🎯 Model ANFIS berhasil dimuat!")
        print(f"[{datetime.now()}] 📊 Zone Mapping: {ZONE_MAPPING}")
        
        # Opsional: Proses data historis terlebih dahulu
        user_input = input("Proses data historis? (y/n): ").lower().strip()
        if user_input == 'y':
            process_historical_data(anfis_model, limit=1000)
        
        # Jalankan analisis real-time
        print(f"[{datetime.now()}] 🚀 Memulai monitoring real-time...")
        run_realtime_anfis_analysis(anfis_model)
        
    else:
        print(f"[{datetime.now()}] ❌ Model tidak ditemukan!")
        print("Pastikan file model ada di path yang benar:")
        print(f"   - {model_path_pt}")
        print(f"   - {model_path_pkl}")