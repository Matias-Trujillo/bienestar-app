"""Pruebas de validación y servicio del Módulo Vecino y Nuevo Talento (Trabaja con Nosotros — Ley 21.015)."""
import base64
import httpx
import pytest
from pydantic import ValidationError

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User, UserRole
from app.schemas.talento import OfertaLaboralIn, PostulacionTalentoIn
from app.services.talento_service import TalentoService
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
