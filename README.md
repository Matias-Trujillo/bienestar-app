# Portal Comité de Bienestar - Municipalidad de Peralillo

Aplicación web desarrollada para la gestión operativa y financiera del Comité de Bienestar de la Ilustre Municipalidad de Peralillo (Ley N° 19.754), junto con un portal ciudadano de postulación laboral (Ley N° 21.015).

Permite administrar afiliaciones, cargas familiares, reembolsos médicos, beneficios sociales individuales y masivos, control financiero con pagos bancarios mediante Excel, ofertas laborales y administración de usuarios con auditoría.

---

## Módulos principales

- **Acceso y doble vista:** inicio de sesión por RUT o correo, recuperación de contraseña, cambio obligatorio de clave temporal y selector de doble vista (`Vista Usuario` / `Vista Admin`) para miembros de la Directiva.
- **Afiliación y Cargas:** formulario de incorporación en línea, revisión directiva, alta directa individual, carga masiva de socios y datos bancarios mediante archivo CSV y gestión de cargas familiares.
- **Reembolsos Médicos:** control de período de carencia (6 meses), cupo anual de salud ($150.000), validación de boletas de hasta 30 días, ingreso por socio y atención presencial asistida.
- **Beneficios Sociales:** catálogo dinámico calculado sobre Sueldo Base Grado 15, postulación individual, postulación asistida y emisión masiva de Bono de Invierno y Bono de Navidad con simulación previa y control de saldo.
- **Aprobaciones:** bandeja unificada de solicitudes de reembolsos y beneficios pendientes, aprobados, pagados o rechazados, con restricción de probidad (ningún usuario puede aprobar sus propios trámites).
- **Control Financiero y Tesorería:** dashboard de caja real, subvenciones municipales en UTM, conciliación mensual de planilla 4% (Código 47), apartado unificado de pagos bancarios mediante Excel (`.xlsx`) con estados `POR_PAGAR`, `PAGADO` y `REBOTADO`, reversión de pagos erróneos y exportación de nómina 4% para RRHH.
- **Ofertas Laborales (Trabaja con Nosotros):** publicación de vacantes, postulación pública con carga de currículum, consolidación por RUN y consulta de estado.
- **Administración y Seguridad:** gestión de catálogo de bonos, usuarios, roles, datos bancarios, permisos por rol (Superusuario), bitácora de auditoría en solo lectura y configuración de correo SMTP en línea.

---

## Tecnologías utilizadas

| Componente | Tecnología |
| :--- | :--- |
| Frontend | Next.js 14 (App Router), React, TypeScript, Tailwind CSS |
| Backend | Python 3.11, FastAPI, Pydantic v2, SQLAlchemy 2.0 (asyncpg) |
| Base de datos | PostgreSQL 15 |
| Administración BD | pgAdmin 4 |
| Contenedores | Docker y Docker Compose |
| Pruebas | Pytest y pytest-cov |

---

## Requisitos previos

Para levantar el proyecto completo solo se necesita:

- [Git](https://git-scm.com/downloads)
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) instalado y en ejecución

Opcional (solo si deseas editar código localmente en VS Code sin errores de módulos faltantes o ejecutar el proyecto/pruebas fuera de Docker):

- [Node.js 18 o superior (LTS)](https://nodejs.org/)
- [Python 3.11](https://www.python.org/downloads/) (en Windows, marcar la opción *Add Python to PATH*)

---

## Cómo levantar el proyecto con Docker (recomendado)

Docker Compose levanta automáticamente los 4 servicios necesarios: base de datos PostgreSQL, backend FastAPI, frontend Next.js y pgAdmin 4.

### 1. Clonar el repositorio

```bash
git clone https://github.com/Matias-Trujillo/bienestar-app.git
cd bienestar-app
```

### 2. Construir y levantar los contenedores

Asegúrate de tener Docker Desktop abierto y ejecuta en la raíz de `bienestar-app`:

```bash
docker compose up --build
```

La primera vez tardará unos minutos mientras descarga las imágenes e instala las dependencias. Cuando termine, las tablas y las cuentas iniciales se crean automáticamente al iniciar el backend.

Si prefieres dejarlo corriendo en segundo plano y seguir usando la terminal:

```bash
docker compose up --build -d
```

### 3. Comandos útiles de Docker

```bash
docker compose ps                  # Ver el estado de los contenedores
docker compose logs -f             # Ver los logs en tiempo real (Ctrl + C para salir)
docker compose logs -f backend     # Ver solo los logs del backend
docker compose down                # Detener los contenedores conservando los datos
docker compose down -v             # Detener los contenedores y borrar los datos de la base de datos
```

### Levantamiento en modo producción (opcional)

El repositorio incluye un archivo `docker-compose.prod.yml` y una plantilla `.env.production.example` pensados para despliegue productivo:

```bash
cp .env.production.example .env.production
# Editar .env.production con claves seguras antes de iniciar
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build
```

---

## URLs de acceso local

Una vez levantados los contenedores, el sistema queda disponible en:

- **Portal Web (Frontend):** http://localhost:3000
- **API Backend (FastAPI):** http://localhost:8000
- **Documentación API (Swagger):** http://localhost:8000/api/v1/docs
- **Documentación API (ReDoc):** http://localhost:8000/api/v1/redoc
- **pgAdmin 4 (Base de datos):** http://localhost:8080
- **PostgreSQL directo:** `localhost:5432` (usuario `bienestar_user`, base de datos `bienestar_db`)

---

## Cuentas iniciales de prueba

Al iniciar el backend por primera vez (`backend/app/db/init_db.py`), el sistema crea automáticamente estas cuentas. Se puede iniciar sesión con el correo o con el RUT.

| Rol | Nombre | RUT | Correo | Contraseña |
| :--- | :--- | :--- | :--- | :--- |
| Superusuario | Super Administrador | 11.111.111-1 | superadmin@mperalillo.cl | `Super#2026` |
| Presidente | María Elena Soto | 12.345.678-5 | msoto@mperalillo.cl | `Presi#2026` |
| Secretario | Patricia Fuentes R. | 13.456.789-9 | pfuentes@mperalillo.cl | `Secre#2026` |
| Tesorero | Roberto Morales P. | 14.982.112-0 | rmorales@mperalillo.cl | `Teso#2026` |
| Admin / Directiva | Jorge Contreras L. | 16.234.567-2 | jcontreras@mperalillo.cl | `Admin#2026` |
| Auditor | Andrea Ibarra V. | 17.345.678-6 | aibarra@mperalillo.cl | `Audit#2026` |
| Socio | Carlos Valenzuela M. | 15.489.123-4 | cvalenzuela@mperalillo.cl | `Socio#2026` |

Para acceder a pgAdmin 4 en `http://localhost:8080`, las credenciales por defecto en desarrollo son `superadmin@mperalillo.cl` y `Super#2026`.

Importante: antes de pasar a un entorno productivo real, cambia estas contraseñas y reemplaza el valor de `SECRET_KEY`.

---

## Configuración del correo electrónico (SMTP)

No es necesario editar código ni archivos internos para activar el envío real de correos. Una vez levantado el proyecto:

1. Inicia sesión como Superusuario (o un rol con permiso de administración) y entra a **Administración -> Parámetros Base**.
2. En la sección **Configuración de Casilla Emisora del Sistema (SMTP)**, ingresa el correo emisor (por ejemplo, una cuenta Gmail o un correo institucional).
3. Si usas Gmail, debes activar la verificación en 2 pasos en tu cuenta Google, generar una **Contraseña de Aplicación de 16 letras** (hay un acceso directo en el mismo panel) y pegarla en el campo de contraseña SMTP.
4. Verifica servidor y puerto (en Gmail: `smtp.gmail.com` y puerto `587`), escribe tu correo en el campo de prueba y presiona **Guardar Todo y Enviar Correo de Prueba Ahora**.

La configuración queda guardada en la base de datos y comienza a funcionar de inmediato.

---

## Preparar dependencias locales para el editor (VS Code)

Como `node_modules` y el entorno virtual `venv` no se suben al repositorio, VS Code puede marcar imports en rojo aunque el proyecto funcione bien en Docker. Para instalar las dependencias localmente una sola vez desde `bienestar-app`:

En Windows (PowerShell):

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

En macOS / Linux:

```bash
bash setup.sh
```

Luego recarga la ventana de VS Code (`Ctrl + Shift + P` -> `Developer: Reload Window`).

---

## Ejecución local sin Docker (desarrollo manual)

Si prefieres ejecutar el backend y el frontend directamente en tu equipo (requiere tener PostgreSQL corriendo en `localhost:5432`):

### Backend

```bash
cd backend
python -m venv venv
```

Activar entorno virtual:

- Windows (PowerShell): `.\venv\Scripts\Activate.ps1`
- macOS / Linux: `source venv/bin/activate`

Instalar dependencias y levantar servidor:

```bash
python -m pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

### Frontend

```bash
cd frontend
npm install
npm run dev
```

---

## Pruebas unitarias y cobertura

El backend cuenta con pruebas automatizadas en `backend/tests/` que se ejecutan en memoria (SQLite async), por lo que no requieren levantar PostgreSQL ni Docker.

Desde la carpeta `backend`:

```bash
python -m pip install -r requirements.txt
python -m pip install pytest pytest-asyncio pytest-cov httpx aiosqlite
python -m pytest tests/ --cov=app --cov-report=term-missing
```

Al finalizar se muestra el resultado de todas las pruebas y el porcentaje de cobertura por archivo.

---

## Estructura del proyecto

```text
bienestar-app/
├── backend/
│   ├── app/
│   │   ├── api/v1/endpoints/     # Endpoints REST por módulo
│   │   ├── core/                 # Configuración, JWT, seguridad e interfaces
│   │   ├── db/                   # Sesión async e inicialización (init_db.py)
│   │   ├── models/               # Modelos SQLAlchemy ORM
│   │   ├── schemas/              # Esquemas Pydantic
│   │   └── services/             # Reglas de negocio, correos y finanzas
│   ├── tests/                    # Pruebas unitarias y de integración (pytest)
│   ├── Dockerfile
│   ├── Dockerfile.prod
│   ├── main.py
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── app/                  # Rutas: /, login, afiliacion, reembolsos,
│   │   │                         # beneficios, aprobaciones, finanzas,
│   │   │                         # ofertas, talento y admin
│   │   ├── components/           # Componentes organizados por módulo
│   │   ├── context/              # Contexto de autenticación y doble vista
│   │   ├── layouts/              # Sidebar, Header, BottomNav y MainLayout
│   │   ├── lib/                  # Cliente API y utilidades de formato
│   │   └── types/                # Tipos TypeScript
│   ├── Dockerfile
│   ├── Dockerfile.prod
│   └── package.json
├── deploy/                       # Configuración de servidores pgAdmin y despliegue
├── docs/                         # Documentación complementaria
├── scripts/                      # Scripts auxiliares
├── .env.production.example       # Plantilla de variables para producción
├── docker-compose.yml            # Entorno local/desarrollo con Docker
├── docker-compose.prod.yml       # Entorno productivo con Docker
├── setup.ps1                     # Instalador de dependencias locales (Windows)
├── setup.sh                      # Instalador de dependencias locales (Linux/macOS)
└── README.md
```
