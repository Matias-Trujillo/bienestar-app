"""Fachada orquestadora de notificaciones por correo electrónico (DIP + SRP).

[ESTUDIANTE INFORMÁTICA] Refactorizado bajo Principios SOLID:
  - SRP: Delega almacenamiento a `email_buzon.py`, transporte a `email_transport.py` y renderizado a `email_templates.py`.
  - DIP: Acepta implementaciones abstractas (`SmtpTransportProtocol`, `EmailBuzonProtocol`) sin acoplarse a detalles concretos.
"""
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import settings
from app.core.interfaces import EmailBuzonProtocol, SmtpTransportProtocol
from app.services.email_buzon import (
    InMemoryBuzonStore,
    default_buzon_store,
    listar_buzon_memoria,
    registrar_en_buzon,
)
from app.services.email_templates import (
    _envolver_html_institucional,
    construir_plantilla_postulacion_talento_institucion,
    construir_plantilla_postulacion_talento_postulante,
    construir_plantilla_prueba_smtp,
    construir_plantilla_recepcion_reembolso,
    construir_plantilla_recepcion_solicitud,
    construir_plantilla_recuperacion_password,
    construir_plantilla_resolucion_carga,
    construir_plantilla_resolucion_reembolso,
    construir_plantilla_resolucion_solicitud,
)
from app.services.email_transport import (
    SmtpEmailTransport,
    _enviar_smtp_real,
    actualizar_config_smtp_runtime,
    default_smtp_transport,
    obtener_estado_smtp_runtime,
)


_BONOS_ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets" / "bonos"

# Umbral máximo para adjuntar CV por SMTP sin riesgo de corte de socket en Gmail/proveedores (5 MB).
# Archivos superiores quedan respaldados íntegramente en BD para descarga directa desde Ofertas Laborales.
MAX_CV_SMTP_ATTACHMENT_BYTES = 5 * 1024 * 1024

_MAPA_IMAGEN_BONO: Dict[str, str] = {
    "nacimiento": "nacimiento.jpg",
    "invierno": "invierno.jpg",
    "navidad": "navidad.jpg",
    "vacaciones": "vacaciones.jpg",
    "escolaridad": "escolaridad.jpg",
    "fallecimiento_familiar": "fallecimiento.jpg",
    "fallecimiento_afiliado": "fallecimiento.jpg",
    "enfermedad_catastrofica": "enfermedad_catastrofica.jpg",
    "catastrofe_siniestro": "catastrofe_siniestro.jpg",
}


def _obtener_imagen_bono_inline(tipo_bono: Optional[str]) -> Optional[Tuple[str, bytes, str]]:
    """Carga la ilustración PNG temática del beneficio para incrustarla vía CID en el correo."""
    clave = (tipo_bono or "").strip().lower()
    filename = _MAPA_IMAGEN_BONO.get(clave)
    if not filename:
        return None
    ruta = _BONOS_ASSETS_DIR / filename
    if not ruta.exists():
        return None
    try:
        return ("bono_ilustracion", ruta.read_bytes(), filename)
    except OSError:
        return None


def _bloque_html_imagen_bono(titulo_bono: str, tiene_imagen: bool) -> str:
    if not tiene_imagen:
        return ""
    return (
        "<div style='margin:0 0 14px 0;border-radius:12px;overflow:hidden;border:1px solid #e2e8f0;'>"
        f"<img src='cid:bono_ilustracion' alt='{titulo_bono}' "
        "style='display:block;width:100%;max-height:190px;object-fit:cover;' />"
        "</div>"
    )


def _despachar_correo(
    destinatario: str,
    asunto: str,
    cuerpo_texto: str,
    cuerpo_html: str,
    enviar_smtp: bool,
    transport: Optional[SmtpTransportProtocol] = None,
    adjuntos: Optional[List[Tuple[str, bytes, str]]] = None,
    imagenes_inline: Optional[List[Tuple[str, bytes, str]]] = None,
) -> tuple[bool, Optional[str]]:
    if not (enviar_smtp and destinatario):
        return False, None
    medio = transport or default_smtp_transport
    if adjuntos or imagenes_inline:
        return medio.enviar_html(  # type: ignore[call-arg]
            destinatario,
            asunto,
            cuerpo_texto,
            cuerpo_html,
            adjuntos=adjuntos,
            imagenes_inline=imagenes_inline,
        )
    return medio.enviar_html(destinatario, asunto, cuerpo_texto, cuerpo_html)


def enviar_correo_prueba_smtp(
    destinatario: str,
    transport: Optional[SmtpTransportProtocol] = None,
) -> tuple[bool, str]:
    """Envía un correo real de verificación para comprobar las credenciales SMTP configuradas."""
    medio = transport or default_smtp_transport
    estado = medio.obtener_estado()
    if not estado["user"]:
        return False, "Falta ingresar el correo remitente (SMTP_USER)."
    if not estado["tienePassword"]:
        return (
            False,
            f"Falta ingresar la Contraseña / Contraseña de Aplicación para la cuenta {estado['user']} (el campo contraseña está vacío).",
        )

    asunto, cuerpo_txt, cuerpo_html = construir_plantilla_prueba_smtp(destinatario, estado)
    ok, err = medio.enviar_html(destinatario, asunto, cuerpo_txt, cuerpo_html)
    if ok:
        return True, f"¡Correo real con logo institucional enviado con éxito a {destinatario}! Revise su bandeja de entrada."
    err_str = err or "Error desconocido"
    if "basic authentication is disabled" in err_str.lower() or any(
        estado["user"].lower().endswith(d) for d in ("@hotmail.com", "@outlook.com", "@live.com", "@msn.com")
    ):
        return (
            False,
            f"Microsoft bloqueó el envío SMTP para cuentas personales ({estado['user']}) a nivel mundial (Error 535 5.7.139: Basic authentication is disabled). "
            "Utilice una cuenta @gmail.com con Contraseña de Aplicación.",
        )
    if "535" in err_str or "Authentication" in err_str or "Username and Password not accepted" in err_str:
        return (
            False,
            f"El servidor {estado['host']} rechazó la contraseña de {estado['user']}. Detalle: {err_str}",
        )
    return False, f"No se pudo autenticar en {estado['host']}:{estado['port']}: {err_str}"


def generar_correo_recepcion_solicitud(
    folio: str,
    nombre_completo: str,
    run_formateado: str,
    email: Optional[str] = None,
    email_destino: Optional[str] = None,
    grado: str = "",
    calidad_contractual: str = "",
    porcentaje_descuento: int = 4,
    meses_carencia: int = 6,
    cantidad_cargas: int = 0,
    fecha_ingreso: Optional[Any] = None,
    enviar_smtp: bool = True,
    transport: Optional[SmtpTransportProtocol] = None,
    buzon: Optional[EmailBuzonProtocol] = None,
) -> Dict[str, Any]:
    correo_final = (email_destino or email or "").strip()
    destinatario = (
        correo_final
        if correo_final
        else f"{run_formateado.replace('.', '').replace('-', '').lower()}@mperalillo.cl"
    )
    fecha_emision = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M")
    asunto, cuerpo_texto, cuerpo_html = construir_plantilla_recepcion_solicitud(
        folio=folio,
        nombre_completo=nombre_completo,
        run_formateado=run_formateado,
        destinatario=destinatario,
        grado=grado,
        calidad_contractual=calidad_contractual,
        porcentaje_descuento=porcentaje_descuento,
        meses_carencia=meses_carencia,
        cantidad_cargas=cantidad_cargas,
        fecha_emision=fecha_emision,
    )
    enviado_smtp, error_smtp = _despachar_correo(
        destinatario, asunto, cuerpo_texto, cuerpo_html, enviar_smtp, transport
    )
    resumen_estado = (
        f"Solicitud N° {folio} recepcionada y en gestión. Autoriza descuento del {porcentaje_descuento}% por planilla y acepta {meses_carencia} meses de carencia."
    )
    payload = {
        "tipo": "recepcion_solicitud",
        "destinatario": destinatario,
        "remitente": f"{settings.SMTP_FROM_NAME} <{settings.SMTP_FROM_EMAIL}>",
        "asunto": asunto,
        "fechaEmision": fecha_emision,
        "folio": folio,
        "nombreDestinatario": nombre_completo,
        "runDestinatario": run_formateado,
        "estadoSolicitud": "Pendiente de aprobación",
        "estadoResolucion": "PENDIENTE",
        "resumenEstado": resumen_estado,
        "motivo": resumen_estado,
        "credenciales": None,
        "credencialesAcceso": None,
        "pasosSeguir": [
            f"Conserve su N° de Solicitud ({folio}) como respaldo oficial de ingreso.",
            "Su solicitud será evaluada en la próxima sesión ordinaria de la Directiva del Comité de Bienestar.",
            f"Recibirá en su correo ({destinatario}) un segundo mensaje con el resultado (ACEPTADA o RECHAZADA + motivo) y, de ser aprobada, su Contraseña Temporal e instrucciones paso a paso para iniciar sesión.",
        ],
        "cuerpoTexto": cuerpo_texto,
        "cuerpoHtml": cuerpo_html,
        "enviadoSmtp": enviado_smtp,
        "errorSmtp": error_smtp,
        "modoEnvio": "smtp_real" if enviado_smtp else "buzon_institucional",
    }
    (buzon or default_buzon_store).registrar(payload)
    return payload


def generar_correo_resolucion_solicitud(
    folio: str,
    nombre_completo: str,
    run_formateado: str,
    email: Optional[str] = None,
    email_destino: Optional[str] = None,
    accion: Optional[str] = None,
    aprobada: Optional[bool] = None,
    motivo: Optional[str] = None,
    observaciones: Optional[str] = None,
    porcentaje_descuento: int = 4,
    fecha_sesion: Optional[str] = None,
    numero_acta: Optional[str] = None,
    fecha_fin_carencia: Optional[str] = None,
    clave_temporal: Optional[str] = None,
    enviar_smtp: bool = True,
    transport: Optional[SmtpTransportProtocol] = None,
    buzon: Optional[EmailBuzonProtocol] = None,
) -> Dict[str, Any]:
    correo_final = (email_destino or email or "").strip()
    destinatario = (
        correo_final
        if correo_final
        else f"{run_formateado.replace('.', '').replace('-', '').lower()}@mperalillo.cl"
    )
    fecha_emision = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M")
    es_aprobada = aprobada if aprobada is not None else ((accion or "").lower() == "aprobar")
    texto_obs = (motivo or observaciones or "").strip()
    motivo_texto = texto_obs or (
        f"Cumple requisitos reglamentarios de afiliación. Aprobada en {numero_acta or 'Sesión Ordinaria'} del {fecha_sesion}."
        if es_aprobada
        else "Observaciones documentales en revisión de Directorio."
    )

    asunto, cuerpo_texto, cuerpo_html, pasos, resumen_estado = construir_plantilla_resolucion_solicitud(
        folio=folio,
        nombre_completo=nombre_completo,
        run_formateado=run_formateado,
        destinatario=destinatario,
        es_aprobada=es_aprobada,
        motivo_texto=motivo_texto,
        porcentaje_descuento=porcentaje_descuento,
        fecha_sesion=fecha_sesion,
        numero_acta=numero_acta,
        fecha_fin_carencia=fecha_fin_carencia,
        clave_temporal=clave_temporal,
        fecha_emision=fecha_emision,
    )
    enviado_smtp, error_smtp = _despachar_correo(
        destinatario, asunto, cuerpo_texto, cuerpo_html, enviar_smtp, transport
    )
    pasos_publicos = [
        p.replace(clave_temporal, "******** (enviada al correo del socio)") if clave_temporal else p
        for p in pasos
    ]
    payload = {
        "tipo": "resolucion_solicitud",
        "destinatario": destinatario,
        "remitente": f"{settings.SMTP_FROM_NAME} <{settings.SMTP_FROM_EMAIL}>",
        "asunto": asunto,
        "fechaEmision": fecha_emision,
        "folio": folio,
        "nombreDestinatario": nombre_completo,
        "runDestinatario": run_formateado,
        "estadoSolicitud": "ACEPTADA" if es_aprobada else "RECHAZADA",
        "estadoResolucion": "ACEPTADA" if es_aprobada else "RECHAZADA",
        "resumenEstado": resumen_estado,
        "motivo": motivo_texto,
        "credenciales": None,
        "credencialesAcceso": None,
        "pasosSeguir": pasos_publicos,
        "cuerpoTexto": "",
        "cuerpoHtml": None,
        "enviadoSmtp": enviado_smtp,
        "errorSmtp": error_smtp,
        "modoEnvio": "smtp_real" if enviado_smtp else "buzon_institucional",
    }
    (buzon or default_buzon_store).registrar(payload)
    return payload


def generar_correo_recuperacion_password(
    nombre_completo: str,
    run_formateado: str,
    email_destino: str,
    clave_temporal: str,
    rol_label: str = "Socio Activo",
    enviar_smtp: bool = True,
    transport: Optional[SmtpTransportProtocol] = None,
) -> Dict[str, Any]:
    destinatario = email_destino.strip()
    fecha_emision = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M")
    folio_seguridad = f"REC-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M')}"
    asunto, cuerpo_texto, cuerpo_html = construir_plantilla_recuperacion_password(
        folio_seguridad=folio_seguridad,
        fecha_emision=fecha_emision,
        nombre_completo=nombre_completo,
        run_formateado=run_formateado,
        destinatario=destinatario,
        clave_temporal=clave_temporal,
        rol_label=rol_label,
    )
    enviado_smtp, error_smtp = _despachar_correo(
        destinatario, asunto, cuerpo_texto, cuerpo_html, enviar_smtp, transport
    )
    return {
        "folio": folio_seguridad,
        "destinatario": destinatario,
        "enviadoSmtp": enviado_smtp,
        "errorSmtp": error_smtp,
    }


def generar_correo_resolucion_carga_familiar(
    folio: str,
    socio_nombre: str,
    socio_rut: str,
    email_destino: str,
    carga_nombre: str,
    carga_run: str,
    parentesco: str,
    aprobada: bool,
    motivo: str = "",
    fecha_sesion: Optional[str] = None,
    numero_acta: Optional[str] = None,
    enviar_smtp: bool = True,
    transport: Optional[SmtpTransportProtocol] = None,
    buzon: Optional[EmailBuzonProtocol] = None,
) -> Dict[str, Any]:
    destinatario = (email_destino or "").strip()
    fecha_emision = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M")
    motivo_texto = motivo or (
        "Cumple acreditación de carga familiar legal."
        if aprobada
        else "Antecedentes de acreditación de carga familiar incompletos."
    )
    asunto, cuerpo_texto, cuerpo_html = construir_plantilla_resolucion_carga(
        folio=folio,
        socio_nombre=socio_nombre,
        socio_rut=socio_rut,
        carga_nombre=carga_nombre,
        carga_run=carga_run,
        parentesco=parentesco,
        aprobada=aprobada,
        motivo_texto=motivo_texto,
        fecha_sesion=fecha_sesion,
        numero_acta=numero_acta,
        fecha_emision=fecha_emision,
    )
    enviado_smtp, error_smtp = _despachar_correo(
        destinatario, asunto, cuerpo_texto, cuerpo_html, enviar_smtp, transport
    )
    payload = {
        "tipo": "resolucion_carga_familiar",
        "destinatario": destinatario,
        "remitente": f"{settings.SMTP_FROM_NAME} <{settings.SMTP_FROM_EMAIL}>",
        "asunto": asunto,
        "fechaEmision": fecha_emision,
        "folio": folio,
        "nombreDestinatario": socio_nombre,
        "runDestinatario": socio_rut,
        "estadoSolicitud": "APROBADA" if aprobada else "RECHAZADA",
        "estadoResolucion": "ACEPTADA" if aprobada else "RECHAZADA",
        "resumenEstado": f"Carga Familiar {carga_nombre} ({parentesco}) {'APROBADA' if aprobada else 'RECHAZADA'}",
        "motivo": motivo_texto,
        "cuerpoTexto": cuerpo_texto,
        "cuerpoHtml": cuerpo_html,
        "enviadoSmtp": enviado_smtp,
        "errorSmtp": error_smtp,
        "modoEnvio": "smtp_real" if enviado_smtp else "buzon_institucional",
    }
    (buzon or default_buzon_store).registrar(payload)
    return payload


def generar_correo_recepcion_reembolso(
    codigo: str,
    socio_nombre: str,
    socio_rut: str,
    email_destino: str,
    tipo_prestacion_label: str,
    beneficiario_nombre: str,
    beneficiario_parentesco: str,
    monto_boleta: float,
    monto_copago: float,
    saldo_restante: float,
    fecha_atencion: str = "",
    enviar_smtp: bool = True,
    transport: Optional[SmtpTransportProtocol] = None,
    buzon: Optional[EmailBuzonProtocol] = None,
) -> Dict[str, Any]:
    destinatario = (email_destino or "").strip()
    fecha_emision = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M")
    monto_bol_fmt = f"${monto_boleta:,.0f}".replace(",", ".")
    monto_cop_fmt = f"${monto_copago:,.0f}".replace(",", ".")
    saldo_rest_fmt = f"${saldo_restante:,.0f}".replace(",", ".")

    asunto, cuerpo_texto, cuerpo_html = construir_plantilla_recepcion_reembolso(
        codigo=codigo,
        socio_nombre=socio_nombre,
        socio_rut=socio_rut,
        tipo_prestacion_label=tipo_prestacion_label,
        beneficiario_nombre=beneficiario_nombre,
        beneficiario_parentesco=beneficiario_parentesco,
        monto_bol_fmt=monto_bol_fmt,
        monto_cop_fmt=monto_cop_fmt,
        saldo_rest_fmt=saldo_rest_fmt,
        fecha_atencion=fecha_atencion,
        fecha_emision=fecha_emision,
    )
    enviado_smtp, error_smtp = _despachar_correo(
        destinatario, asunto, cuerpo_texto, cuerpo_html, enviar_smtp, transport
    )
    payload = {
        "tipo": "recepcion_reembolso",
        "destinatario": destinatario,
        "remitente": f"{settings.SMTP_FROM_NAME} <{settings.SMTP_FROM_EMAIL}>",
        "asunto": asunto,
        "fechaEmision": fecha_emision,
        "folio": codigo,
        "nombreDestinatario": socio_nombre,
        "runDestinatario": socio_rut,
        "estadoSolicitud": "Pendiente de Revisión",
        "estadoResolucion": "PENDIENTE",
        "resumenEstado": f"Reembolso {codigo} recepcionado por {monto_cop_fmt} para {beneficiario_nombre} ({tipo_prestacion_label}).",
        "motivo": f"Prestación: {tipo_prestacion_label} - Copago: {monto_cop_fmt}",
        "cuerpoTexto": cuerpo_texto,
        "cuerpoHtml": cuerpo_html,
        "enviadoSmtp": enviado_smtp,
        "errorSmtp": error_smtp,
        "modoEnvio": "smtp_real" if enviado_smtp else "buzon_institucional",
    }
    (buzon or default_buzon_store).registrar(payload)
    return payload


def generar_correo_resolucion_reembolso(
    codigo: str,
    socio_nombre: str,
    socio_rut: str,
    email_destino: str,
    aprobada: bool,
    tipo_prestacion_label: str,
    beneficiario_nombre: str,
    beneficiario_parentesco: str,
    monto_reembolso: float,
    saldo_disponible_actual: float,
    motivo_rechazo: str = "",
    enviar_smtp: bool = True,
    transport: Optional[SmtpTransportProtocol] = None,
    buzon: Optional[EmailBuzonProtocol] = None,
) -> Dict[str, Any]:
    destinatario = (email_destino or "").strip()
    fecha_emision = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M")
    monto_rem_fmt = f"${monto_reembolso:,.0f}".replace(",", ".")
    saldo_disp_fmt = f"${saldo_disponible_actual:,.0f}".replace(",", ".")

    asunto, cuerpo_texto, cuerpo_html, resumen_estado = construir_plantilla_resolucion_reembolso(
        codigo=codigo,
        socio_nombre=socio_nombre,
        socio_rut=socio_rut,
        aprobada=aprobada,
        tipo_prestacion_label=tipo_prestacion_label,
        beneficiario_nombre=beneficiario_nombre,
        beneficiario_parentesco=beneficiario_parentesco,
        monto_rem_fmt=monto_rem_fmt,
        saldo_disp_fmt=saldo_disp_fmt,
        motivo_rechazo=motivo_rechazo,
        fecha_emision=fecha_emision,
    )
    enviado_smtp, error_smtp = _despachar_correo(
        destinatario, asunto, cuerpo_texto, cuerpo_html, enviar_smtp, transport
    )
    payload = {
        "tipo": "resolucion_reembolso",
        "destinatario": destinatario,
        "remitente": f"{settings.SMTP_FROM_NAME} <{settings.SMTP_FROM_EMAIL}>",
        "asunto": asunto,
        "fechaEmision": fecha_emision,
        "folio": codigo,
        "nombreDestinatario": socio_nombre,
        "runDestinatario": socio_rut,
        "estadoSolicitud": "APROBADO" if aprobada else "RECHAZADO",
        "estadoResolucion": "ACEPTADA" if aprobada else "RECHAZADA",
        "resumenEstado": resumen_estado,
        "motivo": motivo_rechazo if not aprobada else f"Aprobado por {monto_rem_fmt}",
        "cuerpoTexto": cuerpo_texto,
        "cuerpoHtml": cuerpo_html,
        "enviadoSmtp": enviado_smtp,
        "errorSmtp": error_smtp,
        "modoEnvio": "smtp_real" if enviado_smtp else "buzon_institucional",
    }
    (buzon or default_buzon_store).registrar(payload)
    return payload


def generar_correos_postulacion_talento(
    *,
    folio: str,
    nombre_completo: str,
    run_formateado: str,
    email_postulante: str,
    email_institucion: str,
    telefono: str,
    direccion: str,
    comuna: str,
    resumen_profesional: str,
    renta_esperada_clp: int,
    jornada_label: str,
    modalidad_label: str,
    competencias_texto: str,
    educacion_resumen: str,
    experiencia_resumen: str,
    cursos_resumen: str,
    cv_filename: Optional[str] = None,
    cv_bytes: Optional[bytes] = None,
    cv_content_type: Optional[str] = None,
    posee_discapacidad: bool = False,
    credencial_rnd: Optional[str] = None,
    oferta_label: Optional[str] = None,
    enviar_smtp: bool = True,
    transport: Optional[SmtpTransportProtocol] = None,
    buzon: Optional[EmailBuzonProtocol] = None,
) -> Dict[str, Any]:
    """Despacha notificaciones por correo a AMBAS PARTES (postulante + equipo institucional con CV adjunto)."""
    fecha_emision = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M")
    renta_fmt = f"${renta_esperada_clp:,.0f} CLP".replace(",", ".")
    store = buzon or default_buzon_store

    # 1. Correo de confirmación para el postulante
    asunto_post, txt_post, html_post = construir_plantilla_postulacion_talento_postulante(
        folio=folio,
        nombre_completo=nombre_completo,
        run_formateado=run_formateado,
        email=email_postulante,
        telefono=telefono,
        comuna=comuna,
        renta_fmt=renta_fmt,
        jornada_label=jornada_label,
        modalidad_label=modalidad_label,
        competencias_texto=competencias_texto,
        cv_filename=cv_filename,
        posee_discapacidad=posee_discapacidad,
        fecha_emision=fecha_emision,
        oferta_label=oferta_label,
    )
    ok_post, err_post = _despachar_correo(
        email_postulante.strip(), asunto_post, txt_post, html_post, enviar_smtp, transport
    )
    payload_post = {
        "tipo": "postulacion_talento_postulante",
        "destinatario": email_postulante.strip(),
        "remitente": f"{settings.SMTP_FROM_NAME} <{settings.SMTP_FROM_EMAIL}>",
        "asunto": asunto_post,
        "fechaEmision": fecha_emision,
        "folio": folio,
        "nombreDestinatario": nombre_completo,
        "runDestinatario": run_formateado,
        "estadoSolicitud": "RECIBIDA",
        "resumenEstado": f"Postulación {folio} confirmada al postulante {nombre_completo}.",
        "cuerpoTexto": txt_post,
        "cuerpoHtml": html_post,
        "enviadoSmtp": ok_post,
        "errorSmtp": err_post,
        "modoEnvio": "smtp_real" if ok_post else "buzon_institucional",
    }
    store.registrar(payload_post)

    # 2. Correo interno para la contraparte institucional (adjuntando CV <= 5 MB o enlace/referencia en plataforma si supera 5 MB)
    cv_size_bytes = len(cv_bytes) if cv_bytes else 0
    cv_size_mb = (cv_size_bytes / (1024 * 1024)) if cv_size_bytes else None
    excede_umbral_smtp = bool(cv_filename and cv_bytes and cv_size_bytes > MAX_CV_SMTP_ATTACHMENT_BYTES)

    adjuntos = (
        [(cv_filename, cv_bytes, cv_content_type or "application/octet-stream")]
        if (cv_filename and cv_bytes and not excede_umbral_smtp)
        else None
    )

    asunto_inst, txt_inst, html_inst = construir_plantilla_postulacion_talento_institucion(
        folio=folio,
        nombre_completo=nombre_completo,
        run_formateado=run_formateado,
        email=email_postulante,
        telefono=telefono,
        direccion=direccion,
        comuna=comuna,
        resumen_profesional=resumen_profesional,
        renta_fmt=renta_fmt,
        jornada_label=jornada_label,
        modalidad_label=modalidad_label,
        competencias_texto=competencias_texto,
        educacion_resumen=educacion_resumen,
        experiencia_resumen=experiencia_resumen,
        cursos_resumen=cursos_resumen,
        cv_filename=cv_filename,
        posee_discapacidad=posee_discapacidad,
        credencial_rnd=credencial_rnd,
        fecha_emision=fecha_emision,
        oferta_label=oferta_label,
        cv_en_plataforma_por_peso=excede_umbral_smtp,
        cv_size_mb=cv_size_mb,
    )
    ok_inst, err_inst = _despachar_correo(
        email_institucion.strip(),
        asunto_inst,
        txt_inst,
        html_inst,
        enviar_smtp,
        transport,
        adjuntos=adjuntos,
    )

    # Reintento de resiliencia: si falló SMTP llevando adjunto, reenviar inmediatamente sin adjunto
    # para garantizar que el equipo institucional SIEMPRE reciba el aviso de nueva postulación.
    cv_adjunto_efectivo = bool(adjuntos)
    cv_en_plataforma = excede_umbral_smtp
    if (
        enviar_smtp
        and not ok_inst
        and adjuntos
        and err_inst
        and "no configurado" not in err_inst.lower()
    ):
        asunto_fb, txt_fb, html_fb = construir_plantilla_postulacion_talento_institucion(
            folio=folio,
            nombre_completo=nombre_completo,
            run_formateado=run_formateado,
            email=email_postulante,
            telefono=telefono,
            direccion=direccion,
            comuna=comuna,
            resumen_profesional=resumen_profesional,
            renta_fmt=renta_fmt,
            jornada_label=jornada_label,
            modalidad_label=modalidad_label,
            competencias_texto=competencias_texto,
            educacion_resumen=educacion_resumen,
            experiencia_resumen=experiencia_resumen,
            cursos_resumen=cursos_resumen,
            cv_filename=cv_filename,
            posee_discapacidad=posee_discapacidad,
            credencial_rnd=credencial_rnd,
            fecha_emision=fecha_emision,
            oferta_label=oferta_label,
            cv_en_plataforma_por_peso=True,
            cv_size_mb=cv_size_mb,
        )
        ok_fb, err_fb = _despachar_correo(
            email_institucion.strip(),
            asunto_fb,
            txt_fb,
            html_fb,
            enviar_smtp,
            transport,
            adjuntos=None,
        )
        if ok_fb:
            ok_inst, err_inst = True, None
            asunto_inst, txt_inst, html_inst = asunto_fb, txt_fb, html_fb
            cv_adjunto_efectivo = False
            cv_en_plataforma = True

    payload_inst = {
        "tipo": "postulacion_talento_institucion",
        "destinatario": email_institucion.strip(),
        "remitente": f"{settings.SMTP_FROM_NAME} <{settings.SMTP_FROM_EMAIL}>",
        "asunto": asunto_inst,
        "fechaEmision": fecha_emision,
        "folio": folio,
        "nombreDestinatario": "Gestión de Personas / Comité",
        "runDestinatario": run_formateado,
        "estadoSolicitud": "RECIBIDA",
        "resumenEstado": f"Postulación {folio} derivada a {email_institucion}.",
        "cuerpoTexto": txt_inst,
        "cuerpoHtml": html_inst,
        "enviadoSmtp": ok_inst,
        "errorSmtp": err_inst,
        "modoEnvio": "smtp_real" if ok_inst else "buzon_institucional",
    }
    store.registrar(payload_inst)

    return {
        "postulante": {
            "destinatario": email_postulante.strip(),
            "enviadoSmtp": ok_post,
            "errorSmtp": err_post,
            "asunto": asunto_post,
        },
        "institucion": {
            "destinatario": email_institucion.strip(),
            "enviadoSmtp": ok_inst,
            "errorSmtp": err_inst,
            "asunto": asunto_inst,
            "cvAdjunto": cv_adjunto_efectivo,
            "cvEnPlataforma": cv_en_plataforma,
        },
    }


def generar_correo_recepcion_carga_familiar(
    folio: str,
    socio_nombre: str,
    socio_rut: str,
    email_destino: Optional[str],
    carga_nombre: str,
    carga_run: str,
    parentesco: str,
    enviar_smtp: bool = True,
    transport: Optional[SmtpTransportProtocol] = None,
    buzon: Optional[EmailBuzonProtocol] = None,
) -> Dict[str, Any]:
    """Emite correo de confirmación al solicitar la inscripción de una carga familiar."""
    correo_final = (email_destino or "").strip()
    destinatario = (
        correo_final
        if correo_final
        else f"{socio_rut.replace('.', '').replace('-', '').lower()}@mperalillo.cl"
    )
    fecha_emision = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M")
    asunto = f"[Bienestar Peralillo] Solicitud de Carga Familiar {folio} Recibida"
    cuerpo_texto = (
        f"Estimado/a {socio_nombre},\n\n"
        f"Hemos recibido su solicitud de acreditación de carga familiar (Folio {folio}):\n"
        f"- Carga declarada: {carga_nombre} (RUN {carga_run})\n"
        f"- Parentesco: {parentesco}\n"
        f"- Estado actual: PENDIENTE DE APROBACIÓN\n\n"
        f"Su solicitud será revisada por la Directiva del Comité de Bienestar y le notificaremos "
        f"por este mismo medio cuando sea aprobada o rechazada.\n\n"
        f"Atentamente,\nComité de Bienestar — I. Municipalidad de Peralillo"
    )
    cuerpo_html = _envolver_html_institucional(
        folio=folio,
        fecha_emision=fecha_emision,
        badge_texto="CARGA FAMILIAR RECIBIDA",
        badge_bg="#e0f2fe",
        badge_color="#006799",
        banner_bg="#0c2b45",
        banner_subtitulo="COMITÉ DE BIENESTAR • AFILIACIÓN Y CARGAS",
        banner_titulo="Solicitud de Carga Familiar Recibida",
        saludo_nombre=socio_nombre,
        intro_html=(
            "Confirmamos la recepción de su solicitud de acreditación de <strong>Carga Familiar</strong> "
            "en el Portal de Bienestar Municipal. Ha sido derivada a la Bandeja de Aprobaciones de la Directiva."
        ),
        alerta_estado_html=(
            "<div style='background:#fef3c7;border:1px solid #fcd34d;border-radius:10px;padding:12px 14px;"
            "font-size:13px;color:#92400e;font-weight:600;'>Estado actual: PENDIENTE DE APROBACIÓN</div>"
        ),
        filas_tabla=[
            ("Folio de Solicitud", folio),
            ("Carga Declarada", f"{carga_nombre} ({carga_run})"),
            ("Parentesco", parentesco),
            ("Estado", "Pendiente de revisión por Directiva"),
        ],
        pasos=[
            "La Directiva revisará el certificado de respaldo adjunto.",
            "Recibirá un segundo correo automático apenas la solicitud sea aprobada o rechazada.",
        ],
    )
    enviado_smtp, error_smtp = _despachar_correo(
        destinatario, asunto, cuerpo_texto, cuerpo_html, enviar_smtp, transport
    )
    payload = {
        "tipo": "recepcion_carga_familiar",
        "destinatario": destinatario,
        "remitente": f"{settings.SMTP_FROM_NAME} <{settings.SMTP_FROM_EMAIL}>",
        "asunto": asunto,
        "fechaEmision": fecha_emision,
        "folio": folio,
        "nombreDestinatario": socio_nombre,
        "runDestinatario": socio_rut,
        "estadoSolicitud": "PENDIENTE",
        "resumenEstado": f"Solicitud de carga {carga_nombre} ({parentesco}) recibida y en evaluación.",
        "cuerpoTexto": cuerpo_texto,
        "cuerpoHtml": cuerpo_html,
        "enviadoSmtp": enviado_smtp,
        "errorSmtp": error_smtp,
        "modoEnvio": "smtp_real" if enviado_smtp else "buzon_institucional",
    }
    (buzon or default_buzon_store).registrar(payload)
    return payload


def generar_correo_recepcion_beneficio(
    folio: str,
    socio_nombre: str,
    socio_rut: str,
    email_destino: Optional[str],
    titulo_bono: str,
    monto_calculado: int,
    tipo_bono: Optional[str] = None,
    enviar_smtp: bool = True,
    transport: Optional[SmtpTransportProtocol] = None,
    buzon: Optional[EmailBuzonProtocol] = None,
) -> Dict[str, Any]:
    """Emite correo de confirmación al postular a un beneficio o bono social (HU-05)."""
    correo_final = (email_destino or "").strip()
    destinatario = (
        correo_final
        if correo_final
        else f"{socio_rut.replace('.', '').replace('-', '').lower()}@mperalillo.cl"
    )
    fecha_emision = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M")
    monto_fmt = f"${int(monto_calculado):,.0f} CLP".replace(",", ".")
    imagen_inline = _obtener_imagen_bono_inline(tipo_bono)
    bloque_img = _bloque_html_imagen_bono(titulo_bono, bool(imagen_inline))
    asunto = f"[Bienestar Peralillo] Postulación a {titulo_bono} ({folio}) Recibida"
    cuerpo_texto = (
        f"Estimado/a {socio_nombre},\n\n"
        f"Hemos recibido su postulación al beneficio social '{titulo_bono}' (Folio {folio}):\n"
        f"- Monto estimado reglamentario: {monto_fmt}\n"
        f"- Estado actual: PENDIENTE DE APROBACIÓN\n\n"
        f"Le notificaremos por correo electrónico apenas la Directiva apruebe o rechace su solicitud.\n\n"
        f"Atentamente,\nComité de Bienestar — I. Municipalidad de Peralillo"
    )
    cuerpo_html = _envolver_html_institucional(
        folio=folio,
        fecha_emision=fecha_emision,
        badge_texto="BENEFICIO SOCIAL RECIBIDO",
        badge_bg="#fef3c7",
        badge_color="#92400e",
        banner_bg="#0c2b45",
        banner_subtitulo="COMITÉ DE BIENESTAR • BENEFICIOS SOCIALES",
        banner_titulo="Postulación a Beneficio Social Recibida",
        saludo_nombre=socio_nombre,
        intro_html=(
            f"Confirmamos el ingreso de su postulación a <strong>{titulo_bono}</strong> "
            "en la Bandeja Consolidada de Aprobaciones de la Directiva."
        ),
        alerta_estado_html=(
            f"{bloque_img}"
            "<div style='background:#fef3c7;border:1px solid #fcd34d;border-radius:10px;padding:12px 14px;"
            "font-size:13px;color:#92400e;font-weight:600;'>Estado actual: PENDIENTE DE APROBACIÓN</div>"
        ),
        filas_tabla=[
            ("Folio de Postulación", folio),
            ("Beneficio Solicitado", titulo_bono),
            ("Monto Estimado Reglamentario", monto_fmt),
            ("Estado", "Pendiente de revisión por Directiva"),
        ],
        pasos=[
            "La Directiva revisará los antecedentes y documentación adjunta.",
            "Recibirá un segundo correo automático con la resolución (Aprobada o Rechazada).",
        ],
    )
    enviado_smtp, error_smtp = _despachar_correo(
        destinatario,
        asunto,
        cuerpo_texto,
        cuerpo_html,
        enviar_smtp,
        transport,
        imagenes_inline=[imagen_inline] if imagen_inline else None,
    )
    payload = {
        "tipo": "recepcion_beneficio",
        "destinatario": destinatario,
        "remitente": f"{settings.SMTP_FROM_NAME} <{settings.SMTP_FROM_EMAIL}>",
        "asunto": asunto,
        "fechaEmision": fecha_emision,
        "folio": folio,
        "nombreDestinatario": socio_nombre,
        "runDestinatario": socio_rut,
        "estadoSolicitud": "PENDIENTE",
        "resumenEstado": f"Postulación {folio} a {titulo_bono} ({monto_fmt}) recibida.",
        "cuerpoTexto": cuerpo_texto,
        "cuerpoHtml": cuerpo_html,
        "enviadoSmtp": enviado_smtp,
        "errorSmtp": error_smtp,
        "modoEnvio": "smtp_real" if enviado_smtp else "buzon_institucional",
    }
    (buzon or default_buzon_store).registrar(payload)
    return payload


def generar_correo_resolucion_beneficio(
    folio: str,
    socio_nombre: str,
    socio_rut: str,
    email_destino: Optional[str],
    titulo_bono: str,
    monto_calculado: int,
    accion: str,
    tipo_bono: Optional[str] = None,
    motivo_rechazo: Optional[str] = None,
    observaciones: Optional[str] = None,
    numero_cheque: Optional[str] = None,
    enviar_smtp: bool = True,
    transport: Optional[SmtpTransportProtocol] = None,
    buzon: Optional[EmailBuzonProtocol] = None,
) -> Dict[str, Any]:
    """Emite correo de resolución (APROBADO, RECHAZADO o LIQUIDADO) para un beneficio social."""
    correo_final = (email_destino or "").strip()
    destinatario = (
        correo_final
        if correo_final
        else f"{socio_rut.replace('.', '').replace('-', '').lower()}@mperalillo.cl"
    )
    fecha_emision = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M")
    monto_fmt = f"${int(monto_calculado):,.0f} CLP".replace(",", ".")
    imagen_inline = _obtener_imagen_bono_inline(tipo_bono)
    bloque_img = _bloque_html_imagen_bono(titulo_bono, bool(imagen_inline))
    accion_up = (accion or "").upper()
    if accion_up == "APROBAR":
        estado_label = "APROBADA"
        color_badge = "#166534"
        detalle_resolucion = (observaciones or "").strip() or "Su postulación cumple con los requisitos reglamentarios y pasa a gestión de pago."
    elif accion_up == "LIQUIDAR":
        estado_label = "PAGADA / FINALIZADA"
        color_badge = "#006799"
        if numero_cheque:
            detalle_resolucion = (
                f"Su solicitud ya se encuentra finalizada y su documento/cheque N° {numero_cheque} por {monto_fmt} fue emitido. "
                "Le solicitamos retirarlo en nuestras instalaciones del Comité de Bienestar presentando su cédula de identidad. "
                "Recuerde que en Chile el plazo legal para cobrar un cheque en la misma plaza es de 60 días corridos desde su emisión."
            )
        else:
            detalle_resolucion = (
                f"Su solicitud ya se encuentra finalizada y pagada por {monto_fmt}. "
                "Puede acercarse a nuestras instalaciones del Comité de Bienestar para cualquier consulta o respaldo."
            )
    else:
        estado_label = "RECHAZADA"
        color_badge = "#be123c"
        detalle_resolucion = (motivo_rechazo or observaciones or "").strip() or "No cumple con las bases reglamentarias vigentes."

    asunto = f"[Bienestar Peralillo] Beneficio {titulo_bono} ({folio}) — {estado_label}"
    cuerpo_texto = (
        f"Estimado/a {socio_nombre},\n\n"
        f"Informamos la resolución de su solicitud de beneficio social '{titulo_bono}' (Folio {folio}):\n"
        f"- Resolución: {estado_label}\n"
        f"- Monto: {monto_fmt}\n"
        f"- Detalle: {detalle_resolucion}\n\n"
        f"Atentamente,\nComité de Bienestar — I. Municipalidad de Peralillo"
    )
    badge_bg = "#dcfce7" if accion_up == "APROBAR" else ("#e0f2fe" if accion_up == "LIQUIDAR" else "#ffe4e6")
    cuerpo_html = _envolver_html_institucional(
        folio=folio,
        fecha_emision=fecha_emision,
        badge_texto=f"BENEFICIO {estado_label}",
        badge_bg=badge_bg,
        badge_color=color_badge,
        banner_bg="#0c2b45",
        banner_subtitulo="COMITÉ DE BIENESTAR • RESOLUCIÓN DE BENEFICIOS",
        banner_titulo=f"Resolución de Beneficio Social: {estado_label}",
        saludo_nombre=socio_nombre,
        intro_html=(
            f"La Directiva del Comité de Bienestar ha emitido resolución para su postulación a "
            f"<strong>{titulo_bono}</strong>."
        ),
        alerta_estado_html=(
            f"{bloque_img}"
            f"<div style='background:{badge_bg};border:1px solid {color_badge}33;border-radius:10px;padding:12px 14px;"
            f"font-size:13px;color:{color_badge};font-weight:700;'>Resolución: {estado_label}</div>"
        ),
        filas_tabla=[
            ("Folio de Postulación", folio),
            ("Beneficio Social", titulo_bono),
            ("Monto", monto_fmt),
            ("Estado", estado_label),
            ("Observación / Detalle", detalle_resolucion),
        ],
    )
    enviado_smtp, error_smtp = _despachar_correo(
        destinatario,
        asunto,
        cuerpo_texto,
        cuerpo_html,
        enviar_smtp,
        transport,
        imagenes_inline=[imagen_inline] if imagen_inline else None,
    )
    payload = {
        "tipo": "resolucion_beneficio",
        "destinatario": destinatario,
        "remitente": f"{settings.SMTP_FROM_NAME} <{settings.SMTP_FROM_EMAIL}>",
        "asunto": asunto,
        "fechaEmision": fecha_emision,
        "folio": folio,
        "nombreDestinatario": socio_nombre,
        "runDestinatario": socio_rut,
        "estadoSolicitud": estado_label,
        "resumenEstado": f"Beneficio {folio} ({titulo_bono}) marcado como {estado_label}.",
        "cuerpoTexto": cuerpo_texto,
        "cuerpoHtml": cuerpo_html,
        "enviadoSmtp": enviado_smtp,
        "errorSmtp": error_smtp,
        "modoEnvio": "smtp_real" if enviado_smtp else "buzon_institucional",
    }
    (buzon or default_buzon_store).registrar(payload)
    return payload


def generar_correo_pago_finalizado(
    folio: str,
    tipo_tramite: str,
    socio_nombre: str,
    socio_rut: str,
    email_destino: Optional[str],
    monto_clp: int,
    metodo_pago: str,
    numero_documento: str,
    banco_emisor: str = "BancoEstado",
    fecha_pago: Optional[str] = None,
    enviar_smtp: bool = True,
    transport: Optional[SmtpTransportProtocol] = None,
    buzon: Optional[EmailBuzonProtocol] = None,
) -> Dict[str, Any]:
    """Envía correo oficial al socio indicando que su solicitud quedó PAGADA / FINALIZADA."""
    correo_final = (email_destino or "").strip()
    destinatario = (
        correo_final
        if correo_final
        else f"{socio_rut.replace('.', '').replace('-', '').lower()}@mperalillo.cl"
    )
    fecha_emision = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M")
    monto_fmt = f"${int(monto_clp):,.0f} CLP".replace(",", ".")
    es_cheque = "cheque" in (metodo_pago or "Cheque").lower()

    if es_cheque:
        instruccion_retiro = (
            f"Su solicitud ya se encuentra finalizada y su cheque N° {numero_documento} ({banco_emisor}) "
            f"por {monto_fmt} está listo. Le solicitamos retirarlo en nuestras instalaciones del Comité de Bienestar "
            f"presentando su cédula de identidad. Recuerde que el plazo legal en Chile para cobrar un cheque "
            f"es de 60 días corridos desde su fecha de emisión ({fecha_pago or fecha_emision[:10]})."
        )
        pasos = [
            "Acérquese a las oficinas del Comité de Bienestar de la I. Municipalidad de Peralillo con su cédula de identidad.",
            f"Retire el Cheque N° {numero_documento} y firme la colilla de recepción conforme.",
            "Cobre o deposite el cheque dentro del plazo legal de 60 días corridos desde su emisión para evitar su caducidad.",
        ]
    else:
        instruccion_retiro = (
            f"Su solicitud ya se encuentra finalizada. El pago por {monto_fmt} fue procesado mediante "
            f"{metodo_pago} (Comprobante N° {numero_documento} — {banco_emisor})."
        )
        pasos = [
            "Verifique el abono en su cuenta bancaria con el número de comprobante indicado.",
            "Puede descargar el comprobante oficial ingresando al Portal de Bienestar Municipal.",
        ]

    asunto = f"[Bienestar Peralillo] Solicitud {folio} Finalizada y Pagada ({monto_fmt})"
    cuerpo_texto = (
        f"Estimado/a {socio_nombre},\n\n"
        f"{instruccion_retiro}\n\n"
        f"- Trámite: {tipo_tramite}\n"
        f"- Folio: {folio}\n"
        f"- Monto pagado: {monto_fmt}\n"
        f"- Medio de pago: {metodo_pago} N° {numero_documento} ({banco_emisor})\n\n"
        f"Atentamente,\nComité de Bienestar — I. Municipalidad de Peralillo"
    )
    cuerpo_html = _envolver_html_institucional(
        folio=folio,
        fecha_emision=fecha_emision,
        badge_texto="SOLICITUD FINALIZADA • PAGADA",
        badge_bg="#dcfce7",
        badge_color="#166534",
        banner_bg="#0c2b45",
        banner_subtitulo=f"COMITÉ DE BIENESTAR • {tipo_tramite.upper()}",
        banner_titulo="Su solicitud se encuentra Finalizada y Pagada",
        saludo_nombre=socio_nombre,
        intro_html=instruccion_retiro,
        alerta_estado_html=(
            "<div style='background:#dcfce7;border:1px solid #86efac;border-radius:10px;padding:12px 14px;"
            "font-size:13px;color:#166534;font-weight:700;'>Estado: PAGADO / FINALIZADO</div>"
        ),
        filas_tabla=[
            ("Folio", folio),
            ("Tipo de Trámite", tipo_tramite),
            ("Monto Pagado", monto_fmt),
            ("Medio de Pago", f"{metodo_pago} N° {numero_documento}"),
            ("Banco Emisor", banco_emisor),
            ("Fecha de Emisión", fecha_pago or fecha_emision[:10]),
        ],
        pasos=pasos,
    )
    enviado_smtp, error_smtp = _despachar_correo(
        destinatario, asunto, cuerpo_texto, cuerpo_html, enviar_smtp, transport
    )
    payload = {
        "tipo": "pago_finalizado",
        "destinatario": destinatario,
        "remitente": f"{settings.SMTP_FROM_NAME} <{settings.SMTP_FROM_EMAIL}>",
        "asunto": asunto,
        "fechaEmision": fecha_emision,
        "folio": folio,
        "nombreDestinatario": socio_nombre,
        "runDestinatario": socio_rut,
        "estadoSolicitud": "PAGADO",
        "resumenEstado": f"Solicitud {folio} finalizada y pagada ({metodo_pago} N° {numero_documento}).",
        "cuerpoTexto": cuerpo_texto,
        "cuerpoHtml": cuerpo_html,
        "enviadoSmtp": enviado_smtp,
        "errorSmtp": error_smtp,
        "modoEnvio": "smtp_real" if enviado_smtp else "buzon_institucional",
    }
    (buzon or default_buzon_store).registrar(payload)
    return payload
