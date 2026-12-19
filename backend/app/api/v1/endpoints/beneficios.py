"""Endpoints REST para el Módulo de Beneficios Sociales y Bonos.
Implementa:
- HU-05: Postulación y Liquidación de Bonos por Contingencia / Evento.
- HU-06: Liquidación Masiva de Bonos Periódicos de Calendario (Invierno y Navidad).
- Parámetros dinámicos y base de cálculo sobre Sueldo Imponible Grado 15.
"""
from typing import List, Optional, Dict, Any
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status, UploadFile, File, Form
from fastapi.responses import FileResponse, Response
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import or_, select, desc, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import bearer_scheme, get_current_user, require_roles
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models import (
    User,
    UserRole,
    ParametroSistema,
    SolicitudBeneficio,
    NominaMasiva,
    DetalleNominaMasiva,
)
from app.schemas.beneficios import (
    CatalogoBeneficiosResponse,
    ParametroUpdate,
    PostulacionBeneficioCreate,
    AsignacionDirectaVacacionesCreate,
    ValidarSolicitudRequest,
    SolicitudBeneficioOut,
    SimularNominaRequest,
    SimularNominaResponse,
    EjecutarNominaRequest,
    SimularNominaItem,
    SocioAsistenciaBeneficioOut,
)
from app.services.audit_service import registrar_auditoria
from app.services.beneficio_documento_service import BeneficioDocumentoService
from app.services.beneficios_service import BeneficiosService

router = APIRouter()

ROLES_DIRECTIVA = [
    UserRole.ADMIN,
    UserRole.PRESIDENTE,
    UserRole.SECRETARIO,
    UserRole.TESORERO,
    UserRole.SUPERUSUARIO,
    UserRole.AUDITOR,
]

ROLES_GESTION = [
    UserRole.ADMIN,
    UserRole.PRESIDENTE,
    UserRole.SECRETARIO,
    UserRole.TESORERO,
    UserRole.SUPERUSUARIO,
]


def _to_solicitud_out(s: SolicitudBeneficio, socio: Optional[User] = None) -> SolicitudBeneficioOut:
    socio_obj = socio or s.socio
    return SolicitudBeneficioOut(
        id=s.id,
        socio_id=s.socio_id,
        socio_nombre=socio_obj.nombre_completo if socio_obj else "Socio",
        socio_rut=socio_obj.rut if socio_obj else "",
        socio_departamento=socio_obj.departamento if socio_obj else "",
        socio_antiguedad=socio_obj.antiguedad if socio_obj else "",
        socio_meses_antiguedad=getattr(socio_obj, "meses_antiguedad", 12) if socio_obj else 12,
        tipo_bono=s.tipo_bono,
        titulo_bono=s.titulo_bono,
        porcentaje_base=s.porcentaje_base,
        sueldo_base_referencia=s.sueldo_base_referencia,
        monto_calculado=s.monto_calculado,
        estado=s.estado,
        motivo=s.motivo,
        documento_tipo=s.documento_tipo,
        documento_nombre=s.documento_nombre,
        documento_url=s.documento_url,
        decreto_numero=s.decreto_numero,
        decreto_fecha=str(s.decreto_fecha) if s.decreto_fecha else None,
        dias_habiles_feriado=s.dias_habiles_feriado,
        nombre_beneficiario=s.nombre_beneficiario,
        rut_beneficiario=s.rut_beneficiario,
        institucion_educacional=s.institucion_educacional,
        nivel_educacional=s.nivel_educacional,
        edad_estudiante=s.edad_estudiante,
        asignacion_directa=s.asignacion_directa,
        motivo_rechazo=s.motivo_rechazo,
        observaciones_admin=s.observaciones_admin,
        metodo_pago=s.metodo_pago,
        numero_cheque=s.numero_cheque,
        banco_emisor=s.banco_emisor,
        fecha_liquidacion=s.fecha_liquidacion.strftime("%d-%m-%Y %H:%M") if s.fecha_liquidacion else None,
        nomina_masiva_id=getattr(s, "nomina_masiva_id", None),
        created_at=s.created_at.strftime("%d-%m-%Y %H:%M") if s.created_at else datetime.now().strftime("%d-%m-%Y %H:%M"),
    )


# Retorna el conteo de solicitudes de beneficios/bonos pendientes para badges del menú lateral y notificaciones.
@router.get("/conteo-pendientes", summary="Obtener cantidad de solicitudes de beneficios / bonos pendientes")
async def get_beneficios_conteo_pendientes(
    modo: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, int]:
    es_directiva_o_admin = modo != "socio" and (
        user.is_superuser
        or user.rol
        in (
            UserRole.ADMIN,
            UserRole.SUPERUSUARIO,
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
            UserRole.AUDITOR,
        )
    )
    if es_directiva_o_admin:
        query = select(func.count(SolicitudBeneficio.id)).where(SolicitudBeneficio.estado == "PENDIENTE")
    else:
        query = select(func.count(SolicitudBeneficio.id)).where(
            SolicitudBeneficio.socio_id == user.id,
            SolicitudBeneficio.estado == "PENDIENTE",
        )
    total = await db.scalar(query)
    return {"pendientes": int(total or 0)}


@router.get("/catalogo", response_model=CatalogoBeneficiosResponse, summary="Obtener catálogo oficial y montos sobre Grado 15")
async def get_catalogo(db: AsyncSession = Depends(get_db)):
    """Retorna el catálogo completo con los montos dinámicamente calculados sobre Grado 15."""
    return await BeneficiosService.get_catalogo(db)


@router.get("/parametros", summary="Obtener parámetros de cálculo (Grado 15, Navidad)")
async def get_parametros(
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    params = (await db.scalars(select(ParametroSistema))).all()
    params_seguros = [
        p
        for p in params
        if not p.clave.upper().startswith(("SMTP_", "SEC_USR_"))
    ]
    base_g15 = await BeneficiosService.get_sueldo_base_grado_15(db)
    porc_navidad = await BeneficiosService.get_porcentaje_navidad(db)
    porc_invierno = await BeneficiosService.get_porcentaje_invierno(db)
    return {
        "sueldo_base_grado_15": base_g15,
        "bono_navidad_porcentaje": porc_navidad,
        "bono_invierno_porcentaje": porc_invierno,
        "parametros": [
            {"clave": p.clave, "valor": p.valor, "descripcion": p.descripcion}
            for p in params_seguros
        ],
    }


@router.put("/parametros", summary="Actualizar parámetro de configuración (Sueldo Grado 15 o Bono Navidad)")
async def update_parametro(
    payload: ParametroUpdate,
    user: User = Depends(require_roles(*ROLES_GESTION)),
    db: AsyncSession = Depends(get_db),
):
    param = await db.scalar(select(ParametroSistema).where(ParametroSistema.clave == payload.clave))
    valor_anterior = param.valor if param else None
    if not param:
        param = ParametroSistema(clave=payload.clave, valor=payload.valor, descripcion=payload.descripcion or "")
        db.add(param)
    else:
        param.valor = payload.valor
        if payload.descripcion:
            param.descripcion = payload.descripcion
    await registrar_auditoria(
        db=db,
        usuario=user,
        modulo="CONFIGURACION",
        accion="ACTUALIZAR_PARAMETRO_BENEFICIO",
        recurso_tipo="ParametroSistema",
        recurso_id=payload.clave,
        detalles=f"Parámetro '{payload.clave}' actualizado de '{valor_anterior}' a '{payload.valor}'.",
    )
    await db.commit()
    return {"message": f"Parámetro {payload.clave} actualizado correctamente a {payload.valor}."}


@router.get("/solicitudes", response_model=List[SolicitudBeneficioOut], summary="Listar solicitudes / Hoja de Beneficios")
async def get_solicitudes(
    socio_id: Optional[int] = None,
    estado: Optional[str] = None,
    tipo_bono: Optional[str] = None,
    modo: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Si es socio regular o se solicita en Vista Usuario (modo=socio): obtiene exclusivamente sus postulaciones y liquidaciones (su Hoja de Beneficios).
    Si es Directiva / Administrador en Vista Admin: puede ver todas o filtrar por socio_id, estado o tipo de bono.
    """
    query = select(SolicitudBeneficio).options(selectinload(SolicitudBeneficio.socio)).order_by(desc(SolicitudBeneficio.id))
    
    # Restricción de permisos: socio común o cuenta de 2 vistas operando en Vista Usuario ('socio') solo ve sus registros
    # Opción 2-A: Los bonos masivos (Invierno/Navidad) no se muestran al socio mientras están pendientes de pago en banco
    if (user.rol == UserRole.SOCIO and not user.is_superuser) or modo == "socio":
        query = query.where(
            SolicitudBeneficio.socio_id == user.id,
            or_(
                SolicitudBeneficio.estado == "LIQUIDADO",
                (
                    SolicitudBeneficio.nomina_masiva_id.is_(None)
                    & SolicitudBeneficio.tipo_bono.notin_(("invierno", "navidad"))
                ),
            ),
        )
    elif socio_id:
        query = query.where(SolicitudBeneficio.socio_id == socio_id)
        
    if estado:
        query = query.where(SolicitudBeneficio.estado == estado.upper())
    if tipo_bono:
        query = query.where(SolicitudBeneficio.tipo_bono == tipo_bono)
        
    solicitudes = (await db.scalars(query)).all()
    return [_to_solicitud_out(s) for s in solicitudes]


@router.get(
    "/socios-asistencia",
    response_model=List[SocioAsistenciaBeneficioOut],
    summary="Listar trabajadores activos para postulación asistida de beneficios (excluye al operador)",
)
async def get_socios_asistencia_beneficios(
    q: Optional[str] = None,
    user: User = Depends(require_roles(*ROLES_GESTION)),
    db: AsyncSession = Depends(get_db),
):
    return await BeneficiosService.listar_socios_para_asistencia(db, user, q=q)


# Recibe la postulación de un socio (o ingreso asistido), valida carencia, RUN Módulo 11 y respaldo adjunto.
@router.post("/postular", response_model=SolicitudBeneficioOut, summary="HU-05: Postular a un Bono por Contingencia / Evento")
async def postular_beneficio(
    payload: PostulacionBeneficioCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    HU-05: Socio postula a bonos por contingencia/evento (Educación, Nacimiento, Duelo, Catástrofe, etc.).
    En modo asistido (Vista Admin), la Directiva postula en nombre de otro trabajador socio.
    Valida antigüedad mínima de 6 meses y adjuntos legales.
    """
    solicitud = await BeneficiosService.postular_beneficio(db, user, payload)
    socio_out = await db.get(User, solicitud.socio_id) or user
    return _to_solicitud_out(solicitud, socio_out)


async def _autenticar_para_documento(
    token: Optional[str],
    credentials: Optional[HTTPAuthorizationCredentials],
    db: AsyncSession,
) -> User:
    raw_token = credentials.credentials if credentials else token
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No autenticado para acceder al documento.",
        )
    sub = decode_access_token(raw_token)
    if not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de sesión inválido o expirado.",
        )
    user = await db.scalar(select(User).where(User.id == int(sub)))
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario no encontrado o inactivo.",
        )
    return user


@router.post(
    "/solicitudes/{solicitud_id}/documento",
    response_model=SolicitudBeneficioOut,
    summary="Subir documento digitalizado de respaldo (PDF, JPG, PNG, WebP) para una solicitud de beneficio",
)
async def subir_documento_beneficio(
    solicitud_id: int,
    archivo: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    solicitud = await BeneficioDocumentoService.subir_documento(db, solicitud_id, archivo, user)
    socio_out = await db.get(User, solicitud.socio_id) or user
    return _to_solicitud_out(solicitud, socio_out)


@router.get(
    "/solicitudes/{solicitud_id}/documento",
    summary="Ver o descargar el documento de respaldo adjunto de una solicitud de beneficio",
)
async def obtener_documento_beneficio(
    solicitud_id: int,
    token: Optional[str] = Query(None, description="Token JWT opcional para previsualización inline"),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
):
    user = await _autenticar_para_documento(token, credentials, db)
    ruta, media_type, nombre_descarga = await BeneficioDocumentoService.obtener_archivo_documento(
        db, solicitud_id, user
    )
    return FileResponse(
        path=str(ruta),
        media_type=media_type,
        headers={"Content-Disposition": f'inline; filename="{nombre_descarga}"'},
    )


@router.post("/asignacion-directa-vacaciones", response_model=SolicitudBeneficioOut, summary="HU-05 / Escenario 3: Asignación Directa Bono de Vacaciones")
async def asignacion_directa_vacaciones(
    payload: AsignacionDirectaVacacionesCreate,
    user: User = Depends(require_roles(*ROLES_GESTION)),
    db: AsyncSession = Depends(get_db),
):
    """
    Escenario 3: Administrador asigna directamente el Bono de Vacaciones (15% de Grado 15)
    acreditando Decreto Alcaldicio de feriado legal por al menos 10 días hábiles continuos.
    """
    solicitud = await BeneficiosService.asignar_directamente_vacaciones(db, user, payload)
    socio = await db.get(User, payload.socio_id)
    return _to_solicitud_out(solicitud, socio)


# Endpoint usado desde /aprobaciones y /beneficios para aprobar, rechazar o registrar el pago (LIQUIDAR) de un bono.
@router.patch("/solicitudes/{solicitud_id}/validar", response_model=SolicitudBeneficioOut, summary="Aprobar, Rechazar o Liquidar Postulación Individual")
async def validar_solicitud(
    solicitud_id: int,
    payload: ValidarSolicitudRequest,
    user: User = Depends(require_roles(*ROLES_GESTION)),
    db: AsyncSession = Depends(get_db),
):
    """
    Validación de Administrador o Secretario (Aprobar / Rechazar) y liquidación por transferencia.
    """
    solicitud = await BeneficiosService.validar_o_liquidar(db, user, solicitud_id, payload)
    socio = await db.get(User, solicitud.socio_id)
    return _to_solicitud_out(solicitud, socio)


# Endpoint exclusivo de Admin/Presidente/Superusuario para devolver un beneficio pagado a "Listo para Pagar" (ej. cheque vencido).
@router.patch(
    "/solicitudes/{solicitud_id}/revertir-pago",
    response_model=SolicitudBeneficioOut,
    summary="Revertir pago de beneficio (solo Admin/Presidente/Superusuario — ej. error o rebote)",
)
async def revertir_pago_beneficio(
    solicitud_id: int,
    payload: Dict[str, Any],
    user: User = Depends(
        require_roles(UserRole.ADMIN, UserRole.SUPERUSUARIO, UserRole.PRESIDENTE)
    ),
    db: AsyncSession = Depends(get_db),
):
    solicitud = await BeneficiosService.revertir_pago(
        db, user, solicitud_id, str(payload.get("motivo") or "")
    )
    socio = await db.get(User, solicitud.socio_id)
    return _to_solicitud_out(solicitud, socio)


@router.post("/nominas/simular", response_model=SimularNominaResponse, summary="HU-06: Simular Nómina Masiva de Calendario")
async def simular_nomina_masiva(
    req: SimularNominaRequest,
    user: User = Depends(require_roles(*ROLES_DIRECTIVA)),
    db: AsyncSession = Depends(get_db),
):
    """
    HU-06: Genera simulación automatizada de beneficiarios para bonos de calendario
    (Invierno en julio 15% o Navidad en diciembre 10-15%), seleccionando a socios con >= 6 meses.
    """
    return await BeneficiosService.simular_nomina_masiva(db, req)


@router.post("/nominas/ejecutar", summary="HU-06: Emitir Nómina Masiva para Pago Bancario y Exportar Excel")
async def ejecutar_nomina_masiva(
    req: EjecutarNominaRequest,
    user: User = Depends(require_roles(*ROLES_GESTION)),
    db: AsyncSession = Depends(get_db),
):
    """
    HU-06: Emite el lote masivo en estado PENDIENTE_PAGO listo para descarga Excel/CSV
    y posterior conciliación con Cartola de Bancos en Finanzas.
    """
    nomina = await BeneficiosService.ejecutar_nomina_masiva(db, user, req)
    codigo = nomina.codigo or f"NOM-{nomina.id:04d}"
    return {
        "id": nomina.id,
        "nomina_id": nomina.id,
        "codigo": codigo,
        "tipo_bono": nomina.tipo_bono,
        "titulo": nomina.titulo,
        "periodo": nomina.periodo,
        "porcentaje": nomina.porcentaje,
        "monto_unitario": nomina.monto_unitario,
        "total_beneficiados": nomina.total_socios_beneficiados,
        "total_socios_liquidados": nomina.total_socios_beneficiados,
        "total_excluidos": nomina.total_socios_excluidos,
        "monto_total": nomina.monto_total_liquidado,
        "estado": nomina.estado,
        "mensaje": (
            f"Nómina masiva {codigo} ('{nomina.titulo}') generada en estado PENDIENTE DE PAGO: "
            f"{nomina.total_socios_beneficiados} socios × ${nomina.monto_unitario:,.0f} = "
            f"${nomina.monto_total_liquidado:,.0f} CLP. Descarga el Excel bancario y concilia el pago en Finanzas."
        ),
    }


@router.get("/nominas", summary="Historial de nóminas masivas de calendario")
async def listar_nominas_masivas(
    user: User = Depends(require_roles(*ROLES_DIRECTIVA)),
    db: AsyncSession = Depends(get_db),
):
    nominas = (await db.scalars(select(NominaMasiva).order_by(desc(NominaMasiva.id)))).all()
    return [
        {
            "id": n.id,
            "codigo": n.codigo or f"NOM-{n.id:04d}",
            "tipo_bono": n.tipo_bono,
            "titulo": n.titulo,
            "periodo": n.periodo,
            "porcentaje": n.porcentaje,
            "sueldo_base_utilizado": n.sueldo_base_utilizado,
            "monto_unitario": n.monto_unitario,
            "total_socios_evaluados": n.total_socios_evaluados,
            "total_socios_beneficiados": n.total_socios_beneficiados,
            "total_socios_excluidos": n.total_socios_excluidos,
            "monto_total_liquidado": n.monto_total_liquidado,
            "estado": n.estado,
            "decreto_marco": n.decreto_marco,
            "acuerdo_directorio_acta": n.acuerdo_directorio_acta,
            "comprobante_banco_ref": getattr(n, "comprobante_banco_ref", None),
            "fecha_pago_banco": str(n.fecha_pago_banco) if getattr(n, "fecha_pago_banco", None) else None,
            "created_at": n.created_at.strftime("%d-%m-%Y %H:%M") if n.created_at else "",
        }
        for n in nominas
    ]


@router.get("/nominas/{nomina_id}/excel", summary="Descargar Excel/CSV de Nómina Masiva para Pago Bancario")
async def descargar_nomina_masiva_excel(
    nomina_id: int,
    user: User = Depends(require_roles(*ROLES_DIRECTIVA)),
    db: AsyncSession = Depends(get_db),
):
    nombre, contenido = await BeneficiosService.exportar_nomina_pago_excel_csv(db, nomina_id)
    return Response(
        content=contenido,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{nombre}"',
            "Content-Length": str(len(contenido)),
        },
    )


@router.get("/nominas/{nomina_id}/plantilla-cartola", summary="Descargar Plantilla de Cartola de Bancos para conciliar la nómina")
async def descargar_plantilla_cartola_nomina(
    nomina_id: int,
    user: User = Depends(require_roles(*ROLES_DIRECTIVA)),
    db: AsyncSession = Depends(get_db),
):
    nombre, contenido = await BeneficiosService.exportar_plantilla_cartola_nomina(db, nomina_id)
    return Response(
        content=contenido,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{nombre}"',
            "Content-Length": str(len(contenido)),
        },
    )


# [TEMPORAL_PRUEBAS] Quitar antes de la entrega final del proyecto
@router.delete("/nominas/{nomina_id}", summary="[Modo Pruebas] Anular/revertir nómina masiva de bonos")
async def delete_nomina_masiva_pruebas(
    nomina_id: int,
    user: User = Depends(
        require_roles(UserRole.ADMIN, UserRole.SUPERUSUARIO, UserRole.PRESIDENTE, UserRole.TESORERO)
    ),
    db: AsyncSession = Depends(get_db),
):
    return await BeneficiosService.anular_nomina_masiva_pruebas(db, user, nomina_id)


@router.get("/nominas/{nomina_id}", summary="Detalle de nómina masiva con desglose de socios y cheques")
async def get_nomina_masiva_detalle(
    nomina_id: int,
    user: User = Depends(require_roles(*ROLES_DIRECTIVA)),
    db: AsyncSession = Depends(get_db),
):
    nomina = await db.scalar(
        select(NominaMasiva).where(NominaMasiva.id == nomina_id).options(selectinload(NominaMasiva.detalles))
    )
    if not nomina:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Nómina no encontrada.")
    return {
        "id": nomina.id,
        "codigo": nomina.codigo or f"NOM-{nomina.id:04d}",
        "tipo_bono": nomina.tipo_bono,
        "titulo": nomina.titulo,
        "periodo": nomina.periodo,
        "porcentaje": nomina.porcentaje,
        "monto_unitario": nomina.monto_unitario,
        "total_socios_evaluados": nomina.total_socios_evaluados,
        "total_socios_beneficiados": nomina.total_socios_beneficiados,
        "total_socios_excluidos": nomina.total_socios_excluidos,
        "monto_total_liquidado": nomina.monto_total_liquidado,
        "estado": nomina.estado,
        "decreto_marco": nomina.decreto_marco,
        "acuerdo_directorio_acta": nomina.acuerdo_directorio_acta,
        "comprobante_banco_ref": getattr(nomina, "comprobante_banco_ref", None),
        "fecha_pago_banco": str(nomina.fecha_pago_banco) if getattr(nomina, "fecha_pago_banco", None) else None,
        "detalles": [
            {
                "id": d.id,
                "rut": d.rut,
                "nombre_completo": d.nombre_completo,
                "departamento": d.departamento,
                "antiguedad_texto": d.antiguedad_texto,
                "cumple_antiguedad": d.cumple_antiguedad,
                "motivo_exclusion": d.motivo_exclusion,
                "monto": d.monto,
                "numero_cheque": d.numero_cheque,
                "banco": d.banco,
                "decreto_asociado": d.decreto_asociado,
                "decreto_digital_url": d.decreto_digital_url,
                "estado_pago": d.estado_pago,
            }
            for d in nomina.detalles
        ],
    }


@router.post("/cargar-planilla-csv", response_model=List[SimularNominaItem], summary="HU-06: Cargar Planilla Excel/CSV con Decretos Asociados")
async def cargar_planilla_csv(
    file: UploadFile = File(...),
    user: User = Depends(require_roles(*ROLES_GESTION)),
    db: AsyncSession = Depends(get_db),
):
    """
    HU-06: Carga de planilla Excel/CSV con nombres, apellidos, RUN y decreto asociado,
    incorporando decretos digitalizados correspondientes a cada socio.
    """
    content = await file.read()
    try:
        csv_text = content.decode("utf-8")
    except UnicodeDecodeError:
        csv_text = content.decode("latin-1")
    return await BeneficiosService.procesar_planilla_excel(db, csv_text)


@router.get("/tesoreria/exportar/{nomina_id}", summary="Exportar listado para Tesorería Municipal (confección de cheques)")
async def exportar_tesoreria(
    nomina_id: int,
    user: User = Depends(require_roles(*ROLES_DIRECTIVA)),
    db: AsyncSession = Depends(get_db),
):
    nomina = await db.scalar(
        select(NominaMasiva).where(NominaMasiva.id == nomina_id).options(selectinload(NominaMasiva.detalles))
    )
    if not nomina:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Nómina no encontrada.")
        
    registros = []
    for d in nomina.detalles:
        if d.cumple_antiguedad:
            registros.append({
                "NroCheque": d.numero_cheque or "S/N",
                "Beneficiario": d.nombre_completo,
                "RUN": d.rut,
                "Departamento": d.departamento,
                "MontoCLP": d.monto,
                "Banco": d.banco or "Banco",
                "Concepto": f"{nomina.titulo} ({d.decreto_asociado or nomina.decreto_marco or 'Decreto Municipal'})",
                "DecretoDigital": d.decreto_digital_url or "",
            })
    return {
        "nomina_id": nomina.id,
        "titulo": nomina.titulo,
        "fecha_emision": datetime.now().strftime("%d/%m/%Y"),
        "total_cheques": len(registros),
        "monto_total": sum(r["MontoCLP"] for r in registros),
        "registros": registros,
    }


# Compatibilidad retroactiva con el dashboard general (filtrado estrictamente por el socio autenticado para evitar fuga BOLA)
@router.get("/movimientos", summary="Movimientos personales de beneficios para la Hoja de Socio")
async def get_movimientos_compat(
    modo: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(SolicitudBeneficio)
        .where(
            SolicitudBeneficio.socio_id == user.id,
            or_(
                SolicitudBeneficio.estado == "LIQUIDADO",
                (
                    SolicitudBeneficio.nomina_masiva_id.is_(None)
                    & SolicitudBeneficio.tipo_bono.notin_(("invierno", "navidad"))
                ),
            ),
        )
        .order_by(desc(SolicitudBeneficio.id))
        .limit(10)
    )
    solicitudes = (await db.scalars(stmt)).all()
    if not solicitudes:
        return []
        
    return [
        {
            "id": f"BEN-{s.id:04d}",
            "fecha": s.created_at.strftime("%Y-%m-%d") if s.created_at else datetime.now().strftime("%Y-%m-%d"),
            "concepto": f"{s.titulo_bono} ({s.porcentaje_base}% G15)",
            "modulo": "Beneficios Sociales",
            "monto": s.monto_calculado,
            "estado": "Pagado" if s.estado == "LIQUIDADO" else ("Aprobado" if s.estado == "APROBADO" else ("Rechazado" if s.estado == "RECHAZADO" else "En Revisión")),
            "comprobante_url": s.documento_url or "/docs/comprobantes/bono.pdf",
        }
        for s in solicitudes
    ]
