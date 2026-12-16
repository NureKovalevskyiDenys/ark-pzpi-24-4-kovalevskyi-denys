import time
import math
import json
import gc
import network
import urequests
from machine import Pin, ADC
import dht
import sys
import select

# py -m mpremote connect rfc2217://localhost:4000 fs cp main.py :main.py + reset

# Конфігурація пристрою
CONFIG_FILE = "device_config.json"
BUFFER_FILE = "offline_buffer.json"

DEFAULT_CONFIG = {
    "server_url": "https://jv02cqn9-8000.euw.devtunnels.ms",
    "device_id": 1,
    "polling_interval_sec": 8,
    "filter_window_size": 3,
    "max_buffer_size": 50,
    "thresholds": {
        "min_temp": 18.0,
        "max_temp": 28.0,
        "min_humidity": 40.0,
        "max_humidity": 75.0,
        "min_water_level": 20.0
    }
}

def load_config():
    try:
        with open(CONFIG_FILE, "r") as f:
            return json.load(f)
    except OSError:
        save_config(DEFAULT_CONFIG)
        return DEFAULT_CONFIG

def save_config(cfg):
    with open(CONFIG_FILE, "w") as f:
        json.dump(cfg, f)

# Інтерактивна консоль налаштування (CLI)
poller = select.poll()
poller.register(sys.stdin, select.POLLIN)

cli_buf = ""
paused = False

def print_config(cfg):
    th = cfg["thresholds"]
    print("wifi.ssid      Wokwi-GUEST")
    print("server         {}".format(cfg.get("server_url")))
    print("device_id      {}".format(cfg.get("device_id")))
    print("interval       {} s".format(cfg.get("polling_interval_sec")))
    print("thresholds     T:[{}..{}]C, H:[{}..{}]%, W>={}%".format(
        th["min_temp"], th["max_temp"],
        th["min_humidity"], th["max_humidity"],
        th["min_water_level"]
    ))

def handle_cli_command(line, cfg):
    global paused
    parts = line.strip().split()
    if not parts:
        return
    cmd = parts[0].lower()
    th = cfg["thresholds"]

    if cmd == "show":
        print_config(cfg)
    elif cmd == "pause":
        paused = True
        print("[cli] Пауза вимірювань. Вводьте команди, потім 'resume'")
    elif cmd == "resume":
        paused = False
        print("[cli] Вимірювання відновлено")
    elif cmd == "help":
        print("Команди: show | pause | resume | set interval <сек> | set max_temp <C> | set min_temp <C> | set max_hum <%> | set min_hum <%> | set min_water <%> | set device_id <id> | set server <url>")
    elif cmd == "set" and len(parts) >= 3:
        key, val = parts[1].lower(), parts[2]
        try:
            if key == "interval":
                cfg["polling_interval_sec"] = max(1, int(val))
            elif key == "device_id":
                cfg["device_id"] = int(val)
            elif key == "server":
                cfg["server_url"] = val.rstrip("/")
            elif key in ("min_temp", "max_temp"):
                th[key] = float(val)
            elif key in ("min_hum", "min_humidity"):
                th["min_humidity"] = float(val)
            elif key in ("max_hum", "max_humidity"):
                th["max_humidity"] = float(val)
            elif key in ("min_water", "min_water_level"):
                th["min_water_level"] = float(val)
            else:
                print("[cli] Невідомий параметр:", key)
                return
            save_config(cfg)
            print("[cli] Збережено: {} = {}".format(key, val))
        except ValueError:
            print("[cli] Некоректне значення:", val)
    else:
        print("[cli] Невідома команда. Введіть 'help'")

def wait_with_cli(seconds, cfg):
    global cli_buf
    sys.stdout.write("> ")
    end_ms = time.ticks_add(time.ticks_ms(), int(seconds * 1000))
    while paused or time.ticks_diff(end_ms, time.ticks_ms()) > 0:
        if poller.poll(20):
            while poller.poll(0):
                ch = sys.stdin.read(1)
                if not ch:
                    break
                if ch in ("\r", "\n"):
                    if cli_buf.strip():
                        sys.stdout.write("\r\n")
                        was_paused = paused
                        handle_cli_command(cli_buf, cfg)
                        cli_buf = ""
                        if was_paused and not paused:
                            return
                        end_ms = time.ticks_add(time.ticks_ms(), 6000)
                        sys.stdout.write("> ")
                elif ch in ("\x08", "\x7f"):
                    if cli_buf:
                        cli_buf = cli_buf[:-1]
                        sys.stdout.write("\b \b")
                else:
                    cli_buf += ch
                    sys.stdout.write(ch)
                    end_ms = time.ticks_add(time.ticks_ms(), 4000)
    if cli_buf:
        cli_buf = ""
    sys.stdout.write("\r\n")

# Математична обробка
class MedianFilter:
    def __init__(self, window_size=3):
        self.window_size = max(1, window_size)
        self.windows = {"temperature": [], "humidity": [], "light_level": [], "water_level": []}

    def apply(self, raw):
        res = dict(raw)
        for key in self.windows:
            val = raw[key]
            buf = self.windows[key]
            buf.append(val)
            if len(buf) > self.window_size:
                buf.pop(0)
            s = sorted(buf)
            n = len(s)
            med = s[n // 2] if n % 2 == 1 else (s[n // 2 - 1] + s[n // 2]) / 2.0
            res[key] = round(med, 2)
        return res

def calculate_dew_point(temp_c, humidity):
    rh = max(1.0, min(100.0, humidity))
    a, b = 17.27, 237.7
    gamma = (a * temp_c) / (b + temp_c) + math.log(rh / 100.0)
    return round((b * gamma) / (a - gamma), 2)

def evaluate_local_state(reading, th):
    score = 0.0
    alerts = []
    t, h, w = reading["temperature"], reading["humidity"], reading["water_level"]
    door = reading["door_is_open"]

    if t < th["min_temp"]:
        score += min(40.0, (th["min_temp"] - t) * 8.0)
        alerts.append("LOW_TEMP")
    elif t > th["max_temp"]:
        score += min(40.0, (t - th["max_temp"]) * 8.0)
        alerts.append("HIGH_TEMP")

    if h < th["min_humidity"]:
        score += min(20.0, (th["min_humidity"] - h) * 1.5)
        alerts.append("LOW_HUM")
    elif h > th["max_humidity"]:
        score += min(20.0, (h - th["max_humidity"]) * 1.5)
        alerts.append("HIGH_HUM")

    if w < th["min_water_level"]:
        score += min(25.0, (th["min_water_level"] - w) * 2.0)
        alerts.append("LOW_WATER")

    if door:
        score += 35.0
        alerts.append("DOOR_OPEN")

    score = round(min(100.0, score), 2)
    status = "CRITICAL" if (score >= 50.0 or door) else ("WARNING" if score >= 15.0 else "OK")
    return {
        "dew_point": calculate_dew_point(t, h),
        "deviation_index": score,
        "status": status,
        "alerts": alerts
    }

# Офлайн-буфер
offline_buffer = []

def send_telemetry(url, payload):
    headers = {"Connection": "close"}
    for attempt in range(2):
        r = None
        gc.collect()
        try:
            r = urequests.post(
                url + "/api/v1/telemetry",
                json=payload,
                headers=headers,
                timeout=10
            )
            ok = r.status_code in (200, 201)
            if not ok:
                print("[http err]", r.status_code)
            return ok
        except Exception as e:
            if attempt == 1:
                print("[net err]", e)
            else:
                time.sleep(1.0)
        finally:
            if r:
                r.close()
            gc.collect()
    return False

# Ініціалізація апаратної частини ESP32
dht_sensor = dht.DHT22(Pin(15))
adc_water = ADC(Pin(34))
adc_water.atten(ADC.ATTN_11DB)
adc_light = ADC(Pin(35))
adc_light.atten(ADC.ATTN_11DB)
door_switch = Pin(4, Pin.IN, Pin.PULL_UP)
led_alarm = Pin(2, Pin.OUT)

def connect_wifi(): 
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    time.sleep(0.5)
    wlan.connect("Wokwi-GUEST", "")
    print("[wifi] Підключення до Wokwi-GUEST...", end="")
    for _ in range(30):
        if wlan.isconnected():
            print(" OK:", wlan.ifconfig()[0])
            return True
        print(".", end="")
        time.sleep(0.5)
    print(" OFFLINE, status =", wlan.status())
    return False

# Головний цикл
config = load_config()
flt = MedianFilter(config["filter_window_size"])
connect_wifi()
cycle = 0

print("[boot] ZooCare ESP32 запущено. device_id =", config["device_id"])
print("[cli] Введіть 'show', 'pause' або 'help' після появи '> '")

while True:
    cycle += 1
    try:
        dht_sensor.measure()
        raw = {
            "temperature": round(dht_sensor.temperature(), 2),
            "humidity": round(dht_sensor.humidity(), 2),
            "water_level": round(adc_water.read() / 4095.0 * 100.0, 2),
            "light_level": round(adc_light.read() / 4095.0 * 1000.0, 2),
            "door_is_open": (door_switch.value() == 0),
        }
    except OSError:
        print("[err] Помилка зчитування DHT22")
        wait_with_cli(2, config)
        continue

    filtered = flt.apply(raw)
    st = evaluate_local_state(filtered, config["thresholds"])

    # Управління світлодіодом тривоги
    led_alarm.value(1 if st["status"] in ("WARNING", "CRITICAL") else 0)

    print("[measure] #{} T={}C H={}%, W={}%, L={}lx, door={} | DP={}C, idx={} [{}] {}".format(
        cycle, filtered["temperature"], filtered["humidity"],
        filtered["water_level"], filtered["light_level"],
        int(filtered["door_is_open"]), st["dew_point"],
        st["deviation_index"], st["status"], ",".join(st["alerts"])
    ))

    # Формування пакета за схемою TelemetryCreate
    t_now = time.gmtime()
    iso_time = "{:04d}-{:02d}-{:02d}T{:02d}:{:02d}:{:02d}Z".format(*t_now[:6])
    payload = {
        "device_id": config["device_id"],
        "temperature": filtered["temperature"],
        "humidity": filtered["humidity"],
        "light_level": filtered["light_level"],
        "water_level": filtered["water_level"],
        "door_is_open": filtered["door_is_open"],
        "recorded_at": iso_time
    }

    # Синхронізація буфера + відправка поточного пакета
    if offline_buffer:
        sent = 0
        for item in offline_buffer:
            if send_telemetry(config["server_url"], item):
                sent += 1
                time.sleep(1.5)  # пауза, щоб TLS-сокет встиг закритися
            else:
                break
        if sent:
            del offline_buffer[:sent]
            print("[sync] Відправлено з буфера:", sent, "| Залишилось:", len(offline_buffer))

    if send_telemetry(config["server_url"], payload):
        print("[send] 1 record confirmed")
    else:
        if len(offline_buffer) >= config["max_buffer_size"]:
            offline_buffer.pop(0)
        offline_buffer.append(payload)
        print("[buffer] {} of {} records (offline)".format(len(offline_buffer), config["max_buffer_size"]))

    wait_with_cli(config["polling_interval_sec"], config)