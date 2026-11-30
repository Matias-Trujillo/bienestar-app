"""Pruebas de seguridad de parámetros y restablecimiento integral Día 1 (7 cuentas oficiales de Peralillo)."""
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.beneficios import get_parametros
from app.core.security import get_password_hash
from app.db.init_db import SEED_USERS
from app.models import (
    AuditLog,
    BonoCatalogo,
    OfertaLaboral,
    ParametroSistema,
    PermisoRolAdmin,
    SolicitudBeneficio,
    User,
    UserRole,
)
from app.services.admin_service import AdminService


@pytest.mark.asyncio
async def test_get_parametros_oculta_claves_smtp_y_seguridad(db_session: AsyncSession):
    """El endpoint de parámetros de beneficios nunca debe filtrar credenciales SMTP ni bloqueos SEC_USR_*."""
    socio = User(
        rut="15.489.123-4",
        email="cvalenzuela@mperalillo.cl",
        nombre_completo="Carlos Valenzuela",
        hashed_password=get_password_hash("Socio#2026"),
        rol=UserRole.SOCIO,
        is_active=True,
    )
    db_session.add_all(
        [
            socio,
            ParametroSistema(clave="SUELDO_BASE_GRADO_15", valor="750000", descripcion="Grado 15"),
            ParametroSistema(clave="SMTP_PASSWORD", valor="secreto-super-confidencial", descripcion="SMTP"),
            ParametroSistema(clave="SMTP_USER", valor="bienestar@mperalillo.cl", descripcion="SMTP"),
            ParametroSistema(clave="SEC_USR_1", valor='{"i": 3, "b": true}', descripcion="Bloqueo"),
        ]
    )
    await db_session.commit()

    respuesta = await get_parametros(_=socio, db=db_session)
    claves = {p["clave"] for p in respuesta["parametros"]}

    assert "SUELDO_BASE_GRADO_15" in claves
    assert "SMTP_PASSWORD" not in claves
    assert "SMTP_USER" not in claves
    assert "SEC_USR_1" not in claves


@pytest.mark.asyncio
async def test_reset_ambiente_pruebas_deja_exactamente_7_cuentas_y_conserva_catalogos(
    db_session: AsyncSession,
):
    """El reinicio Día 1 limpia tablas transaccionales, deja exactamente las 7 cuentas de Peralillo y preserva SMTP/catálogos."""
    superadmin = User(
        rut="11.111.111-1",
        email="superadmin@mperalillo.cl",
        nombre_completo="Super Administrador",
        hashed_password=get_password_hash("Super#2026"),
        rol=UserRole.SUPERUSUARIO,
        is_superuser=True,
        is_active=True,
    )
    usuario_extra = User(
        rut="19.188.436-1",
        email="usuario.extra@gmail.com",
        nombre_completo="Usuario Temporal Extra",
        hashed_password=get_password_hash("Temp#2026"),
        rol=UserRole.SOCIO,
        is_active=True,
    )
    db_session.add_all(
        [
            superadmin,
            usuario_extra,
            ParametroSistema(clave="SMTP_HOST", valor="smtp.gmail.com", descripcion="Host SMTP"),
            ParametroSistema(clave="SEC_USR_99", valor='{"i": 5, "b": true}', descripcion="Temporal"),
            BonoCatalogo(
                codigo="nacimiento",
                nombre="Bono de Nacimiento",
                porcentaje=20.0,
                categoria="Evento",
                requisitos="Carencia 6 meses",
                documentacion_requerida="Certificado",
                regla_asignacion="Postulación",
                activo=True,
            ),
            PermisoRolAdmin(rol=UserRole.ADMIN, puede_acceder_admin=True),
        ]
    )
    await db_session.flush()

    db_session.add_all(
        [
            SolicitudBeneficio(
                socio_id=usuario_extra.id,
                tipo_bono="nacimiento",
                titulo_bono="Bono de Nacimiento",
                porcentaje_base=20.0,
                sueldo_base_referencia=750000,
                monto_calculado=150000,
                estado="PENDIENTE",
                documento_tipo="Certificado",
            ),
            OfertaLaboral(
                codigo="OF-2026-0001",
                titulo="Cargo Prueba",
                unidad="DIDECO",
                descripcion="Oferta temporal de prueba",
                requisitos="Título",
                activa=True,
                publicado_por_id=superadmin.id,
            ),
        ]
    )
    await db_session.commit()

    service = AdminService()
    res = await service.reset_ambiente_pruebas(db_session, superadmin)

    assert len(SEED_USERS) == 7
    assert res["cuentas_activas"] == 7

    usuarios_finales = (await db_session.scalars(select(User))).all()
    assert len(usuarios_finales) == 7
    emails_finales = {u.email for u in usuarios_finales}
    assert "usuario.extra@gmail.com" not in emails_finales
    assert "superadmin@mperalillo.cl" in emails_finales
    assert "cvalenzuela@mperalillo.cl" in emails_finales

    # Tablas transaccionales vacías
    assert (await db_session.scalar(select(func.count(SolicitudBeneficio.id)))) == 0
    assert (await db_session.scalar(select(func.count(OfertaLaboral.id)))) == 0

    # Bitácora solo con el registro del reset
    assert (await db_session.scalar(select(func.count(AuditLog.id)))) == 1

    # Catálogos y SMTP intactos; bloqueos SEC_USR_* eliminados
    smtp_param = await db_session.scalar(
        select(ParametroSistema).where(ParametroSistema.clave == "SMTP_HOST")
    )
    sec_param = await db_session.scalar(
        select(ParametroSistema).where(ParametroSistema.clave == "SEC_USR_99")
    )
    assert smtp_param is not None and smtp_param.valor == "smtp.gmail.com"
    assert sec_param is None
    assert (await db_session.scalar(select(func.count(BonoCatalogo.id)))) == 1

    # Permisos de Administración restablecidos: solo SUPERUSUARIO habilitado
    perm_admin = await db_session.scalar(
        select(PermisoRolAdmin).where(PermisoRolAdmin.rol == UserRole.ADMIN)
    )
    perm_super = await db_session.scalar(
        select(PermisoRolAdmin).where(PermisoRolAdmin.rol == UserRole.SUPERUSUARIO)
    )
    assert perm_admin is not None and perm_admin.puede_acceder_admin is False
    assert perm_super is not None and perm_super.puede_acceder_admin is True
