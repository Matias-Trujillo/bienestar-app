"""Pruebas unitarias de subida y descarga segura de documentos de respaldo en Beneficios Sociales."""
import io
from pathlib import Path

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_password_hash
from app.models import AuditLog, SolicitudBeneficio, User, UserRole
from app.services.beneficio_documento_service import BeneficioDocumentoService


def _crear_upload(nombre: str, contenido: bytes) -> UploadFile:
    return UploadFile(filename=nombre, file=io.BytesIO(contenido))


@pytest.mark.asyncio
async def test_socio_sube_y_descarga_documento_beneficio_con_auditoria(
    db_session: AsyncSession,
    socio_habilitado: User,
    tmp_path: Path,
) -> None:
    """El titular puede subir un PDF válido, persiste en solicitudes_beneficio, audita y permite descarga."""
    sol = SolicitudBeneficio(
        socio_id=socio_habilitado.id,
        tipo_bono="escolaridad",
        titulo_bono="Bono de Escolaridad",
        porcentaje_base=8.0,
        sueldo_base_referencia=750000,
        monto_calculado=60000,
        estado="PENDIENTE",
        documento_tipo="Certificado de Alumno Regular",
    )
    db_session.add(sol)
    await db_session.commit()
    await db_session.refresh(sol)

    pdf_bytes = b"%PDF-1.4\n%Demo certificado escolaridad Peralillo\n%%EOF"
    updated = await BeneficioDocumentoService.subir_documento(
        db=db_session,
        solicitud_id=sol.id,
        archivo=_crear_upload("Certificado_Alumno_2026.pdf", pdf_bytes),
        user=socio_habilitado,
        upload_dir=tmp_path,
    )

    assert updated.documento_nombre == "Certificado_Alumno_2026.pdf"
    assert updated.documento_url == f"/api/v1/beneficios/solicitudes/{sol.id}/documento"

    # Verificar persistencia en AuditLog
    log = await db_session.scalar(
        select(AuditLog).where(
            AuditLog.accion == "ADJUNTAR_DOCUMENTO_BENEFICIO",
            AuditLog.recurso_id == f"BEN-{sol.id:04d}",
        )
    )
    assert log is not None
    assert "Certificado_Alumno_2026.pdf" in (log.detalles or "")

    # Verificar lectura/descarga segura del archivo físico
    ruta, media_type, nombre_desc = await BeneficioDocumentoService.obtener_archivo_documento(
        db=db_session,
        solicitud_id=sol.id,
        user=socio_habilitado,
        upload_dir=tmp_path,
    )
    assert ruta.exists()
    assert ruta.read_bytes() == pdf_bytes
    assert media_type == "application/pdf"
    assert nombre_desc == "Certificado_Alumno_2026.pdf"


@pytest.mark.asyncio
async def test_directiva_sube_documento_en_modo_asistido_y_tercero_bloqueado_403(
    db_session: AsyncSession,
    socio_habilitado: User,
    usuario_admin: User,
    tmp_path: Path,
) -> None:
    """Directiva puede adjuntar en nombre del socio; otro socio ajeno recibe HTTP 403 al subir o ver."""
    otro_socio = User(
        rut="18.111.222-3",
        email="otro.socio@mperalillo.cl",
        nombre_completo="Otro Funcionario",
        hashed_password=get_password_hash("Socio#2026"),
        rol=UserRole.SOCIO,
        is_active=True,
    )
    db_session.add(otro_socio)
    await db_session.flush()

    sol = SolicitudBeneficio(
        socio_id=socio_habilitado.id,
        tipo_bono="nacimiento",
        titulo_bono="Bono de Nacimiento",
        porcentaje_base=20.0,
        sueldo_base_referencia=750000,
        monto_calculado=150000,
        estado="PENDIENTE",
        documento_tipo="Certificado de Nacimiento",
    )
    db_session.add(sol)
    await db_session.commit()
    await db_session.refresh(sol)

    # Directiva (Ayuda al Socio) sube imagen PNG válida
    png_bytes = b"\x89PNG\r\n\x1a\nDEMO_CERTIFICADO"
    updated = await BeneficioDocumentoService.subir_documento(
        db=db_session,
        solicitud_id=sol.id,
        archivo=_crear_upload("nacimiento_hijo.png", png_bytes),
        user=usuario_admin,
        upload_dir=tmp_path,
    )
    assert updated.documento_nombre == "nacimiento_hijo.png"

    # Otro socio no puede subir ni descargar documento ajeno (HTTP 403)
    with pytest.raises(HTTPException) as exc_up:
        await BeneficioDocumentoService.subir_documento(
            db=db_session,
            solicitud_id=sol.id,
            archivo=_crear_upload("intruso.pdf", b"%PDF-1.4"),
            user=otro_socio,
            upload_dir=tmp_path,
        )
    assert exc_up.value.status_code == 403

    with pytest.raises(HTTPException) as exc_dl:
        await BeneficioDocumentoService.obtener_archivo_documento(
            db=db_session,
            solicitud_id=sol.id,
            user=otro_socio,
            upload_dir=tmp_path,
        )
    assert exc_dl.value.status_code == 403


@pytest.mark.asyncio
async def test_rechaza_extension_invalida_y_archivo_vacio_422(
    db_session: AsyncSession,
    socio_habilitado: User,
    tmp_path: Path,
) -> None:
    """Rechaza extensiones no permitidas (.exe) y archivos vacíos (0 bytes) con HTTP 422."""
    sol = SolicitudBeneficio(
        socio_id=socio_habilitado.id,
        tipo_bono="escolaridad",
        titulo_bono="Bono de Escolaridad",
        porcentaje_base=8.0,
        sueldo_base_referencia=750000,
        monto_calculado=60000,
        estado="PENDIENTE",
        documento_tipo="Certificado",
    )
    db_session.add(sol)
    await db_session.commit()
    await db_session.refresh(sol)

    with pytest.raises(HTTPException) as exc_ext:
        await BeneficioDocumentoService.subir_documento(
            db=db_session,
            solicitud_id=sol.id,
            archivo=_crear_upload("malware.exe", b"MZ"),
            user=socio_habilitado,
            upload_dir=tmp_path,
        )
    assert exc_ext.value.status_code == 422

    with pytest.raises(HTTPException) as exc_empty:
        await BeneficioDocumentoService.subir_documento(
            db=db_session,
            solicitud_id=sol.id,
            archivo=_crear_upload("vacio.pdf", b""),
            user=socio_habilitado,
            upload_dir=tmp_path,
        )
    assert exc_empty.value.status_code == 422
