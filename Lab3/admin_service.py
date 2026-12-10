import json
import os
from datetime import datetime, timezone
from typing import Dict, Any, Optional
from fastapi import HTTPException
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError

import models

BACKUP_DIR = "backups"


def verify_admin(db: Session, admin_id: int) -> models.User:
    """Перевірка, що операцію виконує активний адміністратор."""
    admin = db.query(models.User).filter(models.User.user_id == admin_id).first()
    if not admin or admin.role != "Admin" or not admin.is_active:
        raise HTTPException(
            status_code=403,
            detail="Доступ заборонено: потрібні права активного адміністратора."
        )
    return admin


def update_user_account(
    db: Session,
    user_id: int,
    role: Optional[str] = None,
    is_active: Optional[bool] = None
) -> models.User:
    """Зміна ролі або статусу активності (блокування/розблокування) користувача."""
    user = db.query(models.User).filter(models.User.user_id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Користувача не знайдено.")

    if role is not None:
        if role not in ("Admin", "Keeper"):
            raise HTTPException(status_code=400, detail="Роль має бути 'Admin' або 'Keeper'.")
        user.role = role

    if is_active is not None:
        user.is_active = is_active

    try:
        db.commit()
        db.refresh(user)
        return user
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Помилка оновлення користувача: {str(exc)}")


def create_system_backup(db: Session) -> Dict[str, Any]:
    """Створення резервної копії основних даних системи у форматі JSON."""
    os.makedirs(BACKUP_DIR, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"zoocare_backup_{timestamp}.json"
    filepath = os.path.join(BACKUP_DIR, filename)

    users = db.query(models.User).all()
    groups = db.query(models.AnimalGroup).all()
    enclosures = db.query(models.Enclosure).all()
    devices = db.query(models.IoTDevice).all()
    alerts = db.query(models.Alert).all()

    backup_data = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "users": [
            {
                "user_id": u.user_id,
                "email": u.email,
                "full_name": u.full_name,
                "role": u.role,
                "is_active": u.is_active
            }
            for u in users
        ],
        "animal_groups": [
            {
                "group_id": g.group_id,
                "name": g.name,
                "species": g.species,
                "care_instructions": g.care_instructions
            }
            for g in groups
        ],
        "enclosures": [
            {
                "enclosure_id": e.enclosure_id,
                "group_id": e.group_id,
                "name": e.name,
                "zone": e.zone,
                "qr_code_token": e.qr_code_token,
                "min_temp": float(e.min_temp) if e.min_temp is not None else None,
                "max_temp": float(e.max_temp) if e.max_temp is not None else None,
                "min_humidity": float(e.min_humidity) if e.min_humidity is not None else None,
                "max_humidity": float(e.max_humidity) if e.max_humidity is not None else None,
                "min_water_level": float(e.min_water_level) if e.min_water_level is not None else None
            }
            for e in enclosures
        ],
        "devices_count": len(devices),
        "alerts_count": len(alerts)
    }

    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(backup_data, f, ensure_ascii=False, indent=2)

    return {
        "backup_file": filename,
        "file_path": filepath,
        "created_at_utc": backup_data["created_at_utc"],
        "records": {
            "users": len(users),
            "animal_groups": len(groups),
            "enclosures": len(enclosures),
            "devices": len(devices),
            "alerts": len(alerts)
        }
    }


def export_enclosure_settings(db: Session) -> Dict[str, Any]:
    """Експорт порогових налаштувань мікроклімату вольєрів."""
    enclosures = db.query(models.Enclosure).all()
    return {
        "exported_at_utc": datetime.now(timezone.utc).isoformat(),
        "enclosures": [
            {
                "qr_code_token": e.qr_code_token,
                "name": e.name,
                "zone": e.zone,
                "min_temp": float(e.min_temp) if e.min_temp is not None else None,
                "max_temp": float(e.max_temp) if e.max_temp is not None else None,
                "min_humidity": float(e.min_humidity) if e.min_humidity is not None else None,
                "max_humidity": float(e.max_humidity) if e.max_humidity is not None else None,
                "min_water_level": float(e.min_water_level) if e.min_water_level is not None else None
            }
            for e in enclosures
        ]
    }


def import_enclosure_settings(db: Session, settings_list: list) -> Dict[str, Any]:
    """Імпорт та оновлення порогових налаштувань вольєрів за їхнім qr_code_token."""
    updated = 0
    not_found = []

    try:
        for item in settings_list:
            enclosure = (
                db.query(models.Enclosure)
                .filter(models.Enclosure.qr_code_token == item.qr_code_token)
                .first()
            )
            if not enclosure:
                not_found.append(item.qr_code_token)
                continue

            if item.min_temp is not None:
                enclosure.min_temp = item.min_temp
            if item.max_temp is not None:
                enclosure.max_temp = item.max_temp
            if item.min_humidity is not None:
                enclosure.min_humidity = item.min_humidity
            if item.max_humidity is not None:
                enclosure.max_humidity = item.max_humidity
            if item.min_water_level is not None:
                enclosure.min_water_level = item.min_water_level
            updated += 1

        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Помилка імпорту налаштувань: {str(exc)}")

    return {
        "updated_enclosures": updated,
        "not_found_tokens": not_found
    }


def get_system_status(db: Session) -> Dict[str, Any]:
    """Зведення стану серверної частини та бази даних для адміністратора."""
    return {
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "users_total": db.query(models.User).count(),
        "users_active": db.query(models.User).filter(models.User.is_active == True).count(),
        "enclosures_total": db.query(models.Enclosure).count(),
        "devices_online": db.query(models.IoTDevice).filter(models.IoTDevice.status == "Online").count(),
        "devices_offline": db.query(models.IoTDevice).filter(models.IoTDevice.status != "Online").count(),
        "telemetry_records": db.query(models.TelemetryLog).count(),
        "active_alerts": db.query(models.Alert).filter(models.Alert.is_resolved == False).count(),
        "tasks_pending": db.query(models.CareTask).filter(models.CareTask.status == "Pending").count(),
        "tasks_completed": db.query(models.CareTask).filter(models.CareTask.status == "Completed").count()
    }