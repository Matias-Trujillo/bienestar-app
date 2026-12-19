"""Controlador REST para Control Financiero, Presupuestos y Aporte Municipal en UTM (HU-08)."""
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile, status
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.db.session import get_db
from app.models import User, UserRole
from app.schemas.finanzas import (
    ActualizarSueldoDesdeAporteIn,
    AporteMunicipalUtmIn,
    AporteMunicipalUtmOut,
    BorradorConciliacionIn,
    CartolaBancoEstadoIn,
    CartolaConciliacionResultOut,
    ChequeEnTransitoOut,
    ConciliacionPlanillaDetalleOut,
    ConciliacionPlanillaIn,
    ConciliacionPlanillaOut,
    ConfirmarBorradorIn,
    HistorialAporteSocioOut,
    ImportarExcelPagosOut,
    NominaMasivaPendienteOut,
    Padron31DicOut,
    PagoAporteMensualOut,
    PagosLiquidadosResumenOut,
    PagosPendientesResumenOut,
    RegularizarAporteIn,
    RevertirPagoItemIn,
    RevertirPagoItemOut,
)
from app.services.conciliacion_service import ConciliacionService
from app.services.finanzas_service import FinanzasService
from app.services.pagos_pendientes_service import PagosPendientesService

router = APIRouter()


# Extrae la IP real del cliente considerando proxies inversos (X-Forwarded-For) para guardarla en auditoría.
def _extraer_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "127.0.0.1"


# Devuelve el balance financiero del año fiscal (ingresos UTM + cuotas 4% conciliadas vs egresos de salud y bonos).
@router.get("", include_in_schema=False)
@router.get("/", summary="Obtener estado financiero general del comité")
async def get_finanzas(
    anio: Optional[int] = Query(default=None, ge=2020, le=2040),
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    return await FinanzasService.obtener_estado_financiero(db, anio_fiscal=anio)


@router.get(
    "/aportes-utm/padron",
    response_model=Padron31DicOut,
    summary="Consultar padrón congelado al 31 de diciembre para cálculo de Subvención UTM (HU-08)",
)
async def get_padron_31_dic(
    anio: Optional[int] = Query(default=None, ge=2020, le=2040),
    _: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.AUDITOR,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
):
    return await FinanzasService.obtener_padron_31_dic(db, anio_fiscal=anio)


@router.get(
    "/aportes-utm",
    response_model=List[AporteMunicipalUtmOut],
    summary="Listar subvenciones municipales en UTM registradas (HU-08)",
)
async def get_aportes_utm(
    anio: Optional[int] = Query(default=None, ge=2020, le=2040),
    _: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.AUDITOR,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
):
    return await FinanzasService.listar_aportes_utm(db, anio_fiscal=anio)


# Calcula y persiste la subvención municipal (socios al 31-dic x 4 x valor UTM) y registra el decreto en auditoría.
@router.post(
    "/aportes-utm",
    response_model=AporteMunicipalUtmOut,
    status_code=status.HTTP_201_CREATED,
    summary="Registrar Aporte Municipal en UTM (Socios al 31-dic × 4 × UTM) (HU-08)",
)
async def post_aporte_utm(
    payload: AporteMunicipalUtmIn,
    request: Request,
    user: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
):
    return await FinanzasService.registrar_aporte_utm(
        db, payload, user, ip_origen=_extraer_ip(request)
    )


@router.delete(
    "/aportes-utm/{aporte_id}",
    summary="Anular un registro de Aporte Municipal en UTM (HU-08)",
)
async def delete_aporte_utm(
    aporte_id: int,
    request: Request,
    user: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.ADMIN,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
):
    return await FinanzasService.eliminar_aporte_utm(
        db, aporte_id, user, ip_origen=_extraer_ip(request)
    )


# ==============================================================================
# HU-07: Conciliación Planilla RRHH (Cód. 47) + Cartola BancoEstado
# ==============================================================================

@router.get(
    "/conciliacion/planillas",
    response_model=List[ConciliacionPlanillaOut],
    summary="Listar conciliaciones mensuales RRHH Cód. 47 (HU-07)",
)
async def get_conciliaciones_planilla(
    _: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.AUDITOR,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
):
    return await ConciliacionService.listar_conciliaciones(db)


@router.get(
    "/conciliacion/planillas/{conciliacion_id}",
    response_model=ConciliacionPlanillaDetalleOut,
    summary="Obtener detalle socio a socio de una conciliación Cód. 47 (HU-07)",
)
async def get_conciliacion_detalle(
    conciliacion_id: int,
    _: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.AUDITOR,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
):
    return await ConciliacionService.obtener_detalle_conciliacion(db, conciliacion_id)


@router.post(
    "/conciliacion/borrador",
    response_model=ConciliacionPlanillaDetalleOut,
    status_code=status.HTTP_201_CREATED,
    summary="Generar borrador mensual 4% en estado EN_REVISION para descarga y validación Excel/CSV",
)
async def post_generar_borrador_cod47(
    payload: BorradorConciliacionIn,
    request: Request,
    user: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
):
    return await ConciliacionService.generar_borrador_mensual(
        db, payload, user, ip_origen=_extraer_ip(request)
    )


@router.post(
    "/conciliacion/planillas/{conciliacion_id}/confirmar",
    response_model=ConciliacionPlanillaDetalleOut,
    summary="Confirmar borrador EN_REVISION con planilla Excel/CSV validada, detectar variaciones e impactar socios",
)
async def post_confirmar_borrador_cod47(
    conciliacion_id: int,
    payload: ConfirmarBorradorIn,
    request: Request,
    user: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
):
    return await ConciliacionService.confirmar_borrador_cod47(
        db, conciliacion_id, payload, user, ip_origen=_extraer_ip(request)
    )


@router.patch(
    "/conciliacion/aportes/{aporte_id}/actualizar-sueldo",
    response_model=PagoAporteMensualOut,
    summary="Confirmar nuevo sueldo base del socio detectado desde una variación en planilla Cód. 47",
)
async def patch_actualizar_sueldo_desde_aporte(
    aporte_id: int,
    payload: ActualizarSueldoDesdeAporteIn,
    request: Request,
    user: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
):
    return await ConciliacionService.actualizar_sueldo_desde_aporte(
        db, aporte_id, payload, user, ip_origen=_extraer_ip(request)
    )


@router.get(
    "/socios/{socio_id}/historial-4pct",
    response_model=HistorialAporteSocioOut,
    summary="Consultar cartola mensual del 4% y progreso de carencia de un socio específico (Directiva/Admin)",
)
async def get_historial_4pct_socio(
    socio_id: int,
    _: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.AUDITOR,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
):
    return await ConciliacionService.obtener_historial_4pct_socio(db, socio_id)


@router.get(
    "/mi-historial-4pct",
    response_model=HistorialAporteSocioOut,
    summary="Consultar mi propia cartola mensual del 4% y progreso de carencia (Socio autenticado)",
)
async def get_mi_historial_4pct(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await ConciliacionService.obtener_historial_4pct_socio(db, current_user.id)


# Recibe la planilla Código 47 devuelta por RRHH, la cruza socio a socio y valida el total contra BancoEstado.
@router.post(
    "/conciliacion/planillas",
    response_model=ConciliacionPlanillaDetalleOut,
    status_code=status.HTTP_201_CREATED,
    summary="Procesar conciliación mensual RRHH Cód. 47 vs depósito bancario (HU-07)",
)
async def post_conciliacion_planilla(
    payload: ConciliacionPlanillaIn,
    request: Request,
    user: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
):
    return await ConciliacionService.procesar_conciliacion_cod47(
        db, payload, user, ip_origen=_extraer_ip(request)
    )


@router.patch(
    "/conciliacion/aportes/{aporte_id}/regularizar",
    response_model=PagoAporteMensualOut,
    summary="Regularizar brecha de aporte mensual de un socio (HU-07)",
)
async def patch_regularizar_aporte(
    aporte_id: int,
    payload: RegularizarAporteIn,
    request: Request,
    user: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
):
    return await ConciliacionService.regularizar_aporte(
        db, aporte_id, payload, user, ip_origen=_extraer_ip(request)
    )


@router.get(
    "/conciliacion/cheques-transito",
    response_model=List[ChequeEnTransitoOut],
    summary="Consulta heredada sin cheques en tránsito activos (sistema 100% Transferencias)",
)
async def get_cheques_en_transito(
    _: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.AUDITOR,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
):
    return await ConciliacionService.listar_cheques_en_transito(db)


@router.get(
    "/conciliacion/nominas-masivas-pendientes",
    response_model=List[NominaMasivaPendienteOut],
    summary="Listar nóminas masivas de bonos (Invierno / Navidad) pendientes de conciliación en Bancos",
)
async def get_nominas_masivas_pendientes(
    _: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.AUDITOR,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
):
    return await ConciliacionService.listar_nominas_masivas_pendientes(db)


# Recibe los cargos de la cartola CSV de BancoEstado y marca en lote los cheques ya cobrados en banco.
@router.post(
    "/conciliacion/cartola-bancoestado",
    response_model=CartolaConciliacionResultOut,
    summary="Cruzar cartola bancaria para conciliar transferencias y lotes masivos en Bancos (HU-07)",
)
async def post_cartola_bancoestado(
    payload: CartolaBancoEstadoIn,
    request: Request,
    user: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
):
    return await ConciliacionService.conciliar_cartola_bancoestado(
        db, payload, user, ip_origen=_extraer_ip(request)
    )


# [TEMPORAL_PRUEBAS] Quitar endpoint antes de la entrega final del proyecto
@router.delete(
    "/conciliacion/planillas/{planilla_id}",
    summary="[Modo Pruebas] Revertir una planilla de conciliación 4% restaurando caja, antigüedad y sueldos",
)
async def delete_conciliacion_planilla_pruebas(
    planilla_id: int,
    request: Request,
    user: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    return await ConciliacionService.revertir_planilla_pruebas(
        db, planilla_id, user, ip_origen=_extraer_ip(request)
    )


# ==============================================================================
# Bandeja Unificada Por Pagar + Excel (.xlsx) con Lista Desplegable y Rebotes
# ==============================================================================

@router.get(
    "/pagos-pendientes",
    response_model=PagosPendientesResumenOut,
    summary="Listar todas las cuentas y solicitudes faltantes por pagar (Masivos, Beneficios y Reembolsos)",
)
async def get_pagos_pendientes(
    nomina_id: Optional[int] = Query(default=None),
    tipo: Optional[str] = Query(default=None, description="MASIVO | BENEFICIO | REEMBOLSO"),
    _: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.AUDITOR,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
):
    return await PagosPendientesService.listar_pagos_pendientes(
        db, nomina_id=nomina_id, tipo=tipo
    )


@router.get(
    "/pagos-pendientes/excel",
    summary="Descargar Excel (.xlsx) con menú desplegable en Estado_Pago (POR_PAGAR, PAGADO, REBOTADO)",
)
async def download_pagos_pendientes_excel(
    nomina_id: Optional[int] = Query(default=None),
    tipo: Optional[str] = Query(default=None, description="MASIVO | BENEFICIO | REEMBOLSO"),
    _: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.AUDITOR,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
):
    filename, contenido = await PagosPendientesService.generar_excel_xlsx(
        db, nomina_id=nomina_id, tipo=tipo
    )
    return Response(
        content=contenido,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(len(contenido)),
        },
    )


@router.post(
    "/pagos-pendientes/importar-excel",
    response_model=ImportarExcelPagosOut,
    summary="Subir Excel (.xlsx/.csv) con estados PAGADO / REBOTADO / POR_PAGAR para actualizar pagos en lote",
)
async def upload_pagos_pendientes_excel(
    request: Request,
    archivo: UploadFile = File(...),
    referencia_lote: str = Form(default=""),
    user: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
):
    file_bytes = await archivo.read()
    return await PagosPendientesService.importar_excel_pagos(
        db=db,
        file_bytes=file_bytes,
        filename=archivo.filename or "pagos.xlsx",
        usuario=user,
        referencia_general=referencia_lote,
        ip_origen=_extraer_ip(request),
    )


@router.get(
    "/pagos-pendientes/liquidados",
    response_model=PagosLiquidadosResumenOut,
    summary="Listar pagos ya liquidados (Masivos, Beneficios y Reembolsos) para auditoría o reversión por error",
)
async def get_pagos_liquidados(
    nomina_id: Optional[int] = Query(default=None),
    tipo: Optional[str] = Query(default=None, description="MASIVO | BENEFICIO | REEMBOLSO"),
    limit: int = Query(default=120, ge=1, le=500),
    _: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.AUDITOR,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
):
    return await PagosPendientesService.listar_pagos_liquidados(
        db, nomina_id=nomina_id, tipo=tipo, limit=limit
    )


@router.post(
    "/pagos-pendientes/{id_registro}/revertir",
    response_model=RevertirPagoItemOut,
    summary="Revertir a POR_PAGAR un pago marcado como PAGADO por error humano",
)
async def revertir_pago_item_endpoint(
    id_registro: str,
    payload: RevertirPagoItemIn,
    request: Request,
    user: User = Depends(
        require_roles(
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.ADMIN,
            UserRole.SUPERUSUARIO,
        )
    ),
    db: AsyncSession = Depends(get_db),
):
    return await PagosPendientesService.revertir_pago_item(
        db=db,
        id_registro=id_registro,
        motivo=payload.motivo,
        usuario=user,
        ip_origen=_extraer_ip(request),
    )
