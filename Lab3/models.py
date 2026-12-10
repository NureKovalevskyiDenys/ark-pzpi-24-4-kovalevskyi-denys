from datetime import datetime, timezone
from sqlalchemy import (
    Column, Integer, BigInteger, String, Boolean,
    DateTime, DECIMAL, ForeignKey, Text
)
from sqlalchemy.orm import relationship
from database import Base


def utc_now():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "Users"

    user_id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    full_name = Column(String(150), nullable=False)
    role = Column(String(20), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utc_now, nullable=False)


class AnimalGroup(Base):
    __tablename__ = "AnimalGroups"

    group_id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    species = Column(String(100), nullable=False)
    care_instructions = Column(Text, nullable=True)

    enclosures = relationship("Enclosure", back_populates="animal_group")


class Enclosure(Base):
    __tablename__ = "Enclosures"

    enclosure_id = Column(Integer, primary_key=True, index=True)
    group_id = Column(Integer, ForeignKey("AnimalGroups.group_id"), nullable=False)
    name = Column(String(100), nullable=False)
    zone = Column(String(50), nullable=False)
    qr_code_token = Column(String(100), unique=True, nullable=False)
    ble_mac_address = Column(String(50), nullable=True)
    min_temp = Column(DECIMAL(5, 2), nullable=True)
    max_temp = Column(DECIMAL(5, 2), nullable=True)
    min_humidity = Column(DECIMAL(5, 2), nullable=True)
    max_humidity = Column(DECIMAL(5, 2), nullable=True)
    min_water_level = Column(DECIMAL(5, 2), nullable=True)

    animal_group = relationship("AnimalGroup", back_populates="enclosures")
    devices = relationship("IoTDevice", back_populates="enclosure")


class IoTDevice(Base):
    __tablename__ = "IoTDevices"

    device_id = Column(Integer, primary_key=True, index=True)
    enclosure_id = Column(Integer, ForeignKey("Enclosures.enclosure_id"), nullable=False)
    serial_number = Column(String(100), unique=True, nullable=False)
    api_key_hash = Column(String(255), nullable=False)
    status = Column(String(20), default="Offline", nullable=False)
    last_seen_at = Column(DateTime, nullable=True)

    enclosure = relationship("Enclosure", back_populates="devices")


class TelemetryLog(Base):
    __tablename__ = "TelemetryLogs"

    log_id = Column(BigInteger, primary_key=True, index=True)
    device_id = Column(Integer, ForeignKey("IoTDevices.device_id"), nullable=False)
    temperature = Column(DECIMAL(5, 2), nullable=True)
    humidity = Column(DECIMAL(5, 2), nullable=True)
    light_level = Column(DECIMAL(7, 2), nullable=True)
    water_level = Column(DECIMAL(5, 2), nullable=True)
    door_is_open = Column(Boolean, default=False, nullable=False)
    recorded_at = Column(DateTime, nullable=False)
    received_at = Column(DateTime, default=utc_now, nullable=False)


class Alert(Base):
    __tablename__ = "Alerts"

    alert_id = Column(BigInteger, primary_key=True, index=True)
    enclosure_id = Column(Integer, ForeignKey("Enclosures.enclosure_id"), nullable=False)
    device_id = Column(Integer, ForeignKey("IoTDevices.device_id"), nullable=False)
    alert_type = Column(String(50), nullable=False)
    message = Column(String(500), nullable=False)
    severity = Column(String(20), nullable=False)
    is_resolved = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=utc_now, nullable=False)
    resolved_at = Column(DateTime, nullable=True)


class Route(Base):
    __tablename__ = "Routes"

    route_id = Column(Integer, primary_key=True, index=True)
    created_by = Column(Integer, ForeignKey("Users.user_id"), nullable=False)
    name = Column(String(100), nullable=False)
    description = Column(String(500), nullable=True)


class CareTask(Base):
    __tablename__ = "CareTasks"

    task_id = Column(Integer, primary_key=True, index=True)
    route_id = Column(Integer, ForeignKey("Routes.route_id"), nullable=False)
    enclosure_id = Column(Integer, ForeignKey("Enclosures.enclosure_id"), nullable=False)
    assigned_to = Column(Integer, ForeignKey("Users.user_id"), nullable=False)
    title = Column(String(150), nullable=False)
    checklist_json = Column(Text, nullable=True)
    scheduled_at = Column(DateTime, nullable=False)
    status = Column(String(20), default="Pending", nullable=False)


class TaskExecution(Base):
    __tablename__ = "TaskExecutions"

    execution_id = Column(Integer, primary_key=True, index=True)
    task_id = Column(Integer, ForeignKey("CareTasks.task_id"), unique=True, nullable=False)
    keeper_id = Column(Integer, ForeignKey("Users.user_id"), nullable=False)
    verification_method = Column(String(20), nullable=False)
    completed_checklist_json = Column(Text, nullable=True)
    photo_url = Column(String(500), nullable=True)
    notes = Column(String(500), nullable=True)
    completed_at = Column(DateTime, nullable=False)
    synced_at = Column(DateTime, default=utc_now, nullable=False)