import uuid
from datetime import datetime, timezone
from fastapi.testclient import TestClient
from main import app
# py -m pytest -v -s test_api.py
# deactivate
client = TestClient(app)

# Унікальний суфікс для повторних запусків тестів без конфліктів UNIQUE у БД
RUN_ID = uuid.uuid4().hex[:6]

# Спільний стан для передачі ID між етапами тестування
state = {}


def test_1_register_users():
    """Тест 1: Реєстрація адміністратора та доглядача (взаємодія з таблицею Users)."""
    admin_resp = client.post("/api/v1/auth/register", json={
        "email": f"admin_{RUN_ID}@zoocare.ua",
        "password": "AdminPassword123",
        "full_name": "Олександр Коваленко",
        "role": "Admin"
    })
    assert admin_resp.status_code == 201
    state["admin_id"] = admin_resp.json()["user_id"]

    keeper_resp = client.post("/api/v1/auth/register", json={
        "email": f"keeper_{RUN_ID}@zoocare.ua",
        "password": "KeeperPassword123",
        "full_name": "Іван Петренко",
        "role": "Keeper"
    })
    assert keeper_resp.status_code == 201
    state["keeper_id"] = keeper_resp.json()["user_id"]

    print(f"\n[OK] Створено користувачів: Admin ID={state['admin_id']}, Keeper ID={state['keeper_id']}")


def test_2_create_group_and_enclosure():
    """Тест 2: Створення групи тварин та вольєра з порогами мікроклімату."""
    group_resp = client.post("/api/v1/animal-groups", json={
        "name": f"Великі котячі {RUN_ID}",
        "species": "Panthera leo",
        "care_instructions": "Температура 18-28 °C. Щоденна перевірка замків."
    })
    assert group_resp.status_code == 201
    state["group_id"] = group_resp.json()["group_id"]

    enclosure_resp = client.post("/api/v1/enclosures", json={
        "group_id": state["group_id"],
        "name": f"Вольєр Левів ({RUN_ID})",
        "zone": "Савана",
        "qr_code_token": f"QR-LION-{RUN_ID}",
        "ble_mac_address": "AA:BB:CC:11:22:33",
        "min_temp": 18.0,
        "max_temp": 28.0,
        "min_humidity": 30.0,
        "max_humidity": 70.0,
        "min_water_level": 20.0
    })
    assert enclosure_resp.status_code == 201
    state["enclosure_id"] = enclosure_resp.json()["enclosure_id"]

    print(f"\n[OK] Створено групу ID={state['group_id']} та вольєр ID={state['enclosure_id']}")


def test_3_iot_telemetry_and_alerts():
    """Тест 3: Реєстрація ESP32, передача критичної телеметрії та перевірка тривог."""
    device_resp = client.post("/api/v1/devices", json={
        "enclosure_id": state["enclosure_id"],
        "serial_number": f"ESP32-{RUN_ID}",
        "api_key": f"secret-key-{RUN_ID}"
    })
    assert device_resp.status_code == 201
    state["device_id"] = device_resp.json()["device_id"]

    # Імітуємо критичну ситуацію: температура 12.5 °C (нижче 18) та відчинені двері
    telemetry_resp = client.post("/api/v1/telemetry", json={
        "device_id": state["device_id"],
        "temperature": 12.5,
        "humidity": 45.0,
        "light_level": 320.0,
        "water_level": 50.0,
        "door_is_open": True,
        "recorded_at": datetime.now(timezone.utc).isoformat()
    })
    assert telemetry_resp.status_code == 201

    # Перевіряємо, що сервер автоматично створив тривоги
    alerts_resp = client.get("/api/v1/alerts?only_active=true")
    assert alerts_resp.status_code == 200
    device_alerts = [a for a in alerts_resp.json() if a["device_id"] == state["device_id"]]
    assert len(device_alerts) == 2

    # Закриваємо першу тривогу
    first_alert_id = device_alerts[0]["alert_id"]
    resolve_resp = client.patch(f"/api/v1/alerts/{first_alert_id}/resolve")
    assert resolve_resp.status_code == 200
    assert resolve_resp.json()["is_resolved"] is True

    print(f"\n[OK] IoT ID={state['device_id']}: телеметрію збережено, згенеровано 2 тривоги, тривогу ID={first_alert_id} закрито")


def test_4_routes_tasks_and_execution():
    """Тест 4: Створення маршруту, призначення завдання та верифікація виконання через QR."""
    route_resp = client.post("/api/v1/routes", json={
        "created_by": state["admin_id"],
        "name": f"Ранковий обхід ({RUN_ID})",
        "description": "Годування та перевірка замків"
    })
    assert route_resp.status_code == 201
    state["route_id"] = route_resp.json()["route_id"]

    task_resp = client.post("/api/v1/tasks", json={
        "route_id": state["route_id"],
        "enclosure_id": state["enclosure_id"],
        "assigned_to": state["keeper_id"],
        "title": "Ранкове годування левів",
        "checklist_json": '["Перевірити воду", "Видати корм", "Зачинити замок"]',
        "scheduled_at": datetime.now(timezone.utc).isoformat()
    })
    assert task_resp.status_code == 201
    state["task_id"] = task_resp.json()["task_id"]

    exec_resp = client.post(f"/api/v1/tasks/{state['task_id']}/execute", json={
        "keeper_id": state["keeper_id"],
        "verification_method": "QR",
        "completed_checklist_json": '["Перевірити воду", "Видати корм", "Зачинити замок"]',
        "photo_url": "https://storage.zoocare.ua/photos/task1.jpg",
        "notes": "Усе в нормі",
        "completed_at": datetime.now(timezone.utc).isoformat()
    })
    assert exec_resp.status_code == 201

    # Перевіряємо, що статус завдання оновився на Completed
    tasks_resp = client.get(f"/api/v1/tasks?assigned_to={state['keeper_id']}")
    assert tasks_resp.status_code == 200
    assert tasks_resp.json()[0]["status"] == "Completed"

    print(f"\n[OK] Завдання ID={state['task_id']} виконано через QR, статус оновлено на Completed")