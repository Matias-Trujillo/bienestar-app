"""Servicio de lógica de negocio para Beneficios Sociales y Bonos.
Implementa las reglas de cálculo sobre Grado 15, validaciones documentales,
HU-05 (Postulaciones por contingencia) y HU-06 (Liquidación masiva de calendario).
"""
import csv
import io
import logging
import re
from datetime import date, datetime, timezone
from typing import Dict, Any, List, Optional, Tuple

from sqlalchemy import select, or_, func, delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from fastapi import HTTPException, status

from app.models import (
    User,
    UserRole,
    ParametroSistema,
    BonoCatalogo,
    SolicitudBeneficio,
    NominaMasiva,
    DetalleNominaMasiva,
)
from app.services.audit_service import registrar_auditoria
from app.schemas.beneficios import (
    BonoCatalogoItem,
    CatalogoBeneficiosResponse,
    PostulacionBeneficioCreate,
    AsignacionDirectaVacacionesCreate,
    ValidarSolicitudRequest,
    SimularNominaRequest,
    SimularNominaResponse,
    SimularNominaItem,
    SocioAsistenciaBeneficioOut,
    EjecutarNominaRequest,
    CargaPlanillaItem,
)

logger = logging.getLogger("uvicorn.error")

# Definición oficial del Catálogo según HU-05 y HU-06
CATALOGO_DEFINICION = [
    {
        "id": "vacaciones",
        "nombre": "Bono de Vacaciones",
        "porcentaje": 15.0,
        "categoria": "Descanso y Feriado Legal",
        "requisitos": "Feriado legal de al menos 10 días hábiles continuos acreditado por Decreto Alcaldicio.",
        "documentacion_requerida": "Decreto Alcaldicio de feriado legal (mínimo 10 días hábiles continuos digitalizado).",
        "regla_asignacion": "Asignación directa por administrador o bienal según decreto, sin solicitud obligatoria del socio.",
        "periodo_devengo": "Todo el año (períodos de feriado legal)",
        "permite_postulacion_socio": True,
        "icono": "palmtree",
    },
    {
        "id": "escolaridad",
        "nombre": "Bono de Escolaridad",
        "porcentaje": 8.0,
        "categoria": "Educación Familiar",
        "requisitos": "Hijos estudiantes en educación prebásica, básica, media o superior hasta 24 años de edad.",
        "documentacion_requerida": "Certificado de alumno regular vigente emitido por institución reconocida por el MINEDUC.",
        "regla_asignacion": "Postulación del socio con certificado. Se devenga durante la primera quincena de abril.",
        "periodo_devengo": "Primera quincena de abril",
        "permite_postulacion_socio": True,
        "icono": "graduation-cap",
    },
    {
        "id": "nacimiento",
        "nombre": "Bono de Nacimiento",
        "porcentaje": 20.0,
        "categoria": "Asignación Familiar",
        "requisitos": "Nacimiento de hijo o hija del socio afiliado.",
        "documentacion_requerida": "Certificado de nacimiento oficial emitido por el Servicio de Registro Civil e Identificación.",
        "regla_asignacion": "Postulación individual con presentación del certificado dentro del plazo reglamentario.",
        "periodo_devengo": "Acontecimiento del evento",
        "permite_postulacion_socio": True,
        "icono": "baby",
    },
    {
        "id": "fallecimiento_familiar",
        "nombre": "Bono por Fallecimiento de Familiar Directo",
        "porcentaje": 25.0,
        "categoria": "Duelo y Apoyo Familiar",
        "requisitos": "Fallecimiento de carga legal debidamente inscrita y reconocida por el Comité.",
        "documentacion_requerida": "Certificado de defunción de la carga legal debidamente reconocida.",
        "regla_asignacion": "Postulación del socio acreditando el vínculo legal.",
        "periodo_devengo": "Acontecimiento del evento",
        "permite_postulacion_socio": True,
        "icono": "heart-crack",
    },
    {
        "id": "fallecimiento_afiliado",
        "nombre": "Bono por Fallecimiento del Afiliado",
        "porcentaje": 50.0,
        "categoria": "Auxilio Póstumo",
        "requisitos": "Fallecimiento del socio funcionario. Liquidado a favor del beneficiario legal o familia directa.",
        "documentacion_requerida": "Certificado de defunción del socio funcionario y acreditación de heredero/beneficiario.",
        "regla_asignacion": "Validación directa de Administrador o Secretario a favor del beneficiario legal.",
        "periodo_devengo": "Acontecimiento del evento",
        "permite_postulacion_socio": True,
        "icono": "ribbon",
    },
    {
        "id": "enfermedad_catastrofica",
        "nombre": "Bono por Enfermedad Catastrófica",
        "porcentaje": 100.0,
        "categoria": "Salud de Alta Complejidad",
        "requisitos": "Diagnóstico de enfermedad catastrófica de alto costo del socio o sus cargas.",
        "documentacion_requerida": "Certificado o informe médico de médico especialista acreditando gravedad y carácter catastrófico.",
        "regla_asignacion": "Validación directa por el Administrador o Secretario.",
        "periodo_devengo": "Acontecimiento del evento",
        "permite_postulacion_socio": True,
        "icono": "stethoscope",
    },
    {
        "id": "catastrofe_siniestro",
        "nombre": "Bono por Catástrofe y Siniestros",
        "porcentaje": 50.0,
        "categoria": "Emergencia y Solidaridad",
        "requisitos": "Afectación grave de vivienda o enseres por incendios, temporales, terremoto u otros siniestros.",
        "documentacion_requerida": "Ficha Básica de Emergencia (FIBE) o informe técnico fundado de Bomberos o DIDECO.",
        "regla_asignacion": "Validación directa por el Administrador o Secretario.",
        "periodo_devengo": "Acontecimiento del evento",
        "permite_postulacion_socio": True,
        "icono": "flame",
    },
    # Bonos de Calendario (HU-06)
    {
        "id": "invierno",
        "nombre": "Bono de Invierno",
        "porcentaje": 15.0,
        "categoria": "Bono Periódico de Calendario",
        "requisitos": "Socio activo con permanencia mínima de 6 meses en el Comité de Bienestar.",
        "documentacion_requerida": "Proceso automatizado mediante Decreto Alcaldicio Marco y nómina de socios habilitados.",
        "regla_asignacion": "Liquidación masiva durante la última semana de julio mediante transferencia bancaria en Tesorería.",
        "periodo_devengo": "Última semana de julio",
        "permite_postulacion_socio": False,
        "icono": "snowflake",
    },
    {
        "id": "navidad",
        "nombre": "Bono de Navidad",
        "porcentaje": 12.5,  # Variable entre 10% y 15% según excedentes
        "categoria": "Bono Periódico de Calendario",
        "requisitos": "Socio activo con permanencia mínima de 6 meses. Porcentaje fijado por Directorio (10% a 15%).",
        "documentacion_requerida": "Acta de acuerdo de Directorio sobre excedentes presupuestarios y planilla de beneficiarios.",
        "regla_asignacion": "Liquidación masiva en diciembre mediante transferencia bancaria y registro en Hoja de Beneficios individual.",
        "periodo_devengo": "Mes de diciembre",
        "permite_postulacion_socio": False,
        "icono": "gift",
    },
]


class BeneficiosService:
    @staticmethod
    async def get_sueldo_base_grado_15(db: AsyncSession) -> int:
        """Obtiene el sueldo imponible base de Grado 15 configurado en la base de datos."""
        param = await db.scalar(
            select(ParametroSistema).where(ParametroSistema.clave == "SUELDO_BASE_GRADO_15")
        )
        if param and param.valor.isdigit():
            return int(param.valor)
        return 750000  # Default referencial 2026

    @staticmethod
    async def get_porcentaje_invierno(db: AsyncSession) -> float:
        """Obtiene el porcentaje configurado por el Directorio para el Bono de Invierno (5% a 20%)."""
        param = await db.scalar(
            select(ParametroSistema).where(ParametroSistema.clave == "BONO_INVIERNO_PORCENTAJE")
        )
        if param:
            try:
                val = float(param.valor)
                if 5.0 <= val <= 20.0:
                    return val
            except ValueError:
                pass
        return 15.0

    @staticmethod
    async def get_porcentaje_navidad(db: AsyncSession) -> float:
        """Obtiene el porcentaje configurado por el Directorio para el Bono de Navidad (5% a 20%)."""
        param = await db.scalar(
            select(ParametroSistema).where(ParametroSistema.clave == "BONO_NAVIDAD_PORCENTAJE")
        )
        if param:
            try:
                val = float(param.valor)
                if 5.0 <= val <= 20.0:
                    return val
            except ValueError:
                pass
        return 12.5

    @classmethod
    async def get_catalogo(cls, db: AsyncSession) -> CatalogoBeneficiosResponse:
        """Genera el catálogo de beneficios con montos exactos actualizados al sueldo Grado 15."""
        base_g15 = await cls.get_sueldo_base_grado_15(db)
        porc_navidad = await cls.get_porcentaje_navidad(db)

        # Consulta a la tabla bonos_catalogo activa
        from app.models.beneficios import BonoCatalogo
        db_bonos = await db.scalars(
            select(BonoCatalogo).where(BonoCatalogo.activo == True).order_by(BonoCatalogo.id)
        )
        bonos_list = list(db_bonos.all())

        contingencia_items: List[BonoCatalogoItem] = []
        calendario_items: List[BonoCatalogoItem] = []

        if bonos_list:
            for b in bonos_list:
                porc = b.porcentaje
                if b.codigo == "navidad":
                    porc = porc_navidad

                monto_calc = int(round(base_g15 * (porc / 100.0)))
                bono_dto = BonoCatalogoItem(
                    id=b.codigo,
                    nombre=b.nombre,
                    porcentaje=porc,
                    monto_calculado=monto_calc,
                    categoria=b.categoria,
                    requisitos=b.requisitos,
                    documentacion_requerida=b.documentacion_requerida,
                    regla_asignacion=b.regla_asignacion,
                    periodo_devengo=b.periodo_devengo,
                    permite_postulacion_socio=b.permite_postulacion_socio,
                    icono=b.icono,
                )
                if b.es_calendario or b.codigo in ["invierno", "navidad"]:
                    calendario_items.append(bono_dto)
                else:
                    contingencia_items.append(bono_dto)
        else:
            # Fallback en caso de tabla recién creada antes del seed
            for item in CATALOGO_DEFINICION:
                porc = item["porcentaje"]
                if item["id"] == "navidad":
                    porc = porc_navidad

                monto_calc = int(round(base_g15 * (porc / 100.0)))
                bono_dto = BonoCatalogoItem(
                    id=item["id"],
                    nombre=item["nombre"],
                    porcentaje=porc,
                    monto_calculado=monto_calc,
                    categoria=item["categoria"],
                    requisitos=item["requisitos"],
                    documentacion_requerida=item["documentacion_requerida"],
                    regla_asignacion=item["regla_asignacion"],
                    periodo_devengo=item.get("periodo_devengo"),
                    permite_postulacion_socio=item["permite_postulacion_socio"],
                    icono=item["icono"],
                )
                if item["id"] in ["invierno", "navidad"]:
                    calendario_items.append(bono_dto)
                else:
                    contingencia_items.append(bono_dto)

        return CatalogoBeneficiosResponse(
            sueldo_base_grado_15=base_g15,
            fecha_actualizacion=datetime.now().strftime("%d-%m-%Y"),
            bonos_contingencia=contingencia_items,
            bonos_calendario=calendario_items,
        )

    @staticmethod
    def _parse_decreto_fecha(raw: Optional[str]) -> Optional[date]:
        if not raw:
            return None
        if isinstance(raw, date):
            return raw
        s = str(raw).strip()
        try:
            return date.fromisoformat(s[:10])
        except ValueError:
            try:
                return datetime.strptime(s[:10], "%d-%m-%Y").date()
            except ValueError:
                return date.today()

    @staticmethod
    async def _resolver_bono_id(db: AsyncSession, codigo: str) -> Optional[int]:
        cod = (codigo or "").strip().lower()
        if cod == "vacaciones_masivo":
            cod = "vacaciones"
        return await db.scalar(select(BonoCatalogo.id).where(BonoCatalogo.codigo == cod))

    @staticmethod
    def verificar_antiguedad_socio(user: User) -> Tuple[bool, int, str]:
        """
        Valida que el socio tenga al menos 6 meses de permanencia en el Comité.
        Retorna: (cumple, meses, texto_explicativo)
        """
        raw_meses = getattr(user, "meses_antiguedad", None)
        meses = int(raw_meses) if raw_meses is not None else 0
        cumple = meses >= 6
        if cumple:
            return True, meses, f"Cumple antigüedad ({user.antiguedad or f'{meses} Meses'})"
        else:
            return False, meses, f"No cumple requisito mínimo de 6 meses (antigüedad actual: {user.antiguedad or f'{meses} Meses'})"

    @classmethod
    async def listar_socios_para_asistencia(
        cls, db: AsyncSession, operador: User, q: Optional[str] = None
    ) -> List[SocioAsistenciaBeneficioOut]:
        """Lista trabajadores con cuenta activa disponibles para postulación asistida (excluye al propio operador)."""
        usuarios = list(
            (
                await db.scalars(
                    select(User)
                    .where(
                        User.is_active == True,  # noqa: E712
                        User.id != operador.id,
                    )
                    .order_by(User.nombre_completo.asc())
                )
            ).all()
        )
        filtro = (q or "").strip().lower()
        filtro_rut = re.sub(r"[^0-9kK]", "", filtro).upper()
        if filtro:
            usuarios = [
                u
                for u in usuarios
                if filtro in (u.nombre_completo or "").lower()
                or filtro in (u.email or "").lower()
                or filtro in (u.departamento or "").lower()
                or (filtro_rut and filtro_rut in re.sub(r"[^0-9kK]", "", u.rut or "").upper())
            ]

        resultado: List[SocioAsistenciaBeneficioOut] = []
        for u in usuarios:
            cumple, meses, motivo = cls.verificar_antiguedad_socio(u)
            resultado.append(
                SocioAsistenciaBeneficioOut(
                    id=u.id,
                    rut=u.rut,
                    nombre_completo=u.nombre_completo,
                    email=u.email,
                    departamento=u.departamento or "Municipalidad de Peralillo",
                    antiguedad=u.antiguedad or f"{meses} Meses",
                    meses_antiguedad=meses,
                    cumple_antiguedad=cumple,
                    motivo_antiguedad=motivo,
                )
            )
        return resultado

    @classmethod
    async def postular_beneficio(
        cls, db: AsyncSession, user: User, payload: PostulacionBeneficioCreate
    ) -> SolicitudBeneficio:
        """
        HU-05: Postulación de bonos por contingencia/evento con cálculo sobre Grado 15
        y validación estricta de permanencia mínima de 6 meses.
        Soporta modo asistido (Vista Admin) prohibiendo la auto-postulación del operador.
        """
        roles_gestion = (
            UserRole.SUPERUSUARIO,
            UserRole.ADMIN,
            UserRole.PRESIDENTE,
            UserRole.SECRETARIO,
            UserRole.TESORERO,
        )
        socio_destino = user
        es_asistido = bool(payload.modo_asistido)

        if es_asistido:
            if not (user.is_superuser or user.rol in roles_gestion):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Solo personal de Directiva o Administración con facultades operativas puede ingresar postulaciones asistidas.",
                )
            if not payload.socio_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Debe seleccionar al trabajador socio que requiere el beneficio social.",
                )
            target = await db.get(User, payload.socio_id)
            if not target:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="El trabajador socio seleccionado no existe en el sistema.",
                )
            if target.id == user.id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=(
                        "En Vista Admin no puede solicitar un beneficio social para usted mismo. "
                        "Cambie a Vista Usuario para gestionar sus propios beneficios."
                    ),
                )
            if not target.is_active:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"La cuenta del trabajador {target.nombre_completo} se encuentra inactiva.",
                )
            socio_destino = target

        # 1. Validar permanencia mínima de 6 meses sobre el socio beneficiario real
        cumple, meses, motivo_ant = cls.verificar_antiguedad_socio(socio_destino)
        if not cumple:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Requisito no cumplido: Para postular a beneficios sociales debe contar con al menos 6 meses de permanencia en el Comité de Bienestar. ({motivo_ant})",
            )
        
        # 2. Localizar definición del bono en bonos_catalogo (PostgreSQL) con fallback a CATALOGO_DEFINICION
        bono_db = await db.scalar(
            select(BonoCatalogo).where(
                BonoCatalogo.codigo == payload.tipo_bono,
                BonoCatalogo.activo == True,
            )
        )
        if bono_db:
            bono_def = {
                "id": bono_db.codigo,
                "nombre": bono_db.nombre,
                "porcentaje": bono_db.porcentaje,
                "documentacion_requerida": bono_db.documentacion_requerida,
            }
            bono_id = bono_db.id
        else:
            bono_def = next((b for b in CATALOGO_DEFINICION if b["id"] == payload.tipo_bono), None)
            if not bono_def:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"El tipo de beneficio '{payload.tipo_bono}' no es válido o no se encuentra activo en el catálogo.",
                )
            bono_id = await cls._resolver_bono_id(db, payload.tipo_bono)
        
        base_g15 = await cls.get_sueldo_base_grado_15(db)
        porcentaje = float(bono_def["porcentaje"])

        # Validar documentación obligatoria cuando el beneficio exige respaldo
        doc_req = (bono_def.get("documentacion_requerida") or "").strip()
        doc_req_lower = doc_req.lower()
        requiere_doc = bool(doc_req) and not any(
            frase in doc_req_lower for frase in ("no requiere", "sin documento", "ninguno", "n/a")
        )
        if requiere_doc and not (payload.documento_nombre or "").strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Documentación obligatoria faltante: debe adjuntar '{doc_req}' "
                    f"para solicitar {bono_def['nombre']}."
                ),
            )
        
        # Validar RUN chileno (Módulo 11) del beneficiario en Escolaridad, Nacimiento y Fallecimientos
        bonos_con_rut = ("escolaridad", "nacimiento", "fallecimiento_familiar", "fallecimiento_afiliado")
        rut_ben_raw = (payload.rut_beneficiario or "").strip()
        rut_ben_formateado = None
        if payload.tipo_bono in bonos_con_rut or rut_ben_raw:
            from app.schemas.afiliacion import formatear_run, normalizar_run

            if not rut_ben_raw:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Debe ingresar el RUN del beneficiario para solicitar {bono_def['nombre']}.",
                )
            try:
                rut_norm = normalizar_run(rut_ben_raw)
                rut_ben_formateado = formatear_run(rut_norm)
            except ValueError:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=(
                        f"El RUN '{rut_ben_raw}' ingresado para el beneficiario no es válido "
                        "(verifique el dígito verificador chileno Módulo 11)."
                    ),
                )

        # Si es escolaridad, validar edad y nombre de estudiante
        if payload.tipo_bono == "escolaridad":
            if payload.edad_estudiante and payload.edad_estudiante > 24:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="El Bono de Escolaridad aplica exclusivamente para hijos estudiantes de hasta 24 años de edad.",
                )
        
        # Si es vacaciones vía formulario de socio
        if payload.tipo_bono == "vacaciones":
            if payload.dias_habiles_feriado and payload.dias_habiles_feriado < 10:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="El Bono de Vacaciones requiere un feriado legal continuo mínimo de 10 días hábiles respaldado por Decreto Alcaldicio.",
                )

        monto = int(round(base_g15 * (porcentaje / 100.0)))
        
        solicitud = SolicitudBeneficio(
            socio_id=socio_destino.id,
            bono_id=bono_id,
            tipo_bono=payload.tipo_bono,
            titulo_bono=bono_def["nombre"],
            porcentaje_base=porcentaje,
            sueldo_base_referencia=base_g15,
            monto_calculado=monto,
            estado="PENDIENTE",
            motivo=payload.motivo,
            documento_tipo=payload.documento_tipo or bono_def["documentacion_requerida"],
            documento_nombre=(payload.documento_nombre or "").strip() or None,
            documento_url=(payload.documento_url or "").strip() or None,
            decreto_numero=payload.decreto_numero,
            decreto_fecha=cls._parse_decreto_fecha(payload.decreto_fecha),
            dias_habiles_feriado=payload.dias_habiles_feriado,
            nombre_beneficiario=payload.nombre_beneficiario,
            rut_beneficiario=rut_ben_formateado or payload.rut_beneficiario,
            institucion_educacional=payload.institucion_educacional,
            nivel_educacional=payload.nivel_educacional,
            edad_estudiante=payload.edad_estudiante,
            asignacion_directa=False,
        )
        
        db.add(solicitud)
        await db.flush()
        await registrar_auditoria(
            db=db,
            usuario=user,
            modulo="BENEFICIOS",
            accion="POSTULAR_BENEFICIO_ASISTIDO" if es_asistido else "POSTULAR_BENEFICIO",
            recurso_tipo="SolicitudBeneficio",
            recurso_id=f"BEN-{solicitud.id:04d}",
            detalles=(
                f"Postulación ingresada a '{solicitud.titulo_bono}' ({porcentaje}% G15 = ${monto:,.0f}) "
                f"para {socio_destino.nombre_completo}"
                + (
                    f" • Ingreso asistido en oficina por {user.nombre_completo}."
                    if es_asistido
                    else "."
                )
            ),
        )
        await db.commit()
        await db.refresh(solicitud)

        # Disparar correo de confirmación al postular a un beneficio social
        try:
            from app.services.afiliacion_service import sincronizar_smtp_desde_db
            from app.services.email_service import generar_correo_recepcion_beneficio

            await sincronizar_smtp_desde_db(db)
            generar_correo_recepcion_beneficio(
                folio=f"BEN-{solicitud.id:04d}",
                socio_nombre=socio_destino.nombre_completo,
                socio_rut=socio_destino.rut,
                email_destino=socio_destino.email,
                titulo_bono=solicitud.titulo_bono,
                monto_calculado=int(solicitud.monto_calculado),
                tipo_bono=solicitud.tipo_bono,
                enviar_smtp=True,
            )
        except Exception:
            pass

        return solicitud

    @classmethod
    async def asignar_directamente_vacaciones(
        cls, db: AsyncSession, admin_user: User, payload: AsignacionDirectaVacacionesCreate
    ) -> SolicitudBeneficio:
        """
        HU-05 & Escenario 3: Asignación directa del Bono de Vacaciones (15% de Grado 15)
        sin requerir postulación del socio, acreditando feriado legal >= 10 días hábiles por Decreto Alcaldicio.
        """
        socio = await db.get(User, payload.socio_id)
        if not socio:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Socio no encontrado.")

        # Principio de Probidad Administrativa (Ley N° 19.754): prohibido auto-asignarse vacaciones directamente.
        rut_socio_clean = re.sub(r"[^0-9kK]", "", socio.rut or "").upper()
        rut_admin_clean = re.sub(r"[^0-9kK]", "", admin_user.rut or "").upper()
        if socio.id == admin_user.id or (rut_socio_clean and rut_socio_clean == rut_admin_clean):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "Por principio de probidad administrativa (Ley N° 19.754), usted no puede auto-asignarse "
                    "directamente el Bono de Vacaciones. Debe postular desde su Vista Usuario para que otro directivo lo valide."
                ),
            )
        
        cumple, meses, motivo_ant = cls.verificar_antiguedad_socio(socio)
        if not cumple:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"El socio no cumple con el requisito de 6 meses de permanencia. ({motivo_ant})",
            )
        
        if payload.dias_habiles_feriado < 10:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El Bono de Vacaciones exige un mínimo de 10 días hábiles continuos de feriado legal.",
            )
        
        base_g15 = await cls.get_sueldo_base_grado_15(db)
        porcentaje = 15.0
        monto = int(round(base_g15 * (porcentaje / 100.0)))
        
        ahora = datetime.now(timezone.utc)
        bono_id = await cls._resolver_bono_id(db, "vacaciones")
        
        # Asignación directa automática: se genera directamente aprobada/liquidada
        solicitud = SolicitudBeneficio(
            socio_id=socio.id,
            bono_id=bono_id,
            tipo_bono="vacaciones",
            titulo_bono="Bono de Vacaciones",
            porcentaje_base=porcentaje,
            sueldo_base_referencia=base_g15,
            monto_calculado=monto,
            estado="LIQUIDADO" if payload.numero_cheque else "APROBADO",
            motivo=f"Asignación directa por Decreto Alcaldicio N° {payload.decreto_numero} ({payload.dias_habiles_feriado} días hábiles)",
            documento_tipo="Decreto Alcaldicio de Feriado Legal",
            documento_nombre=payload.documento_nombre,
            documento_url=payload.documento_url,
            decreto_numero=payload.decreto_numero,
            decreto_fecha=cls._parse_decreto_fecha(payload.decreto_fecha),
            dias_habiles_feriado=payload.dias_habiles_feriado,
            asignacion_directa=True,
            observaciones_admin=payload.observaciones or "Asignación directa procesada por administración municipal.",
            revisado_por_id=admin_user.id,
            fecha_revision=ahora,
            metodo_pago=payload.metodo_pago,
            numero_cheque=payload.numero_cheque,
            banco_emisor=payload.banco or "Banco",
            fecha_liquidacion=ahora if payload.numero_cheque else None,
            liquidado_por_id=admin_user.id if payload.numero_cheque else None,
        )
        
        db.add(solicitud)
        await db.flush()
        await registrar_auditoria(
            db=db,
            usuario=admin_user,
            modulo="BENEFICIOS",
            accion="ASIGNACION_DIRECTA_VACACIONES",
            recurso_tipo="SolicitudBeneficio",
            recurso_id=f"BEN-{solicitud.id:04d}",
            detalles=(
                f"Asignación directa de Bono de Vacaciones (${monto:,.0f}) para {socio.nombre_completo} "
                f"según Decreto N° {payload.decreto_numero} ({payload.dias_habiles_feriado} días hábiles)."
            ),
        )
        await db.commit()
        await db.refresh(solicitud)

        # Disparar correo de notificación de asignación directa de Bono de Vacaciones
        try:
            from app.services.afiliacion_service import sincronizar_smtp_desde_db
            from app.services.email_service import generar_correo_resolucion_beneficio

            await sincronizar_smtp_desde_db(db)
            generar_correo_resolucion_beneficio(
                folio=f"BEN-{solicitud.id:04d}",
                socio_nombre=socio.nombre_completo,
                socio_rut=socio.rut,
                email_destino=socio.email,
                titulo_bono=solicitud.titulo_bono,
                monto_calculado=int(solicitud.monto_calculado),
                accion="LIQUIDAR" if payload.numero_cheque else "APROBAR",
                tipo_bono=solicitud.tipo_bono,
                observaciones=solicitud.observaciones_admin,
                numero_cheque=solicitud.numero_cheque,
                enviar_smtp=True,
            )
        except Exception:
            pass

        return solicitud

    @classmethod
    async def validar_o_liquidar(
        cls, db: AsyncSession, admin_user: User, solicitud_id: int, payload: ValidarSolicitudRequest
    ) -> SolicitudBeneficio:
        """
        Permite a directiva/administrador validar, aprobar, rechazar o liquidar (mediante transferencia)
        una postulación individual.
        """
        solicitud = await db.get(SolicitudBeneficio, solicitud_id)
        if not solicitud:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Solicitud no encontrada.")

        # Principio de Probidad Administrativa: ningún administrador o directivo puede validar su propia solicitud.
        if solicitud.socio_id == admin_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "Por principio de probidad administrativa (Ley N° 19.754), usted no puede aprobar, "
                    "rechazar ni liquidar sus propias solicitudes de beneficios sociales. Debe ser resuelta por otro miembro habilitado."
                ),
            )
        
        ahora = datetime.now(timezone.utc)
        accion = payload.accion.upper()
        
        if accion == "APROBAR":
            solicitud.estado = "APROBADO"
            solicitud.revisado_por_id = admin_user.id
            solicitud.fecha_revision = ahora
            solicitud.observaciones_admin = payload.observaciones
            solicitud.motivo_rechazo = None
            
        elif accion == "RECHAZAR":
            solicitud.estado = "RECHAZADO"
            solicitud.revisado_por_id = admin_user.id
            solicitud.fecha_revision = ahora
            solicitud.motivo_rechazo = payload.motivo_rechazo or "No cumple con las bases del Comité."
            solicitud.observaciones_admin = payload.observaciones
            
        elif accion == "LIQUIDAR":
            solicitud.estado = "LIQUIDADO"
            solicitud.liquidado_por_id = admin_user.id
            solicitud.fecha_liquidacion = ahora
            solicitud.metodo_pago = payload.metodo_pago or "Transferencia"
            solicitud.numero_cheque = payload.numero_cheque
            solicitud.banco_emisor = payload.banco or "Banco"
            if payload.observaciones:
                solicitud.observaciones_admin = (solicitud.observaciones_admin or "") + f" | Liquidación: {payload.observaciones}"
        else:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Acción '{payload.accion}' inválida.")

        await registrar_auditoria(
            db=db,
            usuario=admin_user,
            modulo="BENEFICIOS",
            accion=f"{accion}_BENEFICIO",
            recurso_tipo="SolicitudBeneficio",
            recurso_id=f"BEN-{solicitud.id:04d}",
            detalles=(
                f"Solicitud BEN-{solicitud.id:04d} ({solicitud.titulo_bono} por ${solicitud.monto_calculado:,.0f}) "
                f"procesada con acción {accion}."
                + (f" Comprobante: {solicitud.numero_cheque}" if accion == "LIQUIDAR" and solicitud.numero_cheque else "")
            ),
        )
        await db.commit()
        await db.refresh(solicitud)

        # Disparar correo de resolución (APROBAR, RECHAZAR o LIQUIDAR) al socio
        try:
            from app.services.afiliacion_service import sincronizar_smtp_desde_db
            from app.services.email_service import generar_correo_resolucion_beneficio

            socio_dest = await db.get(User, solicitud.socio_id)
            if socio_dest:
                await sincronizar_smtp_desde_db(db)
                generar_correo_resolucion_beneficio(
                    folio=f"BEN-{solicitud.id:04d}",
                    socio_nombre=socio_dest.nombre_completo,
                    socio_rut=socio_dest.rut,
                    email_destino=socio_dest.email,
                    titulo_bono=solicitud.titulo_bono,
                    monto_calculado=int(solicitud.monto_calculado),
                    accion=accion,
                    tipo_bono=solicitud.tipo_bono,
                    motivo_rechazo=solicitud.motivo_rechazo,
                    observaciones=solicitud.observaciones_admin,
                    numero_cheque=solicitud.numero_cheque,
                    enviar_smtp=True,
                )
        except Exception:
            pass

        return solicitud

    @classmethod
    async def revertir_pago(
        cls, db: AsyncSession, admin_user: User, solicitud_id: int, motivo: str
    ) -> SolicitudBeneficio:
        """Revierte un pago/liquidación de beneficio devolviéndolo a APROBADO (Listo para Pagar)."""
        motivo_limpio = (motivo or "").strip()
        if len(motivo_limpio) < 5:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Debe ingresar un motivo válido (mínimo 5 caracteres) para revertir el pago.",
            )
        solicitud = await db.get(SolicitudBeneficio, solicitud_id)
        if not solicitud:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Solicitud no encontrada.")
        if solicitud.socio_id == admin_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Por principio de probidad administrativa (Ley N° 19.754), usted no puede revertir el pago de su propia solicitud.",
            )
        if solicitud.estado != "LIQUIDADO":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Solo se puede revertir el pago de beneficios en estado Pagado / Liquidado.",
            )
        doc_ant = solicitud.numero_cheque or "S/N"
        solicitud.estado = "APROBADO"
        solicitud.numero_cheque = None
        solicitud.fecha_liquidacion = None
        solicitud.liquidado_por_id = None
        solicitud.observaciones_admin = (
            f"{solicitud.observaciones_admin or ''} | Pago revertido (doc. {doc_ant}): {motivo_limpio}"
        ).strip(" |")
        await registrar_auditoria(
            db=db,
            usuario=admin_user,
            modulo="BENEFICIOS",
            accion="REVERTIR_PAGO_BENEFICIO",
            recurso_tipo="SolicitudBeneficio",
            recurso_id=f"BEN-{solicitud.id:04d}",
            detalles=f"Pago revertido para BEN-{solicitud.id:04d} (doc. {doc_ant}). Motivo: {motivo_limpio}",
        )
        await db.commit()
        await db.refresh(solicitud)
        return solicitud

    @classmethod
    async def _generar_codigo_nomina_masiva(
        cls, db: AsyncSession, tipo_bono: str, periodo: str
    ) -> str:
        prefijo = "INV" if tipo_bono == "invierno" else ("NAV" if tipo_bono == "navidad" else "BON")
        m = re.search(r"(20\d{2})", periodo or "")
        anio = m.group(1) if m else str(date.today().year)
        seq = int(await db.scalar(select(func.count(NominaMasiva.id))) or 0) + 1
        codigo = f"MAS-{prefijo}-{anio}-{seq:03d}"
        while await db.scalar(select(NominaMasiva.id).where(NominaMasiva.codigo == codigo)):
            seq += 1
            codigo = f"MAS-{prefijo}-{anio}-{seq:03d}"
        return codigo

    @classmethod
    async def simular_nomina_masiva(
        cls, db: AsyncSession, req: SimularNominaRequest
    ) -> SimularNominaResponse:
        """
        HU-06: Simula la nómina de bonos de calendario (Invierno o Navidad),
        evaluando a todos los socios activos >= 6 meses (incluyendo roles de Directiva y Administración;
        solo excluye la cuenta técnica SUPERUSUARIO).
        """
        base_g15 = await cls.get_sueldo_base_grado_15(db)
        anio_ref = (re.search(r"(20\d{2})", req.periodo or "") or [None])[0]
        if not anio_ref:
            anio_ref = str(date.today().year)

        # Validar porcentaje (barra ajustable en Invierno y Navidad)
        if req.tipo_bono == "invierno":
            porcentaje = (
                float(req.porcentaje)
                if req.porcentaje is not None
                else await cls.get_porcentaje_invierno(db)
            )
            if not (5.0 <= porcentaje <= 20.0):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="El porcentaje del Bono de Invierno debe ubicarse entre un 5% y un 20% sobre el Grado 15.",
                )
            titulo = f"Nómina Masiva Bono de Invierno ({porcentaje}%) - {req.periodo}"
            decreto_default = req.decreto_marco or f"DEC-ALC-774/{anio_ref} (Bono Invierno Municipal)"
        elif req.tipo_bono == "navidad":
            porcentaje = (
                float(req.porcentaje)
                if req.porcentaje is not None
                else await cls.get_porcentaje_navidad(db)
            )
            if not (5.0 <= porcentaje <= 20.0):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="El porcentaje del Bono de Navidad debe fijarse entre un 5% y un 20% sobre el Grado 15.",
                )
            titulo = f"Nómina Masiva Bono de Navidad ({porcentaje}%) - {req.periodo}"
            decreto_default = req.decreto_marco or f"DEC-ALC-1290/{anio_ref} (Acuerdo Presupuestario Navidad)"
        else:
            porcentaje = float(req.porcentaje) if req.porcentaje is not None else 15.0
            titulo = f"Nómina Masiva Bono de Vacaciones - {req.periodo}"
            decreto_default = req.decreto_marco or f"DEC-ALC-080/{anio_ref}"
            
        monto_unitario = int(round(base_g15 * (porcentaje / 100.0)))
        
        # Incluir a todos los funcionarios/socios activos (SOCIO + Directiva/Admin), excluyendo solo cuenta técnica SUPERUSUARIO
        stmt_usuarios = select(User).where(
            User.is_active == True,  # noqa: E712
            User.rol != UserRole.SUPERUSUARIO,
        )
        usuarios = (await db.scalars(stmt_usuarios.order_by(User.nombre_completo.asc(), User.id.asc()))).all()
        
        items: List[SimularNominaItem] = []
        beneficiados = 0
        excluidos = 0
        correlativo_ref = 1
        
        for u in usuarios:
            cumple, meses, motivo = cls.verificar_antiguedad_socio(u)
            if cumple:
                beneficiados += 1
                items.append(
                    SimularNominaItem(
                        socio_id=u.id,
                        rut=u.rut,
                        nombre_completo=u.nombre_completo,
                        departamento=u.departamento,
                        antiguedad_texto=u.antiguedad or f"{meses} Meses",
                        antiguedad_meses=meses,
                        cumple_antiguedad=True,
                        monto=monto_unitario,
                        decreto_asociado=decreto_default,
                        decreto_digital_url=f"/docs/decretos/{req.tipo_bono}_{req.periodo.replace(' ', '_')}.pdf",
                        numero_cheque_sugerido=f"TRF-{correlativo_ref:03d}",
                        banco_nombre=(getattr(u, "banco_nombre", None) or ""),
                        numero_cuenta_bancaria=(getattr(u, "numero_cuenta_bancaria", None) or ""),
                    )
                )
                correlativo_ref += 1
            else:
                excluidos += 1
                items.append(
                    SimularNominaItem(
                        socio_id=u.id,
                        rut=u.rut,
                        nombre_completo=u.nombre_completo,
                        departamento=u.departamento,
                        antiguedad_texto=u.antiguedad or f"{meses} Meses",
                        antiguedad_meses=meses,
                        cumple_antiguedad=False,
                        motivo_exclusion=motivo,
                        monto=0,
                        decreto_asociado=None,
                        numero_cheque_sugerido=None,
                        banco_nombre=(getattr(u, "banco_nombre", None) or ""),
                        numero_cuenta_bancaria=(getattr(u, "numero_cuenta_bancaria", None) or ""),
                    )
                )
                
        total_requerido = beneficiados * monto_unitario
        from app.services.finanzas_service import FinanzasService
        estado_fin = await FinanzasService.obtener_estado_financiero(db)
        saldo_caja = int(estado_fin.get("saldo_caja_neto", 0))
        saldo_proyectado = saldo_caja - total_requerido
        
        return SimularNominaResponse(
            tipo_bono=req.tipo_bono,
            titulo=titulo,
            periodo=req.periodo,
            porcentaje_aplicado=porcentaje,
            sueldo_base_utilizado=base_g15,
            monto_unitario=monto_unitario,
            total_socios_evaluados=len(usuarios),
            total_socios_beneficiados=beneficiados,
            total_socios_excluidos=excluidos,
            monto_total_requerido=total_requerido,
            decreto_marco=decreto_default,
            incluir_directiva=True,
            saldo_caja_disponible=saldo_caja,
            saldo_proyectado=saldo_proyectado,
            fondos_suficientes=(saldo_proyectado >= 0),
            items=items,
        )

    @classmethod
    async def ejecutar_nomina_masiva(
        cls, db: AsyncSession, admin_user: User, req: EjecutarNominaRequest
    ) -> NominaMasiva:
        """
        HU-06: Emite la nómina masiva en estado PENDIENTE_PAGO lista para descarga Excel/CSV
        y pago bancario masivo. Las solicitudes individuales quedan en APROBADO (ocultas al socio
        hasta que Finanzas concilie la Cartola BancoEstado, momento en que pasan a LIQUIDADO / Pagado).
        """
        periodo_limpio = (req.periodo or "").strip()
        existente = await db.scalar(
            select(NominaMasiva).where(
                NominaMasiva.tipo_bono == req.tipo_bono,
                func.lower(NominaMasiva.periodo) == periodo_limpio.lower(),
            )
        )
        if existente:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Ya existe una nómina masiva emitida para {req.tipo_bono.capitalize()} en '{periodo_limpio}' "
                    f"({existente.codigo or f'NOM-{existente.id:04d}'}, estado: {existente.estado}). "
                    f"Si deseas generar un nuevo bono para este período, primero debes deshacer la nómina anterior "
                    f"con el botón 'Deshacer' en el listado inferior y luego volver a generarla."
                ),
            )

        base_g15 = await cls.get_sueldo_base_grado_15(db)
        monto_unitario = int(round(base_g15 * (req.porcentaje / 100.0)))
        beneficiados = [d for d in req.detalles if d.cumple_antiguedad]
        excluidos = [d for d in req.detalles if not d.cumple_antiguedad]
        if not beneficiados:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No existen socios habilitados (>= 6 meses) para emitir esta nómina masiva.",
            )

        total_monto = len(beneficiados) * monto_unitario
        from app.services.finanzas_service import FinanzasService
        estado_fin = await FinanzasService.obtener_estado_financiero(db)
        saldo_caja_antes = int(estado_fin.get("saldo_caja_neto", 0))
        saldo_proyectado = saldo_caja_antes - total_monto
        nota_deficit = (
            f" [ALERTA DÉFICIT PROYECTADO: Saldo caja anterior ${saldo_caja_antes:,.0f}, "
            f"proyectado ${saldo_proyectado:,.0f} CLP]"
            if saldo_proyectado < 0
            else ""
        )
        bono_id = await cls._resolver_bono_id(db, req.tipo_bono)
        codigo = await cls._generar_codigo_nomina_masiva(db, req.tipo_bono, periodo_limpio)
        metodo_pago = (req.metodo_pago or "Transferencia Masiva").strip()
        
        nomina = NominaMasiva(
            codigo=codigo,
            bono_id=bono_id,
            tipo_bono=req.tipo_bono,
            titulo=req.titulo,
            periodo=periodo_limpio,
            porcentaje=req.porcentaje,
            sueldo_base_utilizado=base_g15,
            monto_unitario=monto_unitario,
            total_socios_evaluados=len(req.detalles),
            total_socios_beneficiados=len(beneficiados),
            total_socios_excluidos=len(excluidos),
            monto_total_liquidado=total_monto,
            estado="PENDIENTE_PAGO",
            decreto_marco=req.decreto_marco,
            acuerdo_directorio_acta=req.acuerdo_directorio_acta or f"Acuerdo Masivo {periodo_limpio}",
            creado_por_id=admin_user.id,
        )
        db.add(nomina)
        await db.flush()  # Para obtener nomina.id
        
        ahora = datetime.now(timezone.utc)
        seq_benef = 1
        
        # Crear los detalles en PENDIENTE_PAGO y dejar SolicitudBeneficio en APROBADO (se liquida al subir Cartola en Finanzas)
        for d in req.detalles:
            ref_linea = f"{codigo}-{seq_benef:03d}" if d.cumple_antiguedad else None
            if d.cumple_antiguedad:
                seq_benef += 1
            detalle = DetalleNominaMasiva(
                nomina_id=nomina.id,
                socio_id=d.socio_id or None,
                rut=d.rut,
                nombre_completo=d.nombre_completo,
                departamento=d.departamento,
                antiguedad_texto=d.antiguedad_texto,
                antiguedad_meses=d.antiguedad_meses,
                cumple_antiguedad=d.cumple_antiguedad,
                motivo_exclusion=d.motivo_exclusion,
                monto=monto_unitario if d.cumple_antiguedad else 0,
                decreto_asociado=d.decreto_asociado or req.decreto_marco,
                decreto_digital_url=d.decreto_digital_url,
                metodo_pago=metodo_pago,
                numero_cheque=ref_linea,
                banco=(d.banco_nombre or req.banco_emisor or "Banco"),
                estado_pago="PENDIENTE_PAGO" if d.cumple_antiguedad else "EXCLUIDO",
            )
            db.add(detalle)
            
            # Registrar en SolicitudBeneficio en estado APROBADO (pendiente de pago bancario masivo)
            if d.cumple_antiguedad and d.socio_id:
                db.add(
                    SolicitudBeneficio(
                        socio_id=d.socio_id,
                        bono_id=bono_id,
                        nomina_masiva_id=nomina.id,
                        tipo_bono=req.tipo_bono,
                        titulo_bono=f"Bono de {req.tipo_bono.capitalize()} ({periodo_limpio})",
                        porcentaje_base=req.porcentaje,
                        sueldo_base_referencia=base_g15,
                        monto_calculado=monto_unitario,
                        estado="APROBADO",
                        motivo=f"Nómina masiva {codigo} ({periodo_limpio}). Respaldo: {req.decreto_marco or 'Decreto Municipal'}.",
                        documento_tipo="Decreto Alcaldicio Marco y Nómina Masiva",
                        documento_nombre=f"Nomina_{codigo}.pdf",
                        documento_url=d.decreto_digital_url,
                        decreto_numero=req.decreto_marco,
                        decreto_fecha=ahora.date(),
                        asignacion_directa=True,
                        revisado_por_id=admin_user.id,
                        fecha_revision=ahora,
                        metodo_pago=metodo_pago,
                        numero_cheque=ref_linea,
                        banco_emisor=(d.banco_nombre or req.banco_emisor or "Banco"),
                        fecha_liquidacion=None,
                        liquidado_por_id=None,
                    )
                )
                
        await registrar_auditoria(
            db=db,
            usuario=admin_user,
            modulo="BENEFICIOS",
            accion="GENERAR_NOMINA_MASIVA_POR_PAGAR",
            recurso_tipo="NominaMasiva",
            recurso_id=codigo,
            detalles=(
                f"Emitida nómina masiva {codigo} '{nomina.titulo}' ({nomina.periodo}) en estado PENDIENTE_PAGO: "
                f"{nomina.total_socios_beneficiados} socios beneficiados × ${monto_unitario:,.0f} = "
                f"${nomina.monto_total_liquidado:,.0f} CLP.{nota_deficit}"
            ),
        )
        await db.commit()
        await db.refresh(nomina)
        return nomina

    @classmethod
    async def exportar_nomina_pago_excel_csv(
        cls, db: AsyncSession, nomina_id: int
    ) -> Tuple[str, bytes]:
        """Genera archivo CSV UTF-8 BOM compatible con Excel para pago masivo bancario a los socios."""
        nomina = await db.scalar(
            select(NominaMasiva)
            .where(NominaMasiva.id == nomina_id)
            .options(selectinload(NominaMasiva.detalles))
        )
        if not nomina:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Nómina masiva no encontrada.")

        socio_ids = [d.socio_id for d in nomina.detalles if d.socio_id]
        email_map: Dict[int, str] = {}
        if socio_ids:
            rows_u = (await db.execute(select(User.id, User.email).where(User.id.in_(socio_ids)))).all()
            email_map = {int(uid): str(email or "") for uid, email in rows_u}

        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=";", lineterminator="\r\n")
        codigo = nomina.codigo or f"NOM-{nomina.id:04d}"
        writer.writerow([
            "Codigo_Lote",
            "Referencia_Pago",
            "RUN",
            "Nombre_Beneficiario",
            "Correo_Institucional",
            "Departamento",
            "Bono",
            "Periodo",
            "Porcentaje_G15",
            "Monto_CLP",
            "Banco",
            "Medio_Pago",
            "Estado_Pago",
        ])

        habilitados = [d for d in nomina.detalles if d.cumple_antiguedad]
        for idx, d in enumerate(habilitados, 1):
            writer.writerow([
                codigo,
                d.numero_cheque or f"{codigo}-{idx:03d}",
                d.rut,
                d.nombre_completo,
                email_map.get(d.socio_id, "") if d.socio_id else "",
                d.departamento or "Municipalidad de Peralillo",
                f"Bono de {nomina.tipo_bono.capitalize()}",
                nomina.periodo,
                f"{nomina.porcentaje}%",
                int(d.monto),
                d.banco or "Banco",
                d.metodo_pago or "Transferencia Masiva",
                d.estado_pago,
            ])

        writer.writerow([
            codigo,
            "TOTAL",
            "",
            f"{len(habilitados)} SOCIOS BENEFICIADOS",
            "",
            "",
            nomina.titulo,
            nomina.periodo,
            f"{nomina.porcentaje}%",
            int(nomina.monto_total_liquidado),
            "Banco",
            "LOTE MASIVO",
            nomina.estado,
        ])

        contenido = ("\ufeff" + buf.getvalue()).encode("utf-8")
        nombre = f"Nomina_Pago_Masivo_{codigo}.csv"
        return nombre, contenido

    @classmethod
    async def exportar_plantilla_cartola_nomina(
        cls, db: AsyncSession, nomina_id: int
    ) -> Tuple[str, bytes]:
        """Genera una plantilla CSV de Cartola Bancaria lista para conciliar y marcar como PAGADA la nómina."""
        nomina = await db.scalar(select(NominaMasiva).where(NominaMasiva.id == nomina_id))
        if not nomina:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Nómina masiva no encontrada.")

        codigo = nomina.codigo or f"NOM-{nomina.id:04d}"
        hoy = date.today().isoformat()
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=";", lineterminator="\r\n")
        writer.writerow(["Fecha", "Descripcion", "Numero_Documento", "Cargo"])
        writer.writerow([
            hoy,
            f"PAGO MASIVO {nomina.titulo.upper()} - LOTE {codigo}",
            codigo,
            int(nomina.monto_total_liquidado),
        ])
        contenido = ("\ufeff" + buf.getvalue()).encode("utf-8")
        return f"Plantilla_Cartola_Bancos_{codigo}.csv", contenido

    # [TEMPORAL_PRUEBAS] Quitar antes de la entrega final del proyecto
    @classmethod
    async def anular_nomina_masiva_pruebas(
        cls, db: AsyncSession, admin_user: User, nomina_id: int
    ) -> Dict[str, Any]:
        """Elimina una nómina masiva de pruebas junto a sus detalles y abonos generados."""
        nomina = await db.scalar(select(NominaMasiva).where(NominaMasiva.id == nomina_id))
        if not nomina:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Nómina masiva no encontrada.")

        codigo = nomina.codigo or f"NOM-{nomina.id:04d}"
        titulo = nomina.titulo
        monto = int(nomina.monto_total_liquidado or 0)

        await db.execute(
            delete(SolicitudBeneficio).where(SolicitudBeneficio.nomina_masiva_id == nomina.id)
        )
        await db.delete(nomina)
        await registrar_auditoria(
            db=db,
            usuario=admin_user,
            modulo="BENEFICIOS",
            accion="ANULAR_NOMINA_MASIVA_PRUEBAS",
            recurso_tipo="NominaMasiva",
            recurso_id=codigo,
            detalles=f"[TEMPORAL_PRUEBAS] Nómina masiva {codigo} ('{titulo}', ${monto:,.0f}) revertida para pruebas.",
        )
        await db.commit()
        return {"ok": True, "codigo": codigo, "titulo": titulo}

    @classmethod
    async def procesar_planilla_excel(
        cls, db: AsyncSession, csv_text: str
    ) -> List[SimularNominaItem]:
        """
        HU-06: Procesa la carga de planilla Excel / CSV con RUN, Nombres, Apellidos y Decreto Asociado.
        Asocia decretos digitalizados e identifica socios en el sistema validando antigüedad.
        """
        base_g15 = await cls.get_sueldo_base_grado_15(db)
        reader = csv.DictReader(io.StringIO(csv_text))
        
        # Mapear socios existentes por RUT normalizado
        usuarios = (await db.scalars(select(User))).all()
        usuarios_map = {
            u.rut.replace(".", "").replace("-", "").upper().strip(): u for u in usuarios
        }
        
        items_procesados: List[SimularNominaItem] = []
        correlativo_trf = 902001
        
        for row in reader:
            # Obtener datos de fila
            rut_raw = row.get("RUN") or row.get("rut") or row.get("RUT") or ""
            nombres = row.get("Nombres") or row.get("nombres") or ""
            apellidos = row.get("Apellidos") or row.get("apellidos") or ""
            nombre_completo = f"{nombres} {apellidos}".strip() or "Socio Municipal"
            decreto = row.get("Decreto") or row.get("decreto_asociado") or f"DEC-ALC-PERIODO/{date.today().year}"
            
            rut_norm = rut_raw.replace(".", "").replace("-", "").upper().strip()
            user = usuarios_map.get(rut_norm)
            
            if user:
                cumple, meses, motivo = cls.verificar_antiguedad_socio(user)
                monto = int(round(base_g15 * 0.15)) if cumple else 0
                items_procesados.append(
                    SimularNominaItem(
                        socio_id=user.id,
                        rut=user.rut,
                        nombre_completo=user.nombre_completo,
                        departamento=user.departamento,
                        antiguedad_texto=user.antiguedad or f"{meses} Meses",
                        antiguedad_meses=meses,
                        cumple_antiguedad=cumple,
                        motivo_exclusion=None if cumple else motivo,
                        monto=monto,
                        decreto_asociado=decreto,
                        decreto_digital_url=f"/docs/decretos/{rut_norm}_{decreto.replace('/', '_')}.pdf",
                        numero_cheque_sugerido=f"TRF-{correlativo_trf}" if cumple else None,
                    )
                )
                if cumple:
                    correlativo_trf += 1
            else:
                # Socio informado en planilla pero no registrado en BD: se reporta con alerta
                items_procesados.append(
                    SimularNominaItem(
                        socio_id=0,
                        rut=rut_raw,
                        nombre_completo=nombre_completo,
                        departamento="Personal Externo / Sin Ficha",
                        antiguedad_texto="No registra ficha",
                        antiguedad_meses=0,
                        cumple_antiguedad=False,
                        motivo_exclusion="RUT no figura registrado en el padrón de socios del Comité.",
                        monto=0,
                        decreto_asociado=decreto,
                        decreto_digital_url=f"/docs/decretos/{rut_norm}_{decreto.replace('/', '_')}.pdf",
                        numero_cheque_sugerido=None,
                    )
                )
                
        return items_procesados
