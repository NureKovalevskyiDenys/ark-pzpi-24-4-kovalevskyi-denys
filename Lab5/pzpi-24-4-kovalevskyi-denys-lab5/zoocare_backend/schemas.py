from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, ConfigDict


class UserCreate(BaseModel):
    email: str
    password: str
    full_name: str
    role: str = "Keeper"  # 'Admin' або 'Keeper'


class UserResponse(BaseModel):
    user_id: int
    email: str
    full_name: str
    role: str
    is_active: bool
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class AnimalGroupCreate(BaseModel):
    name: str
    species: str
    care_instructions: Optional[str] = None


class AnimalGroupResponse(AnimalGroupCreate):
    group_id: int
    model_config = ConfigDict(from_attributes=True)


class EnclosureCreate(BaseModel):
    group_id: int
    name: str
    zone: str
    qr_code_token: str
    ble_mac_address: Optional[str] = None
    min_temp: Optional[float] = None
    max_temp: Optional[float] = None
    min_humidity: Optional[float] = None
    max_humidity: Optional[float] = None
    min_water_level: Optional[float] = None


class EnclosureResponse(EnclosureCreate):
    enclosure_id: int
    model_config = ConfigDict(from_attributes=True)


class IoTDeviceCreate(BaseModel):
    enclosure_id: int
    serial_number: str
    api_key: str


class IoTDeviceResponse(BaseModel):
    device_id: int
    enclosure_id: int
    serial_number: str
    status: str
    last_seen_at: Optional[datetime] = None
    model_config = ConfigDict(from_attributes=True)


class TelemetryCreate(BaseModel):
    device_id: int
    temperature: Optional[float] = None
    humidity: Optional[float] = None
    light_level: Optional[float] = None
    water_level: Optional[float] = None
    door_is_open: bool = False
    recorded_at: datetime


class TelemetryResponse(TelemetryCreate):
    log_id: int
    received_at: datetime
    model_config = ConfigDict(from_attributes=True)


class AlertResponse(BaseModel):
    alert_id: int
    enclosure_id: int
    device_id: int
    alert_type: str
    message: str
    severity: str
    is_resolved: bool
    created_at: datetime
    resolved_at: Optional[datetime] = None
    model_config = ConfigDict(from_attributes=True)


class RouteCreate(BaseModel):
    created_by: int
    name: str
    description: Optional[str] = None


class RouteResponse(RouteCreate):
    route_id: int
    model_config = ConfigDict(from_attributes=True)


class CareTaskCreate(BaseModel):
    route_id: int
    enclosure_id: int
    assigned_to: int
    title: str
    checklist_json: Optional[str] = None
    scheduled_at: datetime


class CareTaskResponse(CareTaskCreate):
    task_id: int
    status: str
    model_config = ConfigDict(from_attributes=True)


class TaskExecutionCreate(BaseModel):
    keeper_id: int
    verification_method: str  # 'QR' або 'BLE'
    completed_checklist_json: Optional[str] = None
    photo_url: Optional[str] = None
    notes: Optional[str] = None
    completed_at: datetime


class TaskExecutionResponse(TaskExecutionCreate):
    execution_id: int
    task_id: int
    synced_at: datetime
    model_config = ConfigDict(from_attributes=True)

class UserAdminUpdate(BaseModel):
    role: Optional[str] = None
    is_active: Optional[bool] = None


class EnclosureSettingItem(BaseModel):
    qr_code_token: str
    min_temp: Optional[float] = None
    max_temp: Optional[float] = None
    min_humidity: Optional[float] = None
    max_humidity: Optional[float] = None
    min_water_level: Optional[float] = None


class EnclosureSettingsImport(BaseModel):
    enclosures: List[EnclosureSettingItem]