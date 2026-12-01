"""Servicio dedicado de respaldo documental para Beneficios Sociales (SRP + Seguridad + Auditoría).

[ESTUDIANTE INFORMÁTICA] Separa el almacenamiento físico, validación de formatos/peso,
control de permisos (titular vs. directiva), persistencia en PostgreSQL (`solicitudes_beneficio`)
y registro en bitácora forense (`audit_logs`) fuera del controlador HTTP `endpoints/beneficios.py`.
"""
import mimetypes
import uuid
from pathlib import Path
from typing import Tuple

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import SolicitudBeneficio, User, UserRole
from app.services.audit_service import registrar_auditoria

UPLOAD_BENEFICIOS_DIR = Path(__file__).resolve().parents[2] / "uploads" / "beneficios"
UPLOAD_BENEFICIOS_DIR.mkdir(parents=True, exist_ok=True)

EXTENSIONES_PERMITIDAS = {".pdf", ".jpg", ".jpeg", ".png", ".webp"}
MAX_DOCUMENTO_BYTES = 10 * 1024 * 1024  # 10 MB

ROLES_CARGA_DOCUMENTO = {
    UserRole.ADMIN,
    UserRole.PRESIDENTE,
    UserRole.SECRETARIO,
    UserRole.TESORERO,
    UserRole.SUPERUSUARIO,
}

ROLES_LECTURA_DOCUMENTO = ROLES_CARGA_DOCUMENTO | {UserRole.AUDITOR}


class BeneficioDocumentoService:
    """Gestiona la subida y consulta segura de documentos de respaldo de SolicitudBeneficio."""

    @staticmethod
    def _directorio_base(upload_dir: Path | None = None) -> Path:
        base = upload_dir or UPLOAD_BENEFICIOS_DIR
        base.mkdir(parents=True, exist_ok=True)
        return base

    @classmethod
    async def subir_documento(
        cls,
        db: AsyncSession,
        solicitud_id: int,
        archivo: UploadFile,
        user: User,
        upload_dir: Path | None = None,
    ) -> SolicitudBeneficio:
        """Valida permisos, extensión y peso; guarda el archivo y actualiza BD + bitácora."""
        solicitud = await db.scalar(
            select(SolicitudBeneficio)
            .options(selectinload(SolicitudBeneficio.socio))
            .where(SolicitudBeneficio.id == solicitud_id)
        )
        if not solicitud:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Solicitud de beneficio no encontrada.",
            )

        es_dueno = solicitud.socio_id == user.id
        es_gestor = bool(user.is_superuser or user.rol in ROLES_CARGA_DOCUMENTO)
        if not es_dueno and not es_gestor:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No tiene permisos para adjuntar documentos a esta solicitud de beneficio.",
            )

        nombre_original = Path(archivo.filename or "documento.pdf").name
        extension = Path(nombre_original).suffix.lower()
        if extension not in EXTENSIONES_PERMITIDAS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Formato no soportado. Adjunte un archivo PDF, JPG, PNG o WebP.",
            )

        contenido = await archivo.read()
        if len(contenido) == 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="El archivo adjunto se encuentra vacío.",
            )
        if len(contenido) > MAX_DOCUMENTO_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="El archivo supera el tamaño máximo permitido de 10 MB.",
            )

        base_dir = cls._directorio_base(upload_dir)
        for archivo_previo in base_dir.glob(f"{solicitud.id}_*"):
            try:
                archivo_previo.unlink(missing_ok=True)
            except OSError:
                pass

        archivo_id = f"{solicitud.id}_{uuid.uuid4().hex[:8]}{extension}"
        destino = base_dir / archivo_id
        destino.write_bytes(contenido)

        solicitud.documento_nombre = nombre_original[:255]
        solicitud.documento_url = f"/api/v1/beneficios/solicitudes/{solicitud.id}/documento"

        await registrar_auditoria(
            db=db,
            usuario=user,
            modulo="BENEFICIOS",
            accion="ADJUNTAR_DOCUMENTO_BENEFICIO",
            recurso_tipo="SolicitudBeneficio",
            recurso_id=f"BEN-{solicitud.id:04d}",
            detalles=(
                f"Documento de respaldo '{solicitud.documento_nombre}' ({len(contenido)} bytes) "
                f"adjuntado a la solicitud de {solicitud.titulo_bono}."
            ),
        )
        await db.commit()
        await db.refresh(solicitud)
        return solicitud

    @classmethod
    async def obtener_archivo_documento(
        cls,
        db: AsyncSession,
        solicitud_id: int,
        user: User,
        upload_dir: Path | None = None,
    ) -> Tuple[Path, str, str]:
        """Verifica permisos y retorna `(ruta_fisica, media_type, nombre_descarga)`."""
        solicitud = await db.get(SolicitudBeneficio, solicitud_id)
        if not solicitud:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Solicitud de beneficio no encontrada.",
            )

        es_dueno = solicitud.socio_id == user.id
        es_directiva = bool(user.is_superuser or user.rol in ROLES_LECTURA_DOCUMENTO)
        if not es_dueno and not es_directiva:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No tiene permisos para ver el documento de esta solicitud.",
            )

        base_dir = cls._directorio_base(upload_dir)
        coincidencias = sorted(base_dir.glob(f"{solicitud.id}_*"))
        if not coincidencias:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No existe un archivo físico adjunto para esta solicitud.",
            )

        ruta = coincidencias[-1]
        nombre_descarga = Path(solicitud.documento_nombre or ruta.name).name
        media_type, _ = mimetypes.guess_type(str(ruta))
        return ruta, media_type or "application/octet-stream", nombre_descarga
