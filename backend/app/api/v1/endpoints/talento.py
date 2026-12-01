"""Endpoints REST del Módulo Vecino y Nuevo Talento — Trabaja con Nosotros (Ley N° 21.015)."""
import base64
import json
import re
import unicodedata
from typing import List, Optional
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.db.session import get_db
from app.models.user import User, UserRole
from app.schemas.talento import (
    ALLOWED_CV_EXTENSIONS,
    CompetenciaOut,
    CvCheckIn,
    CvCheckOut,
    OfertaEstadoIn,
    OfertaLaboralIn,
    OfertaLaboralOut,
    PostulacionTalentoIn,
    PostulacionTalentoOut,
)
from app.services.talento_service import TalentoService

MAX_CV_BINARY_BYTES = 10 * 1024 * 1024  # 10 MB binarios exactos

router = APIRouter()


def _extraer_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "127.0.0.1"


def _construir_content_disposition(filename: str) -> str:
    """Construye Content-Disposition RFC 5987 seguro para nombres de archivo con tildes o símbolos."""
    limpio = (filename or "curriculum.pdf").replace("\r", "").replace("\n", "").strip()
    ascii_norm = unicodedata.normalize("NFKD", limpio).encode("ascii", "ignore").decode("ascii")
    ascii_safe = re.sub(r'[^A-Za-z0-9._ -]+', "_", ascii_norm).strip() or "curriculum.pdf"
    utf8_encoded = quote(limpio, safe="")
    return f'attachment; filename="{ascii_safe}"; filename*=UTF-8\'\'{utf8_encoded}'


@router.get(
    "/competencias",
    response_model=List[CompetenciaOut],
    summary="Catálogo público de competencias técnicas precargadas",
)
async def listar_competencias(db: AsyncSession = Depends(get_db)):
    return await TalentoService.listar_competencias(db)


@router.post(
    "/cv-check",
    response_model=CvCheckOut,
    summary="Verificar si un RUN ya tiene este mismo archivo CV (SHA-256) registrado para evitar re-subirlo",
)
async def verificar_cv_por_hash(
    payload: CvCheckIn,
    db: AsyncSession = Depends(get_db),
):
    return await TalentoService.verificar_cv_por_hash(db, payload)


@router.post(
    "/postulaciones",
    response_model=PostulacionTalentoOut,
    status_code=status.HTTP_201_CREATED,
    summary="Enviar postulación laboral (Trabaja con Nosotros) con CV y notificación en segundo plano",
)
async def crear_postulacion(
    payload: PostulacionTalentoIn,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    return await TalentoService.crear_postulacion(
        db,
        payload,
        ip_origen=_extraer_ip(request),
        background_tasks=background_tasks,
    )


@router.post(
    "/postulaciones/multipart",
    response_model=PostulacionTalentoOut,
    status_code=status.HTTP_201_CREATED,
    summary="Enviar postulación laboral con subida binaria multipart/form-data (33% menos tráfico)",
)
async def crear_postulacion_multipart(
    request: Request,
    background_tasks: BackgroundTasks,
    datos: str = Form(..., description="JSON con los antecedentes del postulante"),
    cv: Optional[UploadFile] = File(default=None, description="Archivo CV binario (PDF, DOC o DOCX, máx. 10 MB)"),
    db: AsyncSession = Depends(get_db),
):
    try:
        datos_dict = json.loads(datos)
        if not isinstance(datos_dict, dict):
            raise ValueError("Formato JSON inválido.")
    except Exception:
        raise HTTPException(status_code=422, detail="El bloque de datos de la postulación no es un JSON válido.")

    cv_bytes: Optional[bytes] = None
    if cv is not None and cv.filename:
        filename = cv.filename.strip()
        if not filename.lower().endswith(ALLOWED_CV_EXTENSIONS):
            raise HTTPException(
                status_code=422,
                detail="El currículum (CV) debe estar en formato PDF, DOC o DOCX.",
            )
        cv_bytes = await cv.read()
        if not cv_bytes:
            raise HTTPException(status_code=422, detail="El archivo CV seleccionado está vacío.")
        if len(cv_bytes) > MAX_CV_BINARY_BYTES:
            raise HTTPException(
                status_code=422,
                detail="El archivo CV excede el tamaño máximo permitido de 10 MB.",
            )
        content_type = (cv.content_type or "application/pdf").strip()
        datos_dict["cvFilename"] = filename
        datos_dict["cvContentType"] = content_type
        datos_dict["cvDataBase64"] = base64.b64encode(cv_bytes).decode("ascii")

    try:
        payload = PostulacionTalentoIn(**datos_dict)
    except ValidationError as exc:
        primer_error = exc.errors()[0].get("msg", "Datos de postulación inválidos.") if exc.errors() else "Datos inválidos."
        raise HTTPException(status_code=422, detail=primer_error.replace("Value error, ", ""))

    return await TalentoService.crear_postulacion(
        db,
        payload,
        ip_origen=_extraer_ip(request),
        background_tasks=background_tasks,
        cv_bytes_override=cv_bytes,
    )


@router.get(
    "/postulaciones",
    response_model=List[PostulacionTalentoOut],
    summary="Listar postulaciones recibidas en Trabaja con Nosotros (solo Directiva/Admin)",
)
async def listar_postulaciones(
    q: Optional[str] = Query(default=None),
    jornada: Optional[str] = Query(default=None),
    modalidad: Optional[str] = Query(default=None),
    solo_ley_21015: bool = Query(default=False),
    oferta_id: Optional[int] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.AUDITOR,
            UserRole.SUPERUSUARIO,
        )
    ),
):
    return await TalentoService.listar_postulaciones(
        db,
        q=q,
        jornada=jornada,
        modalidad=modalidad,
        solo_ley_21015=solo_ley_21015,
        oferta_id=oferta_id,
    )


@router.get(
    "/postulaciones/{folio}/cv",
    summary="Descargar CV adjunto de una postulación (solo Directiva/Admin)",
)
async def descargar_cv(
    folio: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.AUDITOR,
            UserRole.SUPERUSUARIO,
        )
    ),
):
    filename, content_type, data = await TalentoService.obtener_cv_descarga(db, folio)
    return Response(
        content=data,
        media_type=content_type,
        headers={
            "Content-Disposition": _construir_content_disposition(filename),
            "Content-Length": str(len(data)),
            "Cache-Control": "private, max-age=300",
            "Access-Control-Expose-Headers": "Content-Disposition, Content-Length",
        },
    )


@router.get(
    "/ofertas",
    response_model=List[OfertaLaboralOut],
    summary="Listar ofertas laborales disponibles (público para socios/vecinos)",
)
async def listar_ofertas(
    incluir_cerradas: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
):
    return await TalentoService.listar_ofertas(db, solo_activas=not incluir_cerradas)


@router.post(
    "/ofertas",
    response_model=OfertaLaboralOut,
    status_code=status.HTTP_201_CREATED,
    summary="Publicar nueva oferta laboral (RRHH / Administración / Directiva)",
)
async def crear_oferta(
    payload: OfertaLaboralIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.SUPERUSUARIO,
        )
    ),
):
    return await TalentoService.crear_oferta(db, payload, user, ip_origen=_extraer_ip(request))


@router.patch(
    "/ofertas/{oferta_id}/estado",
    response_model=OfertaLaboralOut,
    summary="Activar o cerrar una oferta laboral (RRHH / Administración)",
)
async def cambiar_estado_oferta(
    oferta_id: int,
    payload: OfertaEstadoIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.SUPERUSUARIO,
        )
    ),
):
    return await TalentoService.actualizar_estado_oferta(
        db, oferta_id, payload.activa, user, ip_origen=_extraer_ip(request)
    )


@router.delete(
    "/ofertas/{oferta_id}",
    summary="Eliminar una oferta laboral (RRHH / Administración)",
)
async def eliminar_oferta(
    oferta_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.SUPERUSUARIO,
        )
    ),
):
    return await TalentoService.eliminar_oferta(db, oferta_id, user, ip_origen=_extraer_ip(request))
