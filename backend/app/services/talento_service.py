"""Servicio de negocio del Módulo Vecino y Nuevo Talento — Trabaja con Nosotros (Ley N° 21.015)."""
import asyncio
import base64
import hashlib
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer, selectinload

from app.core.config import settings
from app.models.audit import AuditLog
from app.models.beneficios import ParametroSistema
from app.models.talento import (
    CompetenciaCatalogo,
    CursoPerfeccionamiento,
    DocumentoCvTalento,
    EducacionTalento,
    EstadoPostulacionTalento,
    ExperienciaLaboralTalento,
    OfertaLaboral,
    PerfilTalentoVecino,
    PostulacionTalentoHistorial,
)
from app.models.user import User
from app.schemas.afiliacion import formatear_run
from app.schemas.talento import (
    CompetenciaOut,
    CvCheckIn,
    CvCheckOut,
    HistorialPostulacionOut,
    OfertaLaboralIn,
    OfertaLaboralOut,
    PostulacionTalentoIn,
    PostulacionTalentoOut,
)
from app.services.afiliacion_service import sincronizar_smtp_desde_db
from app.services.email_service import (
    MAX_CV_SMTP_ATTACHMENT_BYTES,
    generar_correos_postulacion_talento,
    obtener_estado_smtp_runtime,
)
from app.services.talento_limites_service import TalentoPoliticaLimites

logger = logging.getLogger("uvicorn.error")

JORNADA_LABELS = {
    "completa": "Jornada Completa (44 hrs)",
    "parcial": "Jornada Parcial",
    "turnos": "Sistema de Turnos",
}

MODALIDAD_LABELS = {
    "presencial": "Presencial",
    "hibrida": "Híbrida",
    "teletrabajo": "Teletrabajo",
}

COMPETENCIAS_SEMILLA: List[Dict[str, str]] = [
    # Gestión y Administración
    {"nombre": "Atención Ciudadana y Público", "categoria": "Gestión Municipal"},
    {"nombre": "Gestión Administrativa", "categoria": "Gestión Municipal"},
    {"nombre": "Contabilidad y Finanzas Públicas", "categoria": "Gestión Municipal"},
    {"nombre": "Compras Públicas (Mercado Público)", "categoria": "Gestión Municipal"},
    {"nombre": "Gestión de Proyectos Sociales", "categoria": "Gestión Municipal"},
    {"nombre": "Recursos Humanos y Remuneraciones", "categoria": "Gestión Municipal"},
    {"nombre": "Secretariado y Archivo Documental", "categoria": "Gestión Municipal"},
    {"nombre": "Derecho Administrativo / Jurídico", "categoria": "Gestión Municipal"},
    # Tecnología y Herramientas Digitales
    {"nombre": "Microsoft Excel Avanzado", "categoria": "Digital y TI"},
    {"nombre": "Ofimática (Word, PowerPoint, Correo)", "categoria": "Digital y TI"},
    {"nombre": "Soporte Técnico y Redes", "categoria": "Digital y TI"},
    {"nombre": "Desarrollo de Software / Web", "categoria": "Digital y TI"},
    {"nombre": "Bases de Datos (SQL / PostgreSQL)", "categoria": "Digital y TI"},
    {"nombre": "Diseño Gráfico y Comunicaciones", "categoria": "Digital y TI"},
    # Salud, Educación y Social
    {"nombre": "Trabajo Social / DIDECO", "categoria": "Social y Salud"},
    {"nombre": "Enfermería / TENS / Salud Primaria", "categoria": "Social y Salud"},
    {"nombre": "Primeros Auxilios y Prevención de Riesgos", "categoria": "Social y Salud"},
    {"nombre": "Pedagogía y Educación Parvularia", "categoria": "Social y Salud"},
    {"nombre": "Psicología Comunitaria", "categoria": "Social y Salud"},
    # Operaciones y Oficios
    {"nombre": "Licencia de Conducir Clase B", "categoria": "Operaciones y Oficios"},
    {"nombre": "Licencia Profesional Clase A", "categoria": "Operaciones y Oficios"},
    {"nombre": "Electricidad y Mantención General", "categoria": "Operaciones y Oficios"},
    {"nombre": "Obras Civiles y Construcción", "categoria": "Operaciones y Oficios"},
    {"nombre": "Áreas Verdes y Agricultura", "categoria": "Operaciones y Oficios"},
]


def calcular_sha256_bytes(raw_bytes: bytes) -> str:
    """Calcula el hash SHA-256 hexadecimal (64 caracteres) para deduplicación de CVs."""
    return hashlib.sha256(raw_bytes).hexdigest()


def _decodificar_cv_base64(raw_data: Optional[str]) -> Optional[bytes]:
    if not raw_data:
        return None
    contenido = raw_data.strip()
    if "," in contenido and contenido.startswith("data:"):
        contenido = contenido.split(",", 1)[1]
    try:
        return base64.b64decode(contenido)
    except Exception:
        return None


def _estimar_bytes_desde_len_base64(b64_len: Optional[int]) -> Optional[int]:
    if not b64_len or b64_len <= 0:
        return None
    # Descontar aprox. cabecera data:...;base64, (~30 bytes) si aplica
    util = max(0, b64_len - 30)
    return max(1, (util * 3) // 4)


def _despachar_correos_talento_en_segundo_plano(kwargs: Dict[str, Any]) -> None:
    """Ejecuta el envío de correos de postulación en hilo de fondo sin bloquear la respuesta HTTP."""
    folio = kwargs.get("folio", "SIN-FOLIO")
    try:
        generar_correos_postulacion_talento(**kwargs)
    except Exception as exc:
        logger.warning("Fallo en despacho en segundo plano de correos para %s: %s", folio, exc)


def _historial_to_out(h: PostulacionTalentoHistorial) -> HistorialPostulacionOut:
    doc = h.documento_cv
    return HistorialPostulacionOut(
        id=h.id,
        folio=h.folio,
        fechaIngreso=h.created_at,
        ofertaId=h.oferta_id,
        ofertaTitulo=h.oferta_titulo,
        tipoEvento=h.tipo_evento,
        estado=h.estado,
        cvReutilizado=bool(h.cv_reutilizado),
        cvFilename=doc.filename if doc else None,
        cvTamanoBytes=doc.tamano_bytes if doc else None,
        tieneCv=bool(doc is not None),
        rentaEsperadaClp=h.renta_esperada_clp,
        jornadaDeseada=h.jornada_deseada,
        modalidadDeseada=h.modalidad_deseada,
    )


def _perfil_to_out(
    p: PerfilTalentoVecino,
    notificaciones: Optional[Dict[str, Any]] = None,
    mensaje: str = "",
    tiene_cv: Optional[bool] = None,
    cv_tamano_bytes: Optional[int] = None,
    folio_override: Optional[str] = None,
    perfil_actualizado: bool = False,
    tipo_evento: Optional[str] = None,
    cv_reutilizado: bool = False,
) -> PostulacionTalentoOut:
    historial_rows = list(p.historial_postulaciones or [])
    docs_rows = list(p.documentos_cv or [])
    ultimo_hist = historial_rows[0] if historial_rows else None
    ultimo_doc = ultimo_hist.documento_cv if (ultimo_hist and ultimo_hist.documento_cv) else (docs_rows[-1] if docs_rows else None)

    cv_tam = cv_tamano_bytes
    if cv_tam is None and ultimo_doc is not None and ultimo_doc.tamano_bytes:
        cv_tam = ultimo_doc.tamano_bytes

    cv_presente = tiene_cv if tiene_cv is not None else bool(p.cv_filename or ultimo_doc is not None)
    tipo_ev_final = tipo_evento or (ultimo_hist.tipo_evento if ultimo_hist else ("POSTULACION_OFERTA" if p.oferta_id else "POSTULACION_ESPONTANEA"))

    return PostulacionTalentoOut(
        id=p.id,
        folio=folio_override or p.folio,
        estado=p.estado,
        fechaIngreso=ultimo_hist.created_at if ultimo_hist else p.created_at,
        nombreCompleto=p.nombre_completo,
        run=formatear_run(p.run),
        email=p.email,
        telefono=p.telefono,
        direccion=p.direccion,
        comuna=p.comuna,
        resumenProfesional=p.resumen_profesional,
        rentaEsperadaClp=p.renta_esperada_clp,
        jornadaDeseada=p.jornada_deseada,
        modalidadDeseada=p.modalidad_deseada,
        poseeDiscapacidadLey21015=bool(p.posee_discapacidad_ley_21015),
        credencialRndSenadis=p.credencial_rnd_senadis,
        cvFilename=p.cv_filename or (ultimo_doc.filename if ultimo_doc else None),
        cvTamanoBytes=cv_tam,
        tieneCv=cv_presente,
        ofertaId=p.oferta_id,
        ofertaTitulo=p.oferta_titulo,
        perfilActualizado=perfil_actualizado,
        tipoEvento=tipo_ev_final,
        cvReutilizado=cv_reutilizado,
        totalPostulaciones=max(1, len(historial_rows)) if historial_rows else 1,
        documentosCvCount=len(docs_rows),
        historial=[_historial_to_out(h) for h in historial_rows],
        competencias=[
            CompetenciaOut(id=c.id, nombre=c.nombre, categoria=c.categoria)
            for c in (p.competencias or [])
        ],
        educaciones=[
            {
                "id": e.id,
                "institucion": e.institucion,
                "titulo": e.titulo,
                "nivelEducacional": e.nivel_educacional,
                "estadoEstudios": e.estado_estudios,
                "anioInicio": e.anio_inicio,
                "anioTermino": e.anio_termino,
            }
            for e in (p.educaciones or [])
        ],
        experiencias=[
            {
                "id": ex.id,
                "empresa": ex.empresa,
                "cargo": ex.cargo,
                "anioInicio": ex.anio_inicio,
                "anioTermino": ex.anio_termino,
                "actualmenteTrabajando": ex.actualmente_trabajando,
                "funciones": ex.funciones or "",
            }
            for ex in (p.experiencias or [])
        ],
        cursos=[
            {
                "id": cu.id,
                "nombreCurso": cu.nombre_curso,
                "institucion": cu.institucion,
                "horas": cu.horas,
                "anio": cu.anio,
            }
            for cu in (p.cursos or [])
        ],
        notificaciones=notificaciones,
        mensaje=mensaje,
    )


class TalentoService:
    """Orquestador de lógica de negocio para Vecino y Nuevo Talento (Trabaja con Nosotros)."""

    @staticmethod
    async def listar_competencias(db: AsyncSession) -> List[CompetenciaOut]:
        items = (
            await db.scalars(
                select(CompetenciaCatalogo)
                .where(CompetenciaCatalogo.activa == True)  # noqa: E712
                .order_by(CompetenciaCatalogo.categoria.asc(), CompetenciaCatalogo.nombre.asc())
            )
        ).all()

        if not items:
            for comp in COMPETENCIAS_SEMILLA:
                db.add(
                    CompetenciaCatalogo(
                        nombre=comp["nombre"],
                        categoria=comp["categoria"],
                        activa=True,
                    )
                )
            await db.commit()
            items = (
                await db.scalars(
                    select(CompetenciaCatalogo)
                    .where(CompetenciaCatalogo.activa == True)  # noqa: E712
                    .order_by(CompetenciaCatalogo.categoria.asc(), CompetenciaCatalogo.nombre.asc())
                )
            ).all()

        return [CompetenciaOut(id=c.id, nombre=c.nombre, categoria=c.categoria) for c in items]

    @staticmethod
    async def _resolver_email_institucional(db: AsyncSession) -> str:
        """Determina el correo institucional receptor (RRHH / Comité) para recibir las postulaciones."""
        try:
            param_talento = await db.scalar(
                select(ParametroSistema).where(ParametroSistema.clave == "EMAIL_TRABAJA_CON_NOSOTROS")
            )
            if param_talento and (param_talento.valor or "").strip():
                return param_talento.valor.strip()
        except Exception:
            pass

        estado_smtp = obtener_estado_smtp_runtime()
        smtp_user = (estado_smtp.get("user") or "").strip()
        if smtp_user and "@" in smtp_user:
            return smtp_user
        return (settings.SMTP_FROM_EMAIL or "bienestar@mperalillo.cl").strip()

    @staticmethod
    async def verificar_cv_por_hash(db: AsyncSession, payload: CvCheckIn) -> CvCheckOut:
        """Verifica si un RUN ya tiene este mismo archivo CV (SHA-256) registrado para evitar re-subirlo."""
        perfil_id = await db.scalar(
            select(PerfilTalentoVecino.id)
            .where(PerfilTalentoVecino.run == payload.run)
            .order_by(PerfilTalentoVecino.id.asc())
        )
        if not perfil_id:
            return CvCheckOut(perfilExiste=False, cvYaRegistrado=False)

        doc = (
            await db.execute(
                select(
                    DocumentoCvTalento.filename,
                    DocumentoCvTalento.tamano_bytes,
                ).where(
                    DocumentoCvTalento.perfil_id == perfil_id,
                    DocumentoCvTalento.sha256_hash == payload.sha256,
                )
            )
        ).first()
        if not doc:
            return CvCheckOut(
                perfilExiste=True,
                cvYaRegistrado=False,
                mensaje="Se detectó tu perfil existente; este CV se guardará como una nueva versión en tu historial.",
            )
        return CvCheckOut(
            perfilExiste=True,
            cvYaRegistrado=True,
            cvFilename=doc.filename,
            cvTamanoBytes=doc.tamano_bytes,
            mensaje="Este mismo archivo CV ya está registrado en tu perfil y se reutilizará sin volver a subirlo.",
        )

    @staticmethod
    async def _cargar_perfil_por_run(db: AsyncSession, run_norm: str) -> Optional[PerfilTalentoVecino]:
        """Obtiene el perfil único asociado a un RUN sin traer el blob Base64 del CV."""
        return await db.scalar(
            select(PerfilTalentoVecino)
            .options(
                defer(PerfilTalentoVecino.cv_data_base64),
                selectinload(PerfilTalentoVecino.educaciones),
                selectinload(PerfilTalentoVecino.experiencias),
                selectinload(PerfilTalentoVecino.cursos),
                selectinload(PerfilTalentoVecino.competencias),
            )
            .where(PerfilTalentoVecino.run == run_norm)
            .order_by(PerfilTalentoVecino.id.asc())
        )

    @staticmethod
    async def _generar_folio_unico(db: AsyncSession) -> str:
        anio = datetime.now(timezone.utc).year
        total_hist = await db.scalar(select(func.count(PostulacionTalentoHistorial.id))) or 0
        total_perf = await db.scalar(select(func.count(PerfilTalentoVecino.id))) or 0
        seq = max(total_hist, total_perf) + 1
        folio = f"TAL-{anio}-{seq:05d}"
        while (
            await db.scalar(select(PostulacionTalentoHistorial.id).where(PostulacionTalentoHistorial.folio == folio))
            or await db.scalar(select(PerfilTalentoVecino.id).where(PerfilTalentoVecino.folio == folio))
        ):
            seq += 1
            folio = f"TAL-{anio}-{seq:05d}"
        return folio

    @staticmethod
    async def crear_postulacion(
        db: AsyncSession,
        payload: PostulacionTalentoIn,
        ip_origen: str = "127.0.0.1",
        background_tasks: Optional[BackgroundTasks] = None,
        cv_bytes_override: Optional[bytes] = None,
    ) -> PostulacionTalentoOut:
        oferta_obj: Optional[OfertaLaboral] = None
        oferta_label: Optional[str] = None
        if payload.ofertaId:
            oferta_obj = await db.scalar(
                select(OfertaLaboral).where(
                    OfertaLaboral.id == payload.ofertaId,
                    OfertaLaboral.activa == True,  # noqa: E712
                )
            )
            if not oferta_obj:
                raise HTTPException(
                    status_code=404,
                    detail="La oferta laboral seleccionada ya no se encuentra disponible.",
                )
            oferta_label = f"{oferta_obj.codigo} — {oferta_obj.titulo}"[:180]

        # 1. Buscar perfil único por RUN y validar políticas de límites (3FN + anti-duplicación)
        perfil_existente = await TalentoService._cargar_perfil_por_run(db, payload.run)
        tipo_evento = await TalentoPoliticaLimites.validar_y_clasificar(
            db,
            perfil_existente=perfil_existente,
            oferta_id=oferta_obj.id if oferta_obj else None,
            ip_origen=ip_origen,
        )

        folio = await TalentoService._generar_folio_unico(db)

        competencias_objs: List[CompetenciaCatalogo] = []
        if payload.competenciaIds:
            competencias_objs = list(
                (
                    await db.scalars(
                        select(CompetenciaCatalogo).where(
                            CompetenciaCatalogo.id.in_(payload.competenciaIds)
                        )
                    )
                ).all()
            )

        educaciones_objs = [
            EducacionTalento(
                institucion=edu.institucion.strip(),
                titulo=edu.titulo.strip(),
                nivel_educacional=edu.nivelEducacional.strip(),
                estado_estudios=edu.estadoEstudios.strip(),
                anio_inicio=edu.anioInicio,
                anio_termino=edu.anioTermino,
            )
            for edu in payload.educaciones
        ]

        experiencias_objs = [
            ExperienciaLaboralTalento(
                empresa=exp.empresa.strip(),
                cargo=exp.cargo.strip(),
                anio_inicio=exp.anioInicio,
                anio_termino=None if exp.actualmenteTrabajando else exp.anioTermino,
                actualmente_trabajando=exp.actualmenteTrabajando,
                funciones=(exp.funciones or "").strip() or None,
            )
            for exp in payload.experiencias
        ]

        cursos_objs = [
            CursoPerfeccionamiento(
                nombre_curso=cur.nombreCurso.strip(),
                institucion=cur.institucion.strip(),
                horas=cur.horas,
                anio=cur.anio,
            )
            for cur in payload.cursos
        ]

        # 2. Resolver CV con deduplicación SHA-256 (sin duplicar archivos idénticos en BD ni red)
        cv_bytes: Optional[bytes] = (
            cv_bytes_override
            if cv_bytes_override is not None
            else _decodificar_cv_base64(payload.cvDataBase64)
        )
        doc_cv_existente: Optional[DocumentoCvTalento] = None
        cv_reutilizado = False
        cv_sha256: Optional[str] = None

        if payload.cvSha256Reutilizado and not cv_bytes:
            if not perfil_existente:
                raise HTTPException(
                    status_code=400,
                    detail="No existe un perfil previo para reutilizar el CV. Adjunta el archivo para continuar.",
                )
            doc_cv_existente = await db.scalar(
                select(DocumentoCvTalento).where(
                    DocumentoCvTalento.perfil_id == perfil_existente.id,
                    DocumentoCvTalento.sha256_hash == payload.cvSha256Reutilizado,
                )
            )
            if not doc_cv_existente:
                raise HTTPException(
                    status_code=400,
                    detail="El archivo CV referenciado no se encontró en tu perfil. Adjúntalo nuevamente.",
                )
            cv_reutilizado = True
            cv_sha256 = doc_cv_existente.sha256_hash
            cv_bytes = _decodificar_cv_base64(doc_cv_existente.data_base64)
        elif cv_bytes:
            cv_sha256 = calcular_sha256_bytes(cv_bytes)
            if perfil_existente is not None:
                doc_cv_existente = await db.scalar(
                    select(DocumentoCvTalento).where(
                        DocumentoCvTalento.perfil_id == perfil_existente.id,
                        DocumentoCvTalento.sha256_hash == cv_sha256,
                    )
                )
                if doc_cv_existente is not None:
                    cv_reutilizado = True

        cv_filename_final = (
            doc_cv_existente.filename
            if doc_cv_existente is not None
            else ((payload.cvFilename or "").strip() or None)
        )
        cv_content_type_final = (
            doc_cv_existente.content_type
            if doc_cv_existente is not None
            else ((payload.cvContentType or "").strip() or "application/pdf")
        )
        cv_b64_nuevo: Optional[str] = None
        if cv_bytes and doc_cv_existente is None:
            cv_b64_nuevo = payload.cvDataBase64 or base64.b64encode(cv_bytes).decode("ascii")

        # 3. Crear o actualizar el Perfil Único por RUN
        perfil_actualizado = perfil_existente is not None
        if perfil_existente is not None:
            perfil = perfil_existente
            perfil.folio = folio
            perfil.nombre_completo = payload.nombreCompleto.strip()
            perfil.email = payload.email
            perfil.telefono = payload.telefono.strip()
            perfil.direccion = payload.direccion.strip()
            perfil.comuna = payload.comuna.strip()
            perfil.resumen_profesional = payload.resumenProfesional.strip()
            perfil.renta_esperada_clp = payload.rentaEsperadaClp
            perfil.jornada_deseada = payload.jornadaDeseada
            perfil.modalidad_deseada = payload.modalidadDeseada
            perfil.posee_discapacidad_ley_21015 = payload.poseeDiscapacidadLey21015
            perfil.credencial_rnd_senadis = (payload.credencialRndSenadis or "").strip() or None
            perfil.acepta_tratamiento_datos = payload.aceptaTratamientoDatos
            perfil.estado = EstadoPostulacionTalento.RECIBIDA.value
            perfil.oferta_id = oferta_obj.id if oferta_obj else None
            perfil.oferta_titulo = oferta_label
            if cv_filename_final:
                perfil.cv_filename = cv_filename_final
                perfil.cv_content_type = cv_content_type_final
            if cv_b64_nuevo is not None:
                perfil.cv_data_base64 = cv_b64_nuevo
            if competencias_objs:
                perfil.competencias = competencias_objs
            if educaciones_objs:
                perfil.educaciones = educaciones_objs
            if experiencias_objs:
                perfil.experiencias = experiencias_objs
            if cursos_objs:
                perfil.cursos = cursos_objs
            db.add(perfil)
            await db.flush()
        else:
            perfil = PerfilTalentoVecino(
                folio=folio,
                nombre_completo=payload.nombreCompleto.strip(),
                run=payload.run,
                email=payload.email,
                telefono=payload.telefono.strip(),
                direccion=payload.direccion.strip(),
                comuna=payload.comuna.strip(),
                resumen_profesional=payload.resumenProfesional.strip(),
                renta_esperada_clp=payload.rentaEsperadaClp,
                jornada_deseada=payload.jornadaDeseada,
                modalidad_deseada=payload.modalidadDeseada,
                posee_discapacidad_ley_21015=payload.poseeDiscapacidadLey21015,
                credencial_rnd_senadis=(payload.credencialRndSenadis or "").strip() or None,
                acepta_tratamiento_datos=payload.aceptaTratamientoDatos,
                cv_filename=cv_filename_final,
                cv_content_type=cv_content_type_final if cv_filename_final else None,
                cv_data_base64=cv_b64_nuevo,
                estado=EstadoPostulacionTalento.RECIBIDA.value,
                oferta_id=oferta_obj.id if oferta_obj else None,
                oferta_titulo=oferta_label,
                competencias=competencias_objs,
                educaciones=educaciones_objs,
                experiencias=experiencias_objs,
                cursos=cursos_objs,
            )
            db.add(perfil)
            await db.flush()

        perfil_id = perfil.id

        # 4. Guardar documento CV único (solo si es nuevo para este perfil)
        doc_cv_final = doc_cv_existente
        if doc_cv_final is None and cv_bytes and cv_sha256 and cv_filename_final and cv_b64_nuevo:
            doc_cv_final = DocumentoCvTalento(
                perfil_id=perfil_id,
                sha256_hash=cv_sha256,
                filename=cv_filename_final,
                content_type=cv_content_type_final,
                tamano_bytes=len(cv_bytes),
                data_base64=cv_b64_nuevo,
            )
            db.add(doc_cv_final)
            await db.flush()

        # 5. Anexar entrada trazable en el historial del perfil
        db.add(
            PostulacionTalentoHistorial(
                folio=folio,
                perfil_id=perfil_id,
                oferta_id=oferta_obj.id if oferta_obj else None,
                oferta_titulo=oferta_label,
                documento_cv_id=doc_cv_final.id if doc_cv_final else None,
                tipo_evento=tipo_evento,
                estado=EstadoPostulacionTalento.RECIBIDA.value,
                cv_reutilizado=cv_reutilizado,
                resumen_profesional=perfil.resumen_profesional,
                renta_esperada_clp=perfil.renta_esperada_clp,
                jornada_deseada=perfil.jornada_deseada,
                modalidad_deseada=perfil.modalidad_deseada,
                ip_origen=ip_origen,
            )
        )

        # Sincronizar parámetros SMTP y resolver correo receptor antes de cerrar la transacción
        await sincronizar_smtp_desde_db(db)
        email_institucion = await TalentoService._resolver_email_institucional(db)

        nota_perfil = "anexada al perfil existente" if perfil_actualizado else "nuevo perfil creado"
        nota_cv = " (CV reutilizado por SHA-256)" if cv_reutilizado else ""
        db.add(
            AuditLog(
                usuario_nombre=perfil.nombre_completo,
                usuario_rut=formatear_run(perfil.run),
                usuario_rol="postulante_vecino",
                modulo="TALENTO",
                accion="INGRESO_POSTULACION_TRABAJA_CON_NOSOTROS",
                recurso_tipo="PerfilTalentoVecino",
                recurso_id=folio,
                detalles=(
                    f"Postulación {folio} [{tipo_evento}] ({nota_perfil}{nota_cv}) de "
                    f"{perfil.nombre_completo} ({perfil.email})"
                    + (f" para oferta {oferta_label}." if oferta_label else " (postulación espontánea).")
                    + f" Correos derivados a postulante ({perfil.email}) e institución ({email_institucion})."
                ),
                ip_origen=ip_origen,
            )
        )
        await db.commit()

        perfil_cargado = await TalentoService._cargar_perfil_completo(db, perfil_id)

        cv_size_bytes = doc_cv_final.tamano_bytes if doc_cv_final else (len(cv_bytes) if cv_bytes else None)
        comp_actuales = list(perfil_cargado.competencias or [])
        edu_actuales = list(perfil_cargado.educaciones or [])
        exp_actuales = list(perfil_cargado.experiencias or [])
        cur_actuales = list(perfil_cargado.cursos or [])

        competencias_txt = (
            ", ".join(c.nombre for c in comp_actuales) if comp_actuales else "Sin competencias seleccionadas"
        )
        edu_txt = (
            "; ".join(f"{e.titulo} — {e.institucion} ({e.estado_estudios})" for e in edu_actuales)
            if edu_actuales
            else "No informada"
        )
        exp_txt = (
            "; ".join(
                f"{ex.cargo} en {ex.empresa} ({ex.anio_inicio or '?'}-{'Actual' if ex.actualmente_trabajando else (ex.anio_termino or '?')})"
                for ex in exp_actuales
            )
            if exp_actuales
            else "No informada"
        )
        cur_txt = (
            "; ".join(f"{cu.nombre_curso} ({cu.institucion})" for cu in cur_actuales)
            if cur_actuales
            else "No informados"
        )

        email_kwargs: Dict[str, Any] = {
            "folio": folio,
            "nombre_completo": perfil_cargado.nombre_completo,
            "run_formateado": formatear_run(perfil_cargado.run),
            "email_postulante": perfil_cargado.email,
            "email_institucion": email_institucion,
            "telefono": perfil_cargado.telefono,
            "direccion": perfil_cargado.direccion,
            "comuna": perfil_cargado.comuna,
            "resumen_profesional": perfil_cargado.resumen_profesional,
            "renta_esperada_clp": perfil_cargado.renta_esperada_clp,
            "jornada_label": JORNADA_LABELS.get(perfil_cargado.jornada_deseada, perfil_cargado.jornada_deseada),
            "modalidad_label": MODALIDAD_LABELS.get(perfil_cargado.modalidad_deseada, perfil_cargado.modalidad_deseada),
            "competencias_texto": competencias_txt,
            "educacion_resumen": edu_txt,
            "experiencia_resumen": exp_txt,
            "cursos_resumen": cur_txt,
            "cv_filename": cv_filename_final,
            "cv_bytes": cv_bytes,
            "cv_content_type": cv_content_type_final,
            "posee_discapacidad": perfil_cargado.posee_discapacidad_ley_21015,
            "credencial_rnd": perfil_cargado.credencial_rnd_senadis,
            "oferta_label": oferta_label,
            "enviar_smtp": True,
        }

        if background_tasks is not None:
            background_tasks.add_task(_despachar_correos_talento_en_segundo_plano, email_kwargs)
            cv_en_plataforma = bool(cv_size_bytes and cv_size_bytes > MAX_CV_SMTP_ATTACHMENT_BYTES)
            notificaciones = {
                "postulante": {
                    "destinatario": perfil_cargado.email,
                    "enviadoSmtp": True,
                    "enSegundoPlano": True,
                    "errorSmtp": None,
                },
                "institucion": {
                    "destinatario": email_institucion,
                    "enviadoSmtp": True,
                    "enSegundoPlano": True,
                    "errorSmtp": None,
                    "cvAdjunto": bool(cv_filename_final and cv_bytes and not cv_en_plataforma),
                    "cvEnPlataforma": cv_en_plataforma,
                },
            }
        else:
            try:
                notificaciones = await asyncio.to_thread(
                    generar_correos_postulacion_talento,
                    **email_kwargs,
                )
            except Exception as exc:
                logger.warning("Postulación %s guardada en BD, pero falló el despacho de correos: %s", folio, exc)
                notificaciones = {
                    "postulante": {
                        "destinatario": perfil_cargado.email,
                        "enviadoSmtp": False,
                        "errorSmtp": str(exc),
                    },
                    "institucion": {
                        "destinatario": email_institucion,
                        "enviadoSmtp": False,
                        "errorSmtp": str(exc),
                        "cvAdjunto": bool(cv_filename_final and cv_bytes),
                    },
                }

        prefijo_msg = (
            f"¡Postulación {folio} anexada a tu perfil existente!"
            if perfil_actualizado
            else f"¡Postulación {folio} registrada con éxito!"
        )
        extra_cv = " Reutilizamos tu CV previamente guardado sin duplicarlo." if cv_reutilizado else ""

        return _perfil_to_out(
            perfil_cargado,
            notificaciones=notificaciones,
            mensaje=(
                f"{prefijo_msg}{extra_cv} Estamos enviando tu comprobante a "
                f"{perfil_cargado.email} y notificando a Gestión de Personas ({email_institucion})."
            ),
            tiene_cv=bool(cv_filename_final and (doc_cv_final or cv_bytes)),
            cv_tamano_bytes=cv_size_bytes,
            folio_override=folio,
            perfil_actualizado=perfil_actualizado,
            tipo_evento=tipo_evento,
            cv_reutilizado=cv_reutilizado,
        )

    @staticmethod
    async def _cargar_perfil_completo(db: AsyncSession, perfil_id: int) -> PerfilTalentoVecino:
        """Recarga un PerfilTalentoVecino con todas sus relaciones 3FN sin traer blobs Base64."""
        perfil = await db.scalar(
            select(PerfilTalentoVecino)
            .options(
                defer(PerfilTalentoVecino.cv_data_base64),
                selectinload(PerfilTalentoVecino.educaciones),
                selectinload(PerfilTalentoVecino.experiencias),
                selectinload(PerfilTalentoVecino.cursos),
                selectinload(PerfilTalentoVecino.competencias),
                selectinload(PerfilTalentoVecino.documentos_cv).defer(DocumentoCvTalento.data_base64),
                selectinload(PerfilTalentoVecino.historial_postulaciones)
                .selectinload(PostulacionTalentoHistorial.documento_cv)
                .defer(DocumentoCvTalento.data_base64),
            )
            .where(PerfilTalentoVecino.id == perfil_id)
            .execution_options(populate_existing=True)
        )
        if not perfil:
            raise HTTPException(status_code=404, detail="Postulación no encontrada tras persistencia.")
        return perfil

    @staticmethod
    async def listar_postulaciones(
        db: AsyncSession,
        q: Optional[str] = None,
        jornada: Optional[str] = None,
        modalidad: Optional[str] = None,
        solo_ley_21015: bool = False,
        oferta_id: Optional[int] = None,
    ) -> List[PostulacionTalentoOut]:
        stmt = (
            select(
                PerfilTalentoVecino,
                func.length(PerfilTalentoVecino.cv_data_base64).label("cv_b64_len"),
            )
            .options(
                defer(PerfilTalentoVecino.cv_data_base64),
                selectinload(PerfilTalentoVecino.educaciones),
                selectinload(PerfilTalentoVecino.experiencias),
                selectinload(PerfilTalentoVecino.cursos),
                selectinload(PerfilTalentoVecino.competencias),
                selectinload(PerfilTalentoVecino.documentos_cv).defer(DocumentoCvTalento.data_base64),
                selectinload(PerfilTalentoVecino.historial_postulaciones)
                .selectinload(PostulacionTalentoHistorial.documento_cv)
                .defer(DocumentoCvTalento.data_base64),
            )
            .order_by(PerfilTalentoVecino.updated_at.desc(), PerfilTalentoVecino.created_at.desc())
            .execution_options(populate_existing=True)
        )
        if jornada:
            stmt = stmt.where(PerfilTalentoVecino.jornada_deseada == jornada)
        if modalidad:
            stmt = stmt.where(PerfilTalentoVecino.modalidad_deseada == modalidad)
        if solo_ley_21015:
            stmt = stmt.where(PerfilTalentoVecino.posee_discapacidad_ley_21015 == True)  # noqa: E712
        if oferta_id is not None:
            subq = select(PostulacionTalentoHistorial.perfil_id).where(
                PostulacionTalentoHistorial.oferta_id == oferta_id
            )
            stmt = stmt.where(
                or_(
                    PerfilTalentoVecino.oferta_id == oferta_id,
                    PerfilTalentoVecino.id.in_(subq),
                )
            )

        result_rows = (await db.execute(stmt)).all()
        if q and q.strip():
            needle = q.strip().lower()
            result_rows = [
                (p, b64_len)
                for p, b64_len in result_rows
                if needle in (p.nombre_completo or "").lower()
                or needle in (p.run or "").lower()
                or needle in (p.email or "").lower()
                or needle in (p.folio or "").lower()
                or needle in (p.resumen_profesional or "").lower()
                or any(needle in h.folio.lower() for h in (p.historial_postulaciones or []))
                or any(needle in c.nombre.lower() for c in (p.competencias or []))
            ]
        return [
            _perfil_to_out(
                p,
                tiene_cv=bool((p.cv_filename and b64_len) or (p.documentos_cv and len(p.documentos_cv) > 0)),
                cv_tamano_bytes=_estimar_bytes_desde_len_base64(b64_len),
            )
            for p, b64_len in result_rows
        ]

    @staticmethod
    async def obtener_cv_descarga(db: AsyncSession, folio: str) -> Tuple[str, str, bytes]:
        """Resuelve primero el CV exacto del folio en `postulaciones_talento_historial`, con fallback al perfil."""
        row_hist = (
            await db.execute(
                select(
                    DocumentoCvTalento.filename,
                    DocumentoCvTalento.content_type,
                    DocumentoCvTalento.data_base64,
                )
                .join(
                    PostulacionTalentoHistorial,
                    PostulacionTalentoHistorial.documento_cv_id == DocumentoCvTalento.id,
                )
                .where(PostulacionTalentoHistorial.folio == folio)
            )
        ).first()
        if row_hist and row_hist.data_base64 and row_hist.filename:
            raw = _decodificar_cv_base64(row_hist.data_base64)
            if raw:
                return row_hist.filename, (row_hist.content_type or "application/pdf"), raw

        row = (
            await db.execute(
                select(
                    PerfilTalentoVecino.cv_filename,
                    PerfilTalentoVecino.cv_content_type,
                    PerfilTalentoVecino.cv_data_base64,
                ).where(PerfilTalentoVecino.folio == folio)
            )
        ).first()
        if not row or not row.cv_data_base64 or not row.cv_filename:
            raise HTTPException(status_code=404, detail="Currículum (CV) no encontrado para el folio indicado.")
        raw = _decodificar_cv_base64(row.cv_data_base64)
        if not raw:
            raise HTTPException(status_code=404, detail="No se pudo decodificar el archivo CV almacenado.")
        return row.cv_filename, (row.cv_content_type or "application/pdf"), raw

    @staticmethod
    async def _oferta_to_out(db: AsyncSession, o: OfertaLaboral) -> OfertaLaboralOut:
        count = await db.scalar(
            select(func.count(func.distinct(PostulacionTalentoHistorial.perfil_id))).where(
                PostulacionTalentoHistorial.oferta_id == o.id
            )
        ) or 0
        if count == 0:
            count = await db.scalar(
                select(func.count(PerfilTalentoVecino.id)).where(PerfilTalentoVecino.oferta_id == o.id)
            ) or 0
        return OfertaLaboralOut(
            id=o.id,
            codigo=o.codigo,
            titulo=o.titulo,
            unidad=o.unidad,
            descripcion=o.descripcion,
            requisitos=o.requisitos or "",
            rentaReferencialClp=o.renta_referencial_clp,
            jornada=o.jornada,
            modalidad=o.modalidad,
            vacantes=o.vacantes,
            fechaCierre=o.fecha_cierre,
            inclusivaLey21015=bool(o.inclusiva_ley_21015),
            activa=bool(o.activa),
            publicadoPorNombre=o.publicado_por_nombre,
            fechaPublicacion=o.created_at,
            postulacionesCount=int(count),
        )

    @staticmethod
    async def listar_ofertas(
        db: AsyncSession,
        solo_activas: bool = True,
    ) -> List[OfertaLaboralOut]:
        stmt = select(OfertaLaboral).order_by(OfertaLaboral.activa.desc(), OfertaLaboral.created_at.desc())
        if solo_activas:
            stmt = stmt.where(OfertaLaboral.activa == True)  # noqa: E712
        ofertas = (await db.scalars(stmt)).all()
        return [await TalentoService._oferta_to_out(db, o) for o in ofertas]

    @staticmethod
    async def crear_oferta(
        db: AsyncSession,
        payload: OfertaLaboralIn,
        usuario: User,
        ip_origen: str = "127.0.0.1",
    ) -> OfertaLaboralOut:
        anio = datetime.now(timezone.utc).year
        total = await db.scalar(select(func.count(OfertaLaboral.id))) or 0
        codigo = f"OFL-{anio}-{total + 1:03d}"
        while await db.scalar(select(OfertaLaboral.id).where(OfertaLaboral.codigo == codigo)):
            total += 1
            codigo = f"OFL-{anio}-{total + 1:03d}"

        oferta = OfertaLaboral(
            codigo=codigo,
            titulo=payload.titulo.strip(),
            unidad=payload.unidad.strip(),
            descripcion=payload.descripcion.strip(),
            requisitos=(payload.requisitos or "").strip() or None,
            renta_referencial_clp=payload.rentaReferencialClp,
            jornada=payload.jornada,
            modalidad=payload.modalidad,
            vacantes=payload.vacantes,
            fecha_cierre=(payload.fechaCierre or "").strip() or None,
            inclusiva_ley_21015=payload.inclusivaLey21015,
            activa=True,
            publicado_por_id=usuario.id,
            publicado_por_nombre=usuario.nombre_completo,
        )
        db.add(oferta)
        await db.flush()

        db.add(
            AuditLog(
                usuario_id=usuario.id,
                usuario_nombre=usuario.nombre_completo,
                usuario_rut=usuario.rut,
                usuario_rol=usuario.rol.value if hasattr(usuario.rol, "value") else str(usuario.rol),
                modulo="TALENTO",
                accion="PUBLICAR_OFERTA_LABORAL",
                recurso_tipo="OfertaLaboral",
                recurso_id=codigo,
                detalles=f"Oferta laboral {codigo} ({oferta.titulo} — {oferta.unidad}) publicada.",
                ip_origen=ip_origen,
            )
        )
        await db.commit()
        await db.refresh(oferta)
        return await TalentoService._oferta_to_out(db, oferta)

    @staticmethod
    async def actualizar_estado_oferta(
        db: AsyncSession,
        oferta_id: int,
        activa: bool,
        usuario: User,
        ip_origen: str = "127.0.0.1",
    ) -> OfertaLaboralOut:
        oferta = await db.scalar(select(OfertaLaboral).where(OfertaLaboral.id == oferta_id))
        if not oferta:
            raise HTTPException(status_code=404, detail="Oferta laboral no encontrada.")
        oferta.activa = activa
        db.add(
            AuditLog(
                usuario_id=usuario.id,
                usuario_nombre=usuario.nombre_completo,
                usuario_rut=usuario.rut,
                usuario_rol=usuario.rol.value if hasattr(usuario.rol, "value") else str(usuario.rol),
                modulo="TALENTO",
                accion="REABRIR_OFERTA_LABORAL" if activa else "CERRAR_OFERTA_LABORAL",
                recurso_tipo="OfertaLaboral",
                recurso_id=oferta.codigo,
                detalles=f"Oferta {oferta.codigo} ({oferta.titulo}) marcada como {'Activa' if activa else 'Cerrada'}.",
                ip_origen=ip_origen,
            )
        )
        await db.commit()
        await db.refresh(oferta)
        return await TalentoService._oferta_to_out(db, oferta)

    @staticmethod
    async def eliminar_oferta(
        db: AsyncSession,
        oferta_id: int,
        usuario: User,
        ip_origen: str = "127.0.0.1",
    ) -> Dict[str, Any]:
        oferta = await db.scalar(select(OfertaLaboral).where(OfertaLaboral.id == oferta_id))
        if not oferta:
            raise HTTPException(status_code=404, detail="Oferta laboral no encontrada.")
        codigo = oferta.codigo
        titulo = oferta.titulo
        await db.delete(oferta)
        db.add(
            AuditLog(
                usuario_id=usuario.id,
                usuario_nombre=usuario.nombre_completo,
                usuario_rut=usuario.rut,
                usuario_rol=usuario.rol.value if hasattr(usuario.rol, "value") else str(usuario.rol),
                modulo="TALENTO",
                accion="ELIMINAR_OFERTA_LABORAL",
                recurso_tipo="OfertaLaboral",
                recurso_id=codigo,
                detalles=f"Oferta laboral {codigo} ({titulo}) eliminada por {usuario.nombre_completo}.",
                ip_origen=ip_origen,
            )
        )
        await db.commit()
        return {"ok": True, "codigo": codigo}
