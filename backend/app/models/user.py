"""Modelo ORM de usuarios del sistema."""
from datetime import datetime
import enum
from typing import Optional

from sqlalchemy import Boolean, DateTime, Enum, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class UserRole(str, enum.Enum):
    SUPERUSUARIO = "superusuario"
    PRESIDENTE = "presidente"
    SECRETARIO = "secretario"
    TESORERO = "tesorero"
    ADMIN = "admin"
    AUDITOR = "auditor"
    SOCIO = "socio"


ROLE_LABELS = {
    UserRole.SUPERUSUARIO: "Superusuario",
    UserRole.PRESIDENTE: "Presidente(a)",
    UserRole.SECRETARIO: "Secretario(a)",
    UserRole.TESORERO: "Tesorero(a)",
    UserRole.ADMIN: "Administrador / Directiva",
    UserRole.AUDITOR: "Revisor de Cuentas / Auditor",
    UserRole.SOCIO: "Socio Activo",
}


class User(Base, TimestampMixin):
    __tablename__ = "usuarios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rut: Mapped[str] = mapped_column(String(15), unique=True, index=True)
    email: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    nombre_completo: Mapped[str] = mapped_column(String(120))
    hashed_password: Mapped[str] = mapped_column(String(255))
    rol: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role", values_callable=lambda e: [m.value for m in e])
    )
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Datos de perfil usados por el dashboard (Tope anual salud: $150.000 por año calendario)
    departamento: Mapped[str] = mapped_column(String(120), default="")
    antiguedad: Mapped[str] = mapped_column(String(60), default="")
    estado_previsional: Mapped[str] = mapped_column(String(20), default="Al día")
    saldo_salud_disponible: Mapped[int] = mapped_column(Integer, default=150000)
    saldo_salud_total_anual: Mapped[int] = mapped_column(Integer, default=150000)
    cargas_registradas: Mapped[int] = mapped_column(Integer, default=0)
    meses_antiguedad: Mapped[int] = mapped_column(Integer, default=12)
    sueldo_base_clp: Mapped[int] = mapped_column(Integer, default=750000, server_default="750000")
    grado: Mapped[str] = mapped_column(String(40), default="Grado 15", server_default="Grado 15")
    banco_nombre: Mapped[str] = mapped_column(String(80), default="", server_default="")
    numero_cuenta_bancaria: Mapped[str] = mapped_column(String(60), default="", server_default="")

    # [ESTUDIANTE INFORMÁTICA] Atributos de seguridad de acceso normalizados en 3FN directamente en la entidad usuarios
    intentos_fallidos: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    password_bloqueada: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    debe_cambiar_password: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    ultimo_cambio_password: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # [ESTUDIANTE INFORMÁTICA] Trazabilidad de inicio de sesión para calcular novedades desde la última actividad
    ultimo_acceso: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    acceso_anterior: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
