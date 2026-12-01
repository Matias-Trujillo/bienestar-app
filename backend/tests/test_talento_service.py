"""Pruebas de validación y servicio del Módulo Vecino y Nuevo Talento (Trabaja con Nosotros — Ley 21.015)."""
import base64
import json
import httpx
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.talento import DocumentoCvTalento, PerfilTalentoVecino, PostulacionTalentoHistorial
from app.models.user import User, UserRole
from app.schemas.talento import OfertaLaboralIn, PostulacionTalentoIn
from app.services.email_service import (
    MAX_CV_SMTP_ATTACHMENT_BYTES,
    generar_correos_postulacion_talento,
)
from app.services.talento_service import TalentoService, calcular_sha256_bytes
from main import app


def _payload_valido(**overrides):
    cv_bytes = b"%PDF-1.4\n%CV prueba vecino talento\n"
    data = {
        "nombreCompleto": "Camila Andrea Rojas Soto",
        "run": "18.456.789-K",
        "email": "camila.rojas@gmail.com",
        "telefono": "+56 9 8765 4321",
        "direccion": "Av. Errázuriz 420",
        "comuna": "Peralillo",
        "resumenProfesional": "Profesional con 5 años de experiencia en gestión administrativa y atención ciudadana.",
        "educaciones": [
            {
                "institucion": "Instituto Profesional AIEP",
                "titulo": "Técnico en Administración Pública",
                "nivelEducacional": "Técnico Nivel Superior",
                "estadoEstudios": "Titulado/a",
                "anioInicio": 2018,
                "anioTermino": 2020,
            }
        ],
        "experiencias": [
            {
                "empresa": "Consultora Regional",
                "cargo": "Asistente Administrativa",
                "anioInicio": 2021,
                "actualmenteTrabajando": True,
                "funciones": "Gestión documental y atención de público.",
            }
        ],
        "cursos": [
            {
                "nombreCurso": "Excel Avanzado para Gestión",
                "institucion": "SENCE",
                "horas": 40,
                "anio": 2023,
            }
        ],
        "competenciaIds": [],
        "rentaEsperadaClp": 850000,
        "jornadaDeseada": "completa",
        "modalidadDeseada": "hibrida",
        "poseeDiscapacidadLey21015": True,
        "credencialRndSenadis": "RND-2026-00123",
        "aceptaTratamientoDatos": True,
        "cvFilename": "CV_Camila_Rojas.pdf",
        "cvContentType": "application/pdf",
        "cvDataBase64": "data:application/pdf;base64," + base64.b64encode(cv_bytes).decode("ascii"),
    }
    data.update(overrides)
    return data


def test_schema_rechaza_run_invalido():
    with pytest.raises(ValidationError):
        PostulacionTalentoIn(**_payload_valido(run="18.456.789-1"))


def test_schema_rechaza_formato_cv_invalido():
    with pytest.raises(ValidationError):
        PostulacionTalentoIn(**_payload_valido(cvFilename="virus.exe"))


def test_schema_rechaza_sin_aceptar_tratamiento_datos():
    with pytest.raises(ValidationError):
        PostulacionTalentoIn(**_payload_valido(aceptaTratamientoDatos=False))


@pytest.mark.asyncio
async def test_crear_postulacion_y_notificar_ambas_partes(db_session):
    competencias = await TalentoService.listar_competencias(db_session)
    assert len(competencias) >= 20

    payload = PostulacionTalentoIn(
        **_payload_valido(competenciaIds=[competencias[0].id, competencias[1].id])
    )
    out = await TalentoService.crear_postulacion(db_session, payload, ip_origen="10.0.0.5")

    assert out.folio.startswith("TAL-")
    assert out.tieneCv is True
    assert out.poseeDiscapacidadLey21015 is True
    assert len(out.competencias) == 2
    assert len(out.educaciones) == 1
    assert len(out.experiencias) == 1
    assert len(out.cursos) == 1
    assert out.notificaciones is not None
    assert out.notificaciones["postulante"]["destinatario"] == "camila.rojas@gmail.com"
    assert out.notificaciones["institucion"]["cvAdjunto"] is True


@pytest.mark.asyncio
async def test_publicar_oferta_y_postular_a_oferta(db_session, usuario_admin):
    oferta = await TalentoService.crear_oferta(
        db_session,
        OfertaLaboralIn(
            titulo="Administrativo/a de Atención Ciudadana",
            unidad="DIDECO",
            descripcion="Apoyo en gestión de público y orientación de beneficios municipales.",
            requisitos="Título técnico y manejo de Excel.",
            rentaReferencialClp=850000,
            jornada="completa",
            modalidad="presencial",
            vacantes=2,
            fechaCierre="2026-12-30",
            inclusivaLey21015=True,
        ),
        usuario_admin,
    )
    assert oferta.codigo.startswith("OFL-")
    assert oferta.activa is True

    postulacion = await TalentoService.crear_postulacion(
        db_session,
        PostulacionTalentoIn(**_payload_valido(ofertaId=oferta.id)),
    )
    assert postulacion.ofertaId == oferta.id
    assert oferta.titulo in (postulacion.ofertaTitulo or "")

    ofertas_activas = await TalentoService.listar_ofertas(db_session, solo_activas=True)
    assert len(ofertas_activas) == 1
    assert ofertas_activas[0].postulacionesCount == 1


@pytest.mark.asyncio
async def test_http_postular_a_oferta_sin_educacion_ni_experiencia_y_descarga_cv_con_tildes(
    db_session, usuario_admin
):
    """Regresión del error 500 (MissingGreenlet) cuando las secciones opcionales del Paso 2 vienen vacías."""
    oferta = await TalentoService.crear_oferta(
        db_session,
        OfertaLaboralIn(
            titulo="Contador Auditor Municipal",
            unidad="Dirección de Administración y Finanzas",
            descripcion="Gestión contable, control presupuestario y rendición de cuentas municipales.",
            requisitos="Título de Contador Auditor o Contador Público.",
            rentaReferencialClp=950000,
            jornada="completa",
            modalidad="presencial",
            vacantes=1,
            fechaCierre="2026-12-31",
            inclusivaLey21015=True,
        ),
        usuario_admin,
    )
    competencias = await TalentoService.listar_competencias(db_session)

    tesorero = User(
        rut="14.982.112-0",
        email="tesorero.talento@mperalillo.cl",
        nombre_completo="Roberto Morales P.",
        hashed_password="hashed_dummy_password",
        rol=UserRole.TESORERO,
        is_active=True,
        departamento="Finanzas Municipales",
        antiguedad="6 Años",
        meses_antiguedad=72,
    )
    db_session.add(tesorero)
    await db_session.commit()
    await db_session.refresh(tesorero)

    async def _override_db():
        yield db_session

    async def _override_tesorero():
        return tesorero

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = _override_tesorero
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            payload = _payload_valido(
                ofertaId=oferta.id,
                educaciones=[],
                experiencias=[],
                cursos=[],
                competenciaIds=[competencias[0].id],
                cvFilename="Currículum_José_Peralillo.pdf",
            )
            resp = await client.post("/api/v1/talento/postulaciones", json=payload)
            assert resp.status_code == 201, resp.text
            data = resp.json()
            assert data["ofertaId"] == oferta.id
            assert data["educaciones"] == []
            assert data["experiencias"] == []
            assert data["cursos"] == []
            assert len(data["competencias"]) == 1
            assert data["tieneCv"] is True

            # Tesorero puede listar postulaciones filtradas por oferta y descargar CV con tildes (RFC 5987)
            list_resp = await client.get(f"/api/v1/talento/postulaciones?oferta_id={oferta.id}")
            assert list_resp.status_code == 200
            listado = list_resp.json()
            assert len(listado) == 1
            assert listado[0]["folio"] == data["folio"]

            cv_resp = await client.get(f"/api/v1/talento/postulaciones/{data['folio']}/cv")
            assert cv_resp.status_code == 200
            assert "filename*=UTF-8''" in cv_resp.headers.get("content-disposition", "")
            assert cv_resp.content.startswith(b"%PDF-1.4")
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_postulacion_resiliente_si_falla_despacho_smtp(db_session, usuario_admin, monkeypatch):
    """Si el despacho SMTP lanza excepción inesperada, la postulación ya queda persistida sin error 500."""
    oferta = await TalentoService.crear_oferta(
        db_session,
        OfertaLaboralIn(
            titulo="Asistente Social DIDECO",
            unidad="DIDECO",
            descripcion="Orientación social y gestión de programas comunitarios para vecinos de Peralillo.",
            jornada="completa",
            modalidad="presencial",
            vacantes=1,
        ),
        usuario_admin,
    )

    def _boom(**_kwargs):
        raise RuntimeError("SMTP timeout simulado")

    monkeypatch.setattr("app.services.talento_service.generar_correos_postulacion_talento", _boom)

    out = await TalentoService.crear_postulacion(
        db_session,
        PostulacionTalentoIn(
            **_payload_valido(
                ofertaId=oferta.id,
                educaciones=[],
                experiencias=[],
                cursos=[],
            )
        ),
    )
    assert out.folio.startswith("TAL-")
    assert out.ofertaId == oferta.id
    assert out.notificaciones["postulante"]["enviadoSmtp"] is False
    assert "SMTP timeout simulado" in out.notificaciones["postulante"]["errorSmtp"]

    # Confirmar persistencia en BD pese al fallo de correo
    postulaciones = await TalentoService.listar_postulaciones(db_session, oferta_id=oferta.id)
    assert len(postulaciones) == 1
    assert postulaciones[0].folio == out.folio


@pytest.mark.asyncio
async def test_http_postulacion_multipart_binaria_y_descarga_con_content_length(
    db_session, usuario_admin, monkeypatch
):
    """Subida binaria multipart responde 201 rápido, expone cvTamanoBytes en listado y Content-Length al descargar."""
    oferta = await TalentoService.crear_oferta(
        db_session,
        OfertaLaboralIn(
            titulo="Encargado de Tesorería",
            unidad="DAF",
            descripcion="Apoyo operativo en conciliación bancaria, pagos y control presupuestario municipal.",
            jornada="completa",
            modalidad="presencial",
            vacantes=1,
        ),
        usuario_admin,
    )
    competencias = await TalentoService.listar_competencias(db_session)

    llamadas_bg = []
    monkeypatch.setattr(
        "app.services.talento_service._despachar_correos_talento_en_segundo_plano",
        lambda kwargs: llamadas_bg.append(kwargs),
    )

    async def _override_db():
        yield db_session

    async def _override_admin():
        return usuario_admin

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = _override_admin
    try:
        cv_binario = b"%PDF-1.4\n" + (b"0123456789ABCDEF" * 1024)  # ~16 KB binarios
        datos = _payload_valido(
            ofertaId=oferta.id,
            educaciones=[],
            experiencias=[],
            cursos=[],
            competenciaIds=[competencias[0].id],
        )
        datos.pop("cvFilename", None)
        datos.pop("cvContentType", None)
        datos.pop("cvDataBase64", None)

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/talento/postulaciones/multipart",
                data={"datos": json.dumps(datos)},
                files={"cv": ("CV_Binario_Peralillo.pdf", cv_binario, "application/pdf")},
            )
            assert resp.status_code == 201, resp.text
            creada = resp.json()
            assert creada["tieneCv"] is True
            assert creada["cvTamanoBytes"] == len(cv_binario)
            assert creada["notificaciones"]["postulante"]["enSegundoPlano"] is True
            assert creada["notificaciones"]["institucion"]["enSegundoPlano"] is True
            assert len(llamadas_bg) == 1
            assert llamadas_bg[0]["folio"] == creada["folio"]

            # Listado entrega cvTamanoBytes sin cargar el blob Base64
            list_resp = await client.get(f"/api/v1/talento/postulaciones?oferta_id={oferta.id}")
            assert list_resp.status_code == 200
            items = list_resp.json()
            assert len(items) == 1
            assert items[0]["cvTamanoBytes"] and items[0]["cvTamanoBytes"] > 0

            # Descarga retorna Content-Length exacto para la barra de progreso en frontend
            dl_resp = await client.get(f"/api/v1/talento/postulaciones/{creada['folio']}/cv")
            assert dl_resp.status_code == 200
            assert dl_resp.headers.get("content-length") == str(len(cv_binario))
            assert dl_resp.content == cv_binario
    finally:
        app.dependency_overrides.clear()


def test_umbral_smtp_5mb_y_fallback_sin_adjunto_garantizan_correo_institucional():
    """CV > 5 MB omite adjunto pesado y CV <= 5 MB reintenta sin adjunto si SMTP corta la conexión."""

    class _FakeTransport:
        def __init__(self, fallar_con_adjunto: bool = False):
            self.fallar_con_adjunto = fallar_con_adjunto
            self.envios = []

        def obtener_estado(self):
            return {"configurado": True, "user": "bperalillo@gmail.com"}

        def actualizar_configuracion(self, **_kwargs):
            return self.obtener_estado()

        def enviar_html(self, destinatario, asunto, cuerpo_texto, cuerpo_html, adjuntos=None, imagenes_inline=None):
            self.envios.append((destinatario, bool(adjuntos)))
            if self.fallar_con_adjunto and adjuntos:
                return False, "Server not connected"
            return True, None

    # Caso 1: CV pesado (> 5 MB) -> no adjunta por SMTP, llega liviano con aviso de plataforma
    tr_pesado = _FakeTransport()
    cv_pesado = b"%PDF-1.4\n" + (b"X" * (MAX_CV_SMTP_ATTACHMENT_BYTES + 256))
    res_pesado = generar_correos_postulacion_talento(
        folio="TAL-2026-90001",
        nombre_completo="Postulante Prueba",
        run_formateado="18.456.789-K",
        email_postulante="postulante@gmail.com",
        email_institucion="bperalillo@gmail.com",
        telefono="+56 9 1234 5678",
        direccion="Calle 1",
        comuna="Peralillo",
        resumen_profesional="Resumen profesional de prueba.",
        renta_esperada_clp=800000,
        jornada_label="Jornada Completa",
        modalidad_label="Presencial",
        competencias_texto="Gestión Administrativa",
        educacion_resumen="No informada",
        experiencia_resumen="No informada",
        cursos_resumen="No informados",
        cv_filename="CV_Pesado.pdf",
        cv_bytes=cv_pesado,
        cv_content_type="application/pdf",
        enviar_smtp=True,
        transport=tr_pesado,
    )
    assert res_pesado["postulante"]["enviadoSmtp"] is True
    assert res_pesado["institucion"]["enviadoSmtp"] is True
    assert res_pesado["institucion"]["cvAdjunto"] is False
    assert res_pesado["institucion"]["cvEnPlataforma"] is True
    assert tr_pesado.envios == [("postulante@gmail.com", False), ("bperalillo@gmail.com", False)]

    # Caso 2: CV liviano (<= 5 MB) donde SMTP falla al adjuntar -> fallback automático sin adjunto logra entrega
    tr_fallback = _FakeTransport(fallar_con_adjunto=True)
    res_fb = generar_correos_postulacion_talento(
        folio="TAL-2026-90002",
        nombre_completo="Postulante Fallback",
        run_formateado="18.456.789-K",
        email_postulante="postulante@gmail.com",
        email_institucion="bperalillo@gmail.com",
        telefono="+56 9 1234 5678",
        direccion="Calle 1",
        comuna="Peralillo",
        resumen_profesional="Resumen profesional de prueba.",
        renta_esperada_clp=800000,
        jornada_label="Jornada Completa",
        modalidad_label="Presencial",
        competencias_texto="Gestión Administrativa",
        educacion_resumen="No informada",
        experiencia_resumen="No informada",
        cursos_resumen="No informados",
        cv_filename="CV_Normal.pdf",
        cv_bytes=b"%PDF-1.4\ncontenido normal",
        cv_content_type="application/pdf",
        enviar_smtp=True,
        transport=tr_fallback,
    )
    assert res_fb["institucion"]["enviadoSmtp"] is True
    assert res_fb["institucion"]["cvAdjunto"] is False
    assert res_fb["institucion"]["cvEnPlataforma"] is True
    assert tr_fallback.envios == [
        ("postulante@gmail.com", False),
        ("bperalillo@gmail.com", True),
        ("bperalillo@gmail.com", False),
    ]


@pytest.mark.asyncio
async def test_perfil_unico_por_run_historial_y_deduplicacion_sha256(
    db_session, usuario_admin, monkeypatch
):
    """Un RUN mantiene 1 perfil único, acumula historial, evita duplicar CVs idénticos y versiona CVs distintos."""
    oferta_a = await TalentoService.crear_oferta(
        db_session,
        OfertaLaboralIn(
            titulo="Contador Auditor A",
            unidad="DAF",
            descripcion="Gestión contable y presupuestaria municipal para la dirección de finanzas.",
            jornada="completa",
            modalidad="presencial",
        ),
        usuario_admin,
    )
    oferta_b = await TalentoService.crear_oferta(
        db_session,
        OfertaLaboralIn(
            titulo="Analista Presupuestario B",
            unidad="SECPLA",
            descripcion="Análisis de presupuestos, proyectos municipales y control financiero.",
            jornada="completa",
            modalidad="hibrida",
        ),
        usuario_admin,
    )

    monkeypatch.setattr(
        "app.services.talento_service._despachar_correos_talento_en_segundo_plano",
        lambda _kwargs: None,
    )

    async def _override_db():
        yield db_session

    async def _override_admin():
        return usuario_admin

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = _override_admin
    try:
        cv_v1 = b"%PDF-1.4\n%CV Version 1 Unica\n"
        cv_v2 = b"%PDF-1.4\n%CV Version 2 Actualizada\n"
        sha_v1 = calcular_sha256_bytes(cv_v1)

        base_datos = _payload_valido(
            run="18.456.789-K",
            educaciones=[],
            experiencias=[],
            cursos=[],
        )
        base_datos.pop("cvFilename", None)
        base_datos.pop("cvContentType", None)
        base_datos.pop("cvDataBase64", None)

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Primera postulación a Oferta A con CV v1 -> crea perfil único
            r1 = await client.post(
                "/api/v1/talento/postulaciones/multipart",
                data={"datos": json.dumps({**base_datos, "ofertaId": oferta_a.id})},
                files={"cv": ("CV_v1.pdf", cv_v1, "application/pdf")},
            )
            assert r1.status_code == 201, r1.text
            d1 = r1.json()
            assert d1["perfilActualizado"] is False
            assert d1["tipoEvento"] == "POSTULACION_OFERTA"
            assert d1["cvReutilizado"] is False
            assert d1["totalPostulaciones"] == 1
            assert d1["documentosCvCount"] == 1

            # 2. Pre-chequeo SHA-256 detecta que el mismo CV ya existe para este RUN
            chk = await client.post(
                "/api/v1/talento/cv-check",
                json={"run": "18.456.789-K", "sha256": sha_v1},
            )
            assert chk.status_code == 200
            assert chk.json()["perfilExiste"] is True
            assert chk.json()["cvYaRegistrado"] is True

            # 3. Actualización a la misma Oferta A reutilizando SHA-256 SIN volver a subir bytes del CV
            r2 = await client.post(
                "/api/v1/talento/postulaciones/multipart",
                data={
                    "datos": json.dumps(
                        {
                            **base_datos,
                            "ofertaId": oferta_a.id,
                            "cvFilename": "CV_v1.pdf",
                            "cvSha256Reutilizado": sha_v1,
                        }
                    )
                },
            )
            assert r2.status_code == 201, r2.text
            d2 = r2.json()
            assert d2["perfilActualizado"] is True
            assert d2["tipoEvento"] == "ACTUALIZACION_OFERTA"
            assert d2["cvReutilizado"] is True
            assert d2["totalPostulaciones"] == 2
            assert d2["documentosCvCount"] == 1  # Cero archivos duplicados!

            # 4. 3er envío a la MISMA Oferta A en <10 días -> bloqueado HTTP 429
            r3_bloqueado = await client.post(
                "/api/v1/talento/postulaciones/multipart",
                data={
                    "datos": json.dumps(
                        {
                            **base_datos,
                            "ofertaId": oferta_a.id,
                            "cvFilename": "CV_v1.pdf",
                            "cvSha256Reutilizado": sha_v1,
                        }
                    )
                },
            )
            assert r3_bloqueado.status_code == 429

            # 5. Postulación a Oferta B con CV v2 distinto -> se anexa al mismo perfil y guarda 2ª versión de CV
            r4 = await client.post(
                "/api/v1/talento/postulaciones/multipart",
                data={"datos": json.dumps({**base_datos, "ofertaId": oferta_b.id})},
                files={"cv": ("CV_v2.pdf", cv_v2, "application/pdf")},
            )
            assert r4.status_code == 201, r4.text
            d4 = r4.json()
            assert d4["perfilActualizado"] is True
            assert d4["tipoEvento"] == "POSTULACION_OFERTA"
            assert d4["cvReutilizado"] is False
            assert d4["totalPostulaciones"] == 3
            assert d4["documentosCvCount"] == 2

            # Verificar integridad BD: exactamente 1 perfil, 2 documentos CV únicos, 3 entradas en historial
            assert (await db_session.scalar(select(func.count(PerfilTalentoVecino.id)))) == 1
            assert (await db_session.scalar(select(func.count(DocumentoCvTalento.id)))) == 2
            assert (await db_session.scalar(select(func.count(PostulacionTalentoHistorial.id)))) == 3

            # Oferta A cuenta 1 postulante único (pese a 2 envíos)
            ofertas = await TalentoService.listar_ofertas(db_session, solo_activas=True)
            mapa_counts = {o.id: o.postulacionesCount for o in ofertas}
            assert mapa_counts[oferta_a.id] == 1
            assert mapa_counts[oferta_b.id] == 1

            # Descarga histórica exacta: folio d1 entrega cv_v1 y folio d4 entrega cv_v2
            dl1 = await client.get(f"/api/v1/talento/postulaciones/{d1['folio']}/cv")
            dl4 = await client.get(f"/api/v1/talento/postulaciones/{d4['folio']}/cv")
            assert dl1.status_code == 200 and dl1.content == cv_v1
            assert dl4.status_code == 200 and dl4.content == cv_v2
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_limites_3_ofertas_distintas_2_espontaneas_y_ip_compartida_permitida(
    db_session, usuario_admin
):
    """Valida máx. 3 ofertas/30d, máx. 2 espontáneas/30d por RUN y permite varios RUNs desde misma IP."""
    ofertas = []
    for idx in range(1, 5):
        of = await TalentoService.crear_oferta(
            db_session,
            OfertaLaboralIn(
                titulo=f"Cargo Municipal {idx}",
                unidad="Municipalidad",
                descripcion=f"Descripción detallada del cargo municipal número {idx} en Peralillo.",
                jornada="completa",
                modalidad="presencial",
            ),
            usuario_admin,
        )
        ofertas.append(of)

    # 1. Mismo RUN postula a 3 ofertas distintas -> OK; 4ª oferta -> 429
    for idx in range(3):
        out = await TalentoService.crear_postulacion(
            db_session,
            PostulacionTalentoIn(**_payload_valido(run="18.456.789-K", ofertaId=ofertas[idx].id)),
            ip_origen="200.54.10.25",
        )
        assert out.ofertaId == ofertas[idx].id

    with pytest.raises(HTTPException) as exc_4ta:
        await TalentoService.crear_postulacion(
            db_session,
            PostulacionTalentoIn(**_payload_valido(run="18.456.789-K", ofertaId=ofertas[3].id)),
            ip_origen="200.54.10.25",
        )
    assert exc_4ta.value.status_code == 429

    # 2. Mismo RUN envía 2 postulaciones espontáneas -> OK; 3ª espontánea en 30 días -> 429
    for _ in range(2):
        out_esp = await TalentoService.crear_postulacion(
            db_session,
            PostulacionTalentoIn(**_payload_valido(run="18.456.789-K", ofertaId=None)),
            ip_origen="200.54.10.25",
        )
        assert out_esp.tipoEvento == "POSTULACION_ESPONTANEA"

    with pytest.raises(HTTPException) as exc_esp:
        await TalentoService.crear_postulacion(
            db_session,
            PostulacionTalentoIn(**_payload_valido(run="18.456.789-K", ofertaId=None)),
            ip_origen="200.54.10.25",
        )
    assert exc_esp.value.status_code == 429

    # 3. Otros RUNs distintos ayudados desde la MISMA IP compartida -> permitidos sin bloqueo
    for otro_run in ("12.345.678-5", "13.456.789-9", "14.982.112-0"):
        out_otro = await TalentoService.crear_postulacion(
            db_session,
            PostulacionTalentoIn(**_payload_valido(run=otro_run, ofertaId=ofertas[3].id)),
            ip_origen="200.54.10.25",
        )
        assert out_otro.ofertaId == ofertas[3].id
