import hashlib
from datetime import datetime, timezone
from typing import List, Optional
from fastapi import FastAPI, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy import event

import models
import schemas
import business_logic
import admin_service
from database import get_db, engine, Base, ensure_database_exists

app = FastAPI(
    title="ZooCare API",
    description="REST API серверної частини системи догляду за тваринами в зоопарках «ZooCare»",
    version="1.0.0"
)

# Автоматична ініціалізація БД та таблиць при старті сервера
ensure_database_exists()
Base.metadata.create_all(bind=engine)

from sqlalchemy import event

@event.listens_for(engine, "connect")
def _configure_pyodbc_encoding(dbapi_connection, connection_record):
    try:
        dbapi_connection.setdecoding(pyodbc.SQL_WCHAR, encoding="utf-16le")
        dbapi_connection.setencoding(encoding="utf-16le")
    except Exception:
        pass


def hash_secret(value: str) -> str:
    """Хешування паролів та API-ключів за алгоритмом SHA-256."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


# --- Системні ендпоінти ---

@app.get("/health", tags=["System"])
def health_check():
    """Перевірка доступності серверної частини."""
    return {"status": "ok", "service": "ZooCare API"}


# --- Користувачі ---

@app.post("/api/v1/auth/register", response_model=schemas.UserResponse, status_code=status.HTTP_201_CREATED, tags=["Users"])
def register_user(user: schemas.UserCreate, db: Session = Depends(get_db)):
    try:
        db_user = models.User(
            email=user.email,
            password_hash=hash_secret(user.password),
            full_name=user.full_name,
            role=user.role
        )
        db.add(db_user)
        db.commit()
        db.refresh(db_user)
        return db_user
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Користувач із таким email вже існує або вказано некоректну роль.")
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Помилка БД: {str(exc)}")


@app.get("/api/v1/users", response_model=List[schemas.UserResponse], tags=["Users"])
def get_users(db: Session = Depends(get_db)):
    return db.query(models.User).all()


# --- Групи тварин ---

@app.post("/api/v1/animal-groups", response_model=schemas.AnimalGroupResponse, status_code=status.HTTP_201_CREATED, tags=["AnimalGroups"])
def create_animal_group(group: schemas.AnimalGroupCreate, db: Session = Depends(get_db)):
    try:
        db_group = models.AnimalGroup(**group.model_dump())
        db.add(db_group)
        db.commit()
        db.refresh(db_group)
        return db_group
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Помилка створення групи: {str(exc)}")


@app.get("/api/v1/animal-groups", response_model=List[schemas.AnimalGroupResponse], tags=["AnimalGroups"])
def get_animal_groups(db: Session = Depends(get_db)):
    return db.query(models.AnimalGroup).all()


# --- Вольєри ---

@app.post("/api/v1/enclosures", response_model=schemas.EnclosureResponse, status_code=status.HTTP_201_CREATED, tags=["Enclosures"])
def create_enclosure(enclosure: schemas.EnclosureCreate, db: Session = Depends(get_db)):
    try:
        db_enclosure = models.Enclosure(**enclosure.model_dump())
        db.add(db_enclosure)
        db.commit()
        db.refresh(db_enclosure)
        return db_enclosure
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Перевірте group_id або унікальність qr_code_token.")


@app.get("/api/v1/enclosures", response_model=List[schemas.EnclosureResponse], tags=["Enclosures"])
def get_enclosures(db: Session = Depends(get_db)):
    return db.query(models.Enclosure).all()


@app.delete("/api/v1/enclosures/{enclosure_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["Enclosures"])
def delete_enclosure(enclosure_id: int, db: Session = Depends(get_db)):
    enclosure = db.query(models.Enclosure).filter(models.Enclosure.enclosure_id == enclosure_id).first()
    if not enclosure:
        raise HTTPException(status_code=404, detail="Вольєр не знайдено.")
    try:
        db.delete(enclosure)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Неможливо видалити вольєр, до якого прив'язані пристрої або завдання.")


# --- IoT-пристрої та Телеметрія ---

@app.post("/api/v1/devices", response_model=schemas.IoTDeviceResponse, status_code=status.HTTP_201_CREATED, tags=["IoT"])
def register_device(device: schemas.IoTDeviceCreate, db: Session = Depends(get_db)):
    try:
        db_device = models.IoTDevice(
            enclosure_id=device.enclosure_id,
            serial_number=device.serial_number,
            api_key_hash=hash_secret(device.api_key),
            status="Online",
            last_seen_at=datetime.now(timezone.utc)
        )
        db.add(db_device)
        db.commit()
        db.refresh(db_device)
        return db_device
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Помилка реєстрації пристрою (перевірте enclosure_id або serial_number).")


@app.post("/api/v1/telemetry", response_model=schemas.TelemetryResponse, status_code=status.HTTP_201_CREATED, tags=["IoT"])
def create_telemetry(data: schemas.TelemetryCreate, db: Session = Depends(get_db)):
    device = db.query(models.IoTDevice).filter(models.IoTDevice.device_id == data.device_id).first()
    if not device:
        raise HTTPException(status_code=404, detail="IoT-пристрій не знайдено.")

    try:
        log = models.TelemetryLog(**data.model_dump())
        db.add(log)
        device.last_seen_at = datetime.now(timezone.utc)
        device.status = "Online"

        # Перевірка критичних порогів мікроклімату та стану дверей
        enclosure = device.enclosure
        if enclosure and data.temperature is not None:
            if (enclosure.min_temp is not None and data.temperature < float(enclosure.min_temp)) or \
               (enclosure.max_temp is not None and data.temperature > float(enclosure.max_temp)):
                alert = models.Alert(
                    enclosure_id=enclosure.enclosure_id,
                    device_id=device.device_id,
                    alert_type="TemperatureOutOfRange",
                    message=f"Критична температура у вольєрі '{enclosure.name}': {data.temperature} °C",
                    severity="High"
                )
                db.add(alert)

        if data.door_is_open and enclosure:
            alert = models.Alert(
                enclosure_id=enclosure.enclosure_id,
                device_id=device.device_id,
                alert_type="DoorOpen",
                message=f"Зафіксовано відчинені двері у вольєрі '{enclosure.name}'",
                severity="Critical"
            )
            db.add(alert)

        db.commit()
        db.refresh(log)
        return log
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Помилка збереження телеметрії: {str(exc)}")


@app.get("/api/v1/telemetry/{device_id}", response_model=List[schemas.TelemetryResponse], tags=["IoT"])
def get_device_telemetry(device_id: int, db: Session = Depends(get_db)):
    return (
        db.query(models.TelemetryLog)
        .filter(models.TelemetryLog.device_id == device_id)
        .order_by(models.TelemetryLog.recorded_at.desc())
        .all()
    )


# --- Тривожні сповіщення ---

@app.get("/api/v1/alerts", response_model=List[schemas.AlertResponse], tags=["Alerts"])
def get_alerts(only_active: bool = False, db: Session = Depends(get_db)):
    query = db.query(models.Alert)
    if only_active:
        query = query.filter(models.Alert.is_resolved == False)
    return query.order_by(models.Alert.created_at.desc()).all()


@app.patch("/api/v1/alerts/{alert_id}/resolve", response_model=schemas.AlertResponse, tags=["Alerts"])
def resolve_alert(alert_id: int, db: Session = Depends(get_db)):
    alert = db.query(models.Alert).filter(models.Alert.alert_id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="Сповіщення не знайдено.")
    alert.is_resolved = True
    alert.resolved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(alert)
    return alert


# --- Маршрути та завдання догляду ---

@app.post("/api/v1/routes", response_model=schemas.RouteResponse, status_code=status.HTTP_201_CREATED, tags=["Tasks"])
def create_route(route: schemas.RouteCreate, db: Session = Depends(get_db)):
    try:
        db_route = models.Route(**route.model_dump())
        db.add(db_route)
        db.commit()
        db.refresh(db_route)
        return db_route
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Користувача created_by не знайдено.")


@app.post("/api/v1/tasks", response_model=schemas.CareTaskResponse, status_code=status.HTTP_201_CREATED, tags=["Tasks"])
def create_task(task: schemas.CareTaskCreate, db: Session = Depends(get_db)):
    try:
        db_task = models.CareTask(**task.model_dump())
        db.add(db_task)
        db.commit()
        db.refresh(db_task)
        return db_task
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Перевірте route_id, enclosure_id та assigned_to.")


@app.get("/api/v1/tasks", response_model=List[schemas.CareTaskResponse], tags=["Tasks"])
def get_tasks(assigned_to: Optional[int] = None, db: Session = Depends(get_db)):
    query = db.query(models.CareTask)
    if assigned_to is not None:
        query = query.filter(models.CareTask.assigned_to == assigned_to)
    return query.all()


@app.post("/api/v1/tasks/{task_id}/execute", response_model=schemas.TaskExecutionResponse, status_code=status.HTTP_201_CREATED, tags=["Tasks"])
def execute_task(task_id: int, execution: schemas.TaskExecutionCreate, db: Session = Depends(get_db)):
    task = db.query(models.CareTask).filter(models.CareTask.task_id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Завдання не знайдено.")
    try:
        db_exec = models.TaskExecution(task_id=task_id, **execution.model_dump())
        task.status = "Completed"
        db.add(db_exec)
        db.commit()
        db.refresh(db_exec)
        return db_exec
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Завдання вже виконано або вказано некоректний keeper_id / verification_method.")


# --- Бізнес-логіка та аналітика ---

@app.get("/api/v1/analytics/enclosures/{enclosure_id}/microclimate", tags=["Business Logic"])
def get_enclosure_microclimate_analysis(enclosure_id: int, db: Session = Depends(get_db)):
    """Комплексний аналіз мікроклімату вольєра та індекс ризику."""
    return business_logic.analyze_enclosure_microclimate(db, enclosure_id)


@app.get("/api/v1/analytics/enclosures/{enclosure_id}/water-prediction", tags=["Business Logic"])
def get_water_depletion_prediction(enclosure_id: int, db: Session = Depends(get_db)):
    """Прогноз вичерпання рівня води методом лінійної регресії."""
    return business_logic.predict_water_depletion(db, enclosure_id)


@app.get("/api/v1/analytics/keepers/{keeper_id}/kpi", tags=["Business Logic"])
def get_keeper_kpi(keeper_id: int, db: Session = Depends(get_db)):
    """Оцінка ефективності (KPI) роботи доглядача."""
    return business_logic.calculate_keeper_kpi(db, keeper_id)


# --- Адміністрування системи ---

@app.patch("/api/v1/admin/users/{user_id}", response_model=schemas.UserResponse, tags=["Administration"])
def admin_update_user(
    user_id: int,
    admin_id: int,
    payload: schemas.UserAdminUpdate,
    db: Session = Depends(get_db)
):
    """Зміна ролі або блокування/розблокування користувача (тільки для Admin)."""
    admin_service.verify_admin(db, admin_id)
    return admin_service.update_user_account(db, user_id, role=payload.role, is_active=payload.is_active)


@app.post("/api/v1/admin/backup", tags=["Administration"])
def admin_create_backup(admin_id: int, db: Session = Depends(get_db)):
    """Створення резервної копії даних системи у форматі JSON."""
    admin_service.verify_admin(db, admin_id)
    return admin_service.create_system_backup(db)


@app.get("/api/v1/admin/settings/export", tags=["Administration"])
def admin_export_settings(admin_id: int, db: Session = Depends(get_db)):
    """Експорт порогових налаштувань мікроклімату вольєрів."""
    admin_service.verify_admin(db, admin_id)
    return admin_service.export_enclosure_settings(db)


@app.post("/api/v1/admin/settings/import", tags=["Administration"])
def admin_import_settings(
    admin_id: int,
    payload: schemas.EnclosureSettingsImport,
    db: Session = Depends(get_db)
):
    """Імпорт порогових налаштувань мікроклімату вольєрів."""
    admin_service.verify_admin(db, admin_id)
    return admin_service.import_enclosure_settings(db, payload.enclosures)


@app.get("/api/v1/admin/status", tags=["Administration"])
def admin_system_status(admin_id: int, db: Session = Depends(get_db)):
    """Моніторинг загального стану серверної частини та бази даних."""
    admin_service.verify_admin(db, admin_id)
    return admin_service.get_system_status(db)