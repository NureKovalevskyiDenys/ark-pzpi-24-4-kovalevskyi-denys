import os
import uuid
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)

RUN_ID = uuid.uuid4().hex[:6]
state = {}


def test_1_prepare_data_for_lab3():
    """Підготовка даних: користувачі, вольєр, IoT-пристрій, серія телеметрії та завдання."""
    # 1. Реєстрація Admin та Keeper
    admin_resp = client.post("/api/v1/auth/register", json={
        "email": f"admin_l3_{RUN_ID}@zoocare.ua",
        "password": "AdminPassword123",
        "full_name": "Олександр Коваленко",
        "role": "Admin"
    })
    assert admin_resp.status_code == 201
    state["admin_id"] = admin_resp.json()["user_id"]

    keeper_resp = client.post("/api/v1/auth/register", json={
        "email": f"keeper_l3_{RUN_ID}@zoocare.ua",
        "password": "KeeperPassword123",
        "full_name": "Іван Петренко",
        "role": "Keeper"
    })
    assert keeper_resp.status_code == 201
    state["keeper_id"] = keeper_resp.json()["user_id"]

    # 2. Група тварин та вольєр
    group_resp = client.post("/api/v1/animal-groups", json={
        "name": f"Примати {RUN_ID}",
        "species": "Pan troglodytes",
        "care_instructions": "Температура 18-28 °C, вологість 30-70%, мінімальний рівень води 20%."
    })
    assert group_resp.status_code == 201

    qr_token = f"QR-CHIMP-{RUN_ID}"
    enclosure_resp = client.post("/api/v1/enclosures", json={
        "group_id": group_resp.json()["group_id"],
        "name": f"Вольєр Приматів ({RUN_ID})",
        "zone": "Тропіки",
        "qr_code_token": qr_token,
        "ble_mac_address": "AA:BB:CC:44:55:66",
        "min_temp": 18.0,
        "max_temp": 28.0,
        "min_humidity": 30.0,
        "max_humidity": 70.0,
        "min_water_level": 20.0
    })
    assert enclosure_resp.status_code == 201
    state["enclosure_id"] = enclosure_resp.json()["enclosure_id"]
    state["qr_token"] = qr_token

    # 3. IoT-пристрій та 3 пакети телеметрії (вода падає рівно на 10% за годину: 80 -> 70 -> 60)
    device_resp = client.post("/api/v1/devices", json={
        "enclosure_id": state["enclosure_id"],
        "serial_number": f"ESP32-L3-{RUN_ID}",
        "api_key": f"secret-l3-{RUN_ID}"
    })
    assert device_resp.status_code == 201
    device_id = device_resp.json()["device_id"]

    base_time = datetime.now(timezone.utc) - timedelta(hours=3)
    telemetry_batch = [
        {"temp": 22.0, "hum": 50.0, "water": 80.0, "door": False, "offset_h": 0},
        {"temp": 24.0, "hum": 55.0, "water": 70.0, "door": False, "offset_h": 1},
        {"temp": 14.0, "hum": 52.0, "water": 60.0, "door": True,  "offset_h": 2},
    ]

    for item in telemetry_batch:
        resp = client.post("/api/v1/telemetry", json={
            "device_id": device_id,
            "temperature": item["temp"],
            "humidity": item["hum"],
            "light_level": 300.0,
            "water_level": item["water"],
            "door_is_open": item["door"],
            "recorded_at": (base_time + timedelta(hours=item["offset_h"])).isoformat()
        })
        assert resp.status_code == 201

    # 4. Маршрут і 2 завдання (1 виконано із запізненням 10 хв, 1 залишено Pending)
    route_resp = client.post("/api/v1/routes", json={
        "created_by": state["admin_id"],
        "name": f"Денний обхід ({RUN_ID})",
        "description": "Перевірка мікроклімату та годування"
    })
    assert route_resp.status_code == 201
    route_id = route_resp.json()["route_id"]

    t1 = client.post("/api/v1/tasks", json={
        "route_id": route_id,
        "enclosure_id": state["enclosure_id"],
        "assigned_to": state["keeper_id"],
        "title": "Годування приматів",
        "checklist_json": '["Перевірити воду", "Видати фрукти"]',
        "scheduled_at": base_time.isoformat()
    })
    assert t1.status_code == 201
    task1_id = t1.json()["task_id"]

    t2 = client.post("/api/v1/tasks", json={
        "route_id": route_id,
        "enclosure_id": state["enclosure_id"],
        "assigned_to": state["keeper_id"],
        "title": "Вечірня перевірка замків",
        "checklist_json": '["Оглянути двері"]',
        "scheduled_at": (base_time + timedelta(hours=4)).isoformat()
    })
    assert t2.status_code == 201

    exec_resp = client.post(f"/api/v1/tasks/{task1_id}/execute", json={
        "keeper_id": state["keeper_id"],
        "verification_method": "QR",
        "completed_checklist_json": '["Перевірити воду", "Видати фрукти"]',
        "notes": "Виконано з невеликою затримкою",
        "completed_at": (base_time + timedelta(minutes=10)).isoformat()
    })
    assert exec_resp.status_code == 201

    print(f"\n[OK] Підготовлено тестові дані (RUN_ID={RUN_ID})")


def test_2_business_logic_microclimate_and_water():
    """Тест бізнес-логіки: аналіз мікроклімату (індекс ризику) та прогноз рівня води."""
    mc_resp = client.get(f"/api/v1/analytics/enclosures/{state['enclosure_id']}/microclimate")
    assert mc_resp.status_code == 200
    mc = mc_resp.json()
    assert mc["samples_count"] == 3
    assert mc["door_open_events"] == 1
    assert mc["risk_index"] > 0

    print(
        f"\n[OK] Мікроклімат: avg_temp={mc['avg_temperature']} °C, "
        f"std_dev={mc['temp_std_dev']}, risk_index={mc['risk_index']} ({mc['status']})"
    )

    water_resp = client.get(f"/api/v1/analytics/enclosures/{state['enclosure_id']}/water-prediction")
    assert water_resp.status_code == 200
    w = water_resp.json()
    assert w["trend"] == "Decreasing"
    assert w["change_rate_per_hour"] == -10.0
    assert w["estimated_hours_to_threshold"] == 4.0

    print(
        f"[OK] Прогноз води: поточний рівень={w['current_water_level']}%, "
        f"швидкість={w['change_rate_per_hour']}%/год, до мінімуму залишилось {w['estimated_hours_to_threshold']} год"
    )


def test_3_business_logic_keeper_kpi():
    """Тест бізнес-логіки: розрахунок KPI доглядача."""
    kpi_resp = client.get(f"/api/v1/analytics/keepers/{state['keeper_id']}/kpi")
    assert kpi_resp.status_code == 200
    kpi = kpi_resp.json()
    assert kpi["total_tasks"] == 2
    assert kpi["completed_tasks"] == 1
    assert kpi["completion_rate_percent"] == 50.0
    assert kpi["avg_delay_minutes"] == 10.0
    assert kpi["kpi_score"] == 45.0

    print(
        f"\n[OK] KPI доглядача ({kpi['full_name']}): виконано {kpi['completed_tasks']}/{kpi['total_tasks']} "
        f"({kpi['completion_rate_percent']}%), сер. затримка={kpi['avg_delay_minutes']} хв, KPI={kpi['kpi_score']}"
    )


def test_4_admin_access_and_user_management():
    """Тест адміністрування: перевірка прав доступу (403 для Keeper) та блокування користувача."""
    # Звичайний доглядач не має доступу до адмін-функцій
    forbidden_resp = client.get(f"/api/v1/admin/status?admin_id={state['keeper_id']}")
    assert forbidden_resp.status_code == 403

    # Адміністратор блокує, а потім розблоковує доглядача
    block_resp = client.patch(
        f"/api/v1/admin/users/{state['keeper_id']}?admin_id={state['admin_id']}",
        json={"is_active": False}
    )
    assert block_resp.status_code == 200
    assert block_resp.json()["is_active"] is False

    unblock_resp = client.patch(
        f"/api/v1/admin/users/{state['keeper_id']}?admin_id={state['admin_id']}",
        json={"is_active": True}
    )
    assert unblock_resp.status_code == 200
    assert unblock_resp.json()["is_active"] is True

    print(f"\n[OK] Адміністрування користувачів: доступ для Keeper заблоковано (403), блокування/розблокування працює")


def test_5_admin_backup_export_import_and_status():
    """Тест адміністрування: резервне копіювання, експорт/імпорт налаштувань та статус системи."""
    # 1. Резервне копіювання
    backup_resp = client.post(f"/api/v1/admin/backup?admin_id={state['admin_id']}")
    assert backup_resp.status_code == 200
    backup_data = backup_resp.json()
    assert os.path.exists(backup_data["file_path"])

    # 2. Експорт налаштувань
    export_resp = client.get(f"/api/v1/admin/settings/export?admin_id={state['admin_id']}")
    assert export_resp.status_code == 200
    exported_tokens = [e["qr_code_token"] for e in export_resp.json()["enclosures"]]
    assert state["qr_token"] in exported_tokens

    # 3. Імпорт оновлених налаштувань
    import_resp = client.post(
        f"/api/v1/admin/settings/import?admin_id={state['admin_id']}",
        json={
            "enclosures": [
                {
                    "qr_code_token": state["qr_token"],
                    "min_temp": 19.5,
                    "max_temp": 27.5
                }
            ]
        }
    )
    assert import_resp.status_code == 200
    assert import_resp.json()["updated_enclosures"] == 1

    # 4. Загальний статус системи
    status_resp = client.get(f"/api/v1/admin/status?admin_id={state['admin_id']}")
    assert status_resp.status_code == 200
    st = status_resp.json()
    assert st["users_total"] >= 2
    assert st["telemetry_records"] >= 3

    print(
        f"\n[OK] Бекап створено: {backup_data['backup_file']} | "
        f"Експорт/імпорт пройдено | Статус: users={st['users_total']}, "
        f"telemetry={st['telemetry_records']}, active_alerts={st['active_alerts']}"
    )