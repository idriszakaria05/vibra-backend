import json, time, threading, datetime as dt
import mysql.connector
import numpy as np, pandas as pd
from paho.mqtt import client as mqtt
from sklearn.preprocessing import MinMaxScaler
from tensorflow.keras.models import Sequential, load_model
from tensorflow.keras.layers import LSTM, Dense
import os

DB_CFG = dict(host="localhost", user="root", password="pwd", database="monitoring_motor")
LOOK_BACK = 5
MODEL_PATH = "lstm_motor.h5"

# ---------- DATABASE SETUP (jalankan sekali manual) ----------
def create_tables():
    conn = mysql.connector.connect(**DB_CFG)
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS vibration_data (
        id INT AUTO_INCREMENT PRIMARY KEY,
        motor_id INT NOT NULL,
        timestamp DATETIME NOT NULL,
        velocity_in_s FLOAT NOT NULL
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS motor_health (
        id INT AUTO_INCREMENT PRIMARY KEY,
        motor_id INT NOT NULL,
        timestamp DATETIME NOT NULL,
        health_percent FLOAT NOT NULL,
        predicted_velocity FLOAT NOT NULL
    )""")
    conn.commit(); conn.close()

# ---------- KONVERSI VELOCITY → HEALTH ----------
def velocity_to_health(v):
    v_min, v_max = 0.01, 1.10
    v = max(min(v, v_max), v_min)
    return round(100 * (1 - (v - v_min)/(v_max - v_min)), 2)

# ---------- SIMPAN DATA SENSOR ----------
def save_velocity(motor_id, velocity):
    conn = mysql.connector.connect(**DB_CFG)
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO vibration_data (motor_id,timestamp,velocity_in_s) VALUES (%s,NOW(),%s)",
        (motor_id, velocity)
    )
    conn.commit(); conn.close()

# ---------- TRAIN LSTM ----------
def train_lstm():
    conn = mysql.connector.connect(**DB_CFG)
    df = pd.read_sql("SELECT velocity_in_s FROM vibration_data ORDER BY timestamp", conn)
    conn.close()
    if len(df) < LOOK_BACK + 1:
        print("Data belum cukup untuk training")
        return

    dataset = df.values.astype('float32').reshape(-1,1)
    scaler = MinMaxScaler()
    dataset = scaler.fit_transform(dataset)

    X, y = [], []
    for i in range(len(dataset)-LOOK_BACK):
        X.append(dataset[i:i+LOOK_BACK,0])
        y.append(dataset[i+LOOK_BACK,0])
    X, y = np.array(X), np.array(y)
    X = X.reshape(X.shape[0], 1, X.shape[1])

    model = Sequential([
        LSTM(32, input_shape=(1, LOOK_BACK)),
        Dense(1)
    ])
    model.compile(loss='mse', optimizer='adam')
    model.fit(X, y, epochs=20, batch_size=8, verbose=0)
    model.save(MODEL_PATH)
    print(f"[{dt.datetime.now()}] Model dilatih & disimpan.")

# ---------- PREDIKSI HEALTH TERBARU ----------
def predict_and_store():
    if not os.path.exists(MODEL_PATH): 
        return
    model = load_model(MODEL_PATH)

    conn = mysql.connector.connect(**DB_CFG)
    df = pd.read_sql(
        f"SELECT velocity_in_s FROM vibration_data ORDER BY timestamp DESC LIMIT {LOOK_BACK}",
        conn
    )
    conn.close()
    if len(df) < LOOK_BACK:
        return

    scaler = MinMaxScaler()
    vals = df[::-1]['velocity_in_s'].values.reshape(-1,1)  # urut lama→baru
    scaled = scaler.fit_transform(vals)
    X_pred = np.array([scaled]).reshape(1,1,LOOK_BACK)

    pred_scaled = model.predict(X_pred)
    pred_velocity = scaler.inverse_transform(pred_scaled)[0][0]
    health = velocity_to_health(pred_velocity)

    conn = mysql.connector.connect(**DB_CFG)
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO motor_health (motor_id,timestamp,health_percent,predicted_velocity) VALUES (%s,NOW(),%s,%s)",
        (1, health, pred_velocity)
    )
    conn.commit(); conn.close()
    print(f"[{dt.datetime.now()}] Health: {health}% Velocity Pred: {pred_velocity:.3f}")

# ---------- MQTT CALLBACK ----------
def on_message(client, userdata, msg):
    payload = json.loads(msg.payload.decode())
    save_velocity(payload["motor_id"], payload["velocity"])

# ---------- BACKGROUND JOB ----------
def scheduler():
    while True:
        now = dt.datetime.now()
        # train tiap jam 01:00
        if now.minute == 0 and now.hour == 1:
            train_lstm()
        # prediksi setiap 5 menit
        if now.minute % 5 == 0:
            predict_and_store()
        time.sleep(60)

# ---------- MAIN ----------
def main():
    create_tables()
    threading.Thread(target=scheduler, daemon=True).start()
    client = mqtt.Client()
    client.on_message = on_message
    client.connect("broker-ip", 1883)
    client.subscribe("motor/velocity")
    print("System berjalan...")
    client.loop_forever()

if __name__ == "__main__":
    main()
