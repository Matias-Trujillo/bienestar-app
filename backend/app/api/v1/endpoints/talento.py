"""Endpoints REST del Módulo Vecino y Nuevo Talento — Trabaja con Nosotros (Ley N° 21.015)."""
import re
import unicodedata
from typing import List, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.db.session import get_db
from app.models.user import User, UserRole
from app.schemas.talento import (
    CompetenciaOut,
    OfertaEstadoIn,
    OfertaLaboralIn,
    OfertaLaboralOut,
    PostulacionTalentoIn,
    PostulacionTalentoOut,
)
from app.services.talento_service import TalentoService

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
    "/postulaciones",
    response_model=PostulacionTalentoOut,
    status_code=status.HTTP_201_CREATED,
    summary="Enviar postulación laboral (Trabaja con Nosotros) con CV y notificación a ambas partes",
)
async def crear_postulacion(
    payload: PostulacionTalentoIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    return await TalentoService.crear_postulacion(db, payload, ip_origen=_extraer_ip(request))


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
        headers={"Content-Disposition": _construir_content_disposition(filename)},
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
