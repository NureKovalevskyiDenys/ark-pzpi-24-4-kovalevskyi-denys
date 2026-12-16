import math
from typing import Dict, Any, List
from fastapi import HTTPException
from sqlalchemy.orm import Session

import models


def _mean(values: List[float]) -> float:
    """Обчислення середнього арифметичного."""
    return sum(values) / len(values) if values else 0.0


def _std_dev(values: List[float]) -> float:
    """Обчислення вибіркового стандартного відхилення."""
    n = len(values)
    if n < 2:
        return 0.0
    avg = _mean(values)
    variance = sum((x - avg) ** 2 for x in values) / (n - 1)
    return math.sqrt(variance)


def analyze_enclosure_microclimate(db: Session, enclosure_id: int) -> Dict[str, Any]:
    """
    Комплексний аналіз мікроклімату вольєра:
    середні показники, стандартне відхилення, відсоток норми та індекс ризику (0-100).
    """
    enclosure = db.query(models.Enclosure).filter(models.Enclosure.enclosure_id == enclosure_id).first()
    if not enclosure:
        raise HTTPException(status_code=404, detail="Вольєр не знайдено.")

    device_ids = [d.device_id for d in enclosure.devices]
    if not device_ids:
        raise HTTPException(status_code=404, detail="До вольєра не прив'язано жодного IoT-пристрою.")

    logs = (
        db.query(models.TelemetryLog)
        .filter(models.TelemetryLog.device_id.in_(device_ids))
        .all()
    )
    if not logs:
        raise HTTPException(status_code=404, detail="Для цього вольєра ще немає телеметрії.")

    temps = [float(l.temperature) for l in logs if l.temperature is not None]
    humidities = [float(l.humidity) for l in logs if l.humidity is not None]

    # Підрахунок відхилень від порогових норм
    temp_violations = 0
    for t in temps:
        if (enclosure.min_temp is not None and t < float(enclosure.min_temp)) or \
           (enclosure.max_temp is not None and t > float(enclosure.max_temp)):
            temp_violations += 1

    hum_violations = 0
    for h in humidities:
        if (enclosure.min_humidity is not None and h < float(enclosure.min_humidity)) or \
           (enclosure.max_humidity is not None and h > float(enclosure.max_humidity)):
            hum_violations += 1

    door_open_events = sum(1 for l in logs if l.door_is_open)

    active_alerts_count = (
        db.query(models.Alert)
        .filter(models.Alert.enclosure_id == enclosure_id, models.Alert.is_resolved == False)
        .count()
    )

    temp_violation_ratio = (temp_violations / len(temps)) if temps else 0.0
    hum_violation_ratio = (hum_violations / len(humidities)) if humidities else 0.0
    door_ratio = door_open_events / len(logs)

    # Інтегральний індекс ризику (0..100)
    risk_index = min(
        100.0,
        round(
            temp_violation_ratio * 45.0
            + hum_violation_ratio * 25.0
            + door_ratio * 20.0
            + min(active_alerts_count * 5.0, 10.0),
            2
        )
    )

    compliance_rate = round((1.0 - (temp_violation_ratio + hum_violation_ratio) / 2.0) * 100.0, 2)

    if risk_index >= 60:
        status_label = "Critical"
    elif risk_index >= 25:
        status_label = "Warning"
    else:
        status_label = "Optimal"

    return {
        "enclosure_id": enclosure.enclosure_id,
        "enclosure_name": enclosure.name,
        "samples_count": len(logs),
        "avg_temperature": round(_mean(temps), 2),
        "temp_std_dev": round(_std_dev(temps), 2),
        "avg_humidity": round(_mean(humidities), 2),
        "compliance_rate_percent": compliance_rate,
        "door_open_events": door_open_events,
        "active_alerts": active_alerts_count,
        "risk_index": risk_index,
        "status": status_label
    }


def predict_water_depletion(db: Session, enclosure_id: int) -> Dict[str, Any]:
    """
    Прогнозування вичерпання рівня води методом найменших квадратів (лінійна регресія).
    """
    enclosure = db.query(models.Enclosure).filter(models.Enclosure.enclosure_id == enclosure_id).first()
    if not enclosure:
        raise HTTPException(status_code=404, detail="Вольєр не знайдено.")

    device_ids = [d.device_id for d in enclosure.devices]
    logs = (
        db.query(models.TelemetryLog)
        .filter(
            models.TelemetryLog.device_id.in_(device_ids),
            models.TelemetryLog.water_level.isnot(None)
        )
        .order_by(models.TelemetryLog.recorded_at.asc())
        .all()
    )

    if len(logs) < 2:
        raise HTTPException(
            status_code=400,
            detail="Недостатньо даних для прогнозу (потрібно щонайменше 2 виміри рівня води)."
        )

    t0 = logs[0].recorded_at
    times_hours = [(l.recorded_at - t0).total_seconds() / 3600.0 for l in logs]
    levels = [float(l.water_level) for l in logs]

    # Метод найменших квадратів: y = k * x + b
    x_mean = _mean(times_hours)
    y_mean = _mean(levels)
    numerator = sum((x - x_mean) * (y - y_mean) for x, y in zip(times_hours, levels))
    denominator = sum((x - x_mean) ** 2 for x in times_hours)

    slope_per_hour = (numerator / denominator) if denominator != 0 else 0.0
    current_level = levels[-1]
    min_threshold = float(enclosure.min_water_level) if enclosure.min_water_level is not None else 10.0

    if slope_per_hour < -1e-6:
        if current_level <= min_threshold:
            hours_to_threshold = 0.0
        else:
            hours_to_threshold = round((min_threshold - current_level) / slope_per_hour, 2)
        trend = "Decreasing"
    elif slope_per_hour > 1e-6:
        hours_to_threshold = None
        trend = "Refilling"
    else:
        hours_to_threshold = None
        trend = "Stable"

    return {
        "enclosure_id": enclosure.enclosure_id,
        "enclosure_name": enclosure.name,
        "current_water_level": round(current_level, 2),
        "min_water_threshold": round(min_threshold, 2),
        "change_rate_per_hour": round(slope_per_hour, 4),
        "trend": trend,
        "estimated_hours_to_threshold": hours_to_threshold
    }


def calculate_keeper_kpi(db: Session, keeper_id: int) -> Dict[str, Any]:
    """
    Розрахунок показників ефективності (KPI) доглядача на основі виконаних завдань.
    """
    keeper = db.query(models.User).filter(models.User.user_id == keeper_id).first()
    if not keeper:
        raise HTTPException(status_code=404, detail="Користувача не знайдено.")

    tasks = db.query(models.CareTask).filter(models.CareTask.assigned_to == keeper_id).all()
    total_tasks = len(tasks)
    if total_tasks == 0:
        return {
            "keeper_id": keeper.user_id,
            "full_name": keeper.full_name,
            "total_tasks": 0,
            "completed_tasks": 0,
            "completion_rate_percent": 0.0,
            "avg_delay_minutes": 0.0,
            "kpi_score": 0.0
        }

    completed_tasks = [t for t in tasks if t.status == "Completed"]
    executions = (
        db.query(models.TaskExecution)
        .filter(models.TaskExecution.keeper_id == keeper_id)
        .all()
    )
    exec_by_task = {e.task_id: e for e in executions}

    delays_minutes = []
    for t in completed_tasks:
        ex = exec_by_task.get(t.task_id)
        if ex and ex.completed_at and t.scheduled_at:
            delay = (ex.completed_at - t.scheduled_at).total_seconds() / 60.0
            delays_minutes.append(max(0.0, delay))

    completion_rate = (len(completed_tasks) / total_tasks) * 100.0
    avg_delay = _mean(delays_minutes)

    # Штраф за запізнення: -0.5 бала за кожну хвилину середнього запізнення (макс. -30)
    delay_penalty = min(30.0, avg_delay * 0.5)
    kpi_score = max(0.0, round(completion_rate - delay_penalty, 2))

    return {
        "keeper_id": keeper.user_id,
        "full_name": keeper.full_name,
        "total_tasks": total_tasks,
        "completed_tasks": len(completed_tasks),
        "completion_rate_percent": round(completion_rate, 2),
        "avg_delay_minutes": round(avg_delay, 2),
        "kpi_score": kpi_score
    }