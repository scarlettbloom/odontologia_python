# Odontología Dr. Wilson Montenegro — versión Django

Migración del proyecto **Spring Boot 3 / Java 17** (`Odontologia_java`) a **Django 5 / Python 3.12**.
Mantiene las mismas URLs, roles, reglas de negocio, vistas (Bootstrap 5), reportes PDF/Excel y correos.

## Arranque rápido
```powershell
# Solo si aparece un error por scripts deshabilitados:
# Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Configura DB_HOST, DB_PORT, DB_DATABASE, DB_USERNAME y DB_PASSWORD en .env
python manage.py migrate
python manage.py carga_masiva          # opcional: datos demo (admin@wilsonmontenegro.com / Demo123*)
python manage.py runserver             # http://localhost:8000
python manage.py test core             # 31 pruebas de reglas de negocio
```
La aplicación carga las variables de `.env` automáticamente. Antes de ejecutar `migrate`, crea una base de datos MySQL y un usuario con permisos sobre ella. Por ejemplo, desde el cliente `mysql`:
```sql
CREATE DATABASE drwilson_montenegro CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```
Usa `.env.example` como plantilla para las variables de conexión MySQL (`DB_HOST`, `DB_PORT`, `DB_DATABASE`, `DB_USERNAME`, `DB_PASSWORD`) y las demás opciones (`JWT_SECRET`, `GOOGLE_CLIENT_ID/SECRET`, `MAIL_USERNAME/PASSWORD`). MySQL es el motor predeterminado; SQLite solo se activa explícitamente con `DB_ENGINE=sqlite`.
`python manage.py migrate` crea las tablas de Django en MySQL. No copia automáticamente los registros de una base SQLite previa.
En MySQL, la migración `accounts.0003_emailaddress_mysql_constraints` aplica índices únicos con columnas generadas para conservar las reglas de correos principales y verificados de django-allauth. Si encuentra registros duplicados que infrinjan esas reglas, se detendrá antes de modificar la tabla; corrige esos datos y vuelve a ejecutar `migrate`.
El chequeo de Django puede seguir mostrando `models.W036`: describe sus restricciones condicionales nativas, no detecta los índices equivalentes añadidos por esta migración. El aviso se mantiene visible para no ocultar futuras restricciones condicionales.
Las altas desde `/register`, `/api/auth/registro` y `/admin/usuarios` crean un correo principal en `account_emailaddress`; el teléfono se guarda en `users.telefono`. Los correos actuales de empleados y administradores se marcan verificados automáticamente al crear o actualizar esas cuentas; `accounts.0005` aplica lo mismo a las cuentas existentes.
Los clientes deben verificar su correo antes de iniciar sesión. Empleados y administradores quedan verificados automáticamente y pueden recibir notificaciones de citas. Los clientes reciben el correo de bienvenida normal; al crear empleados y administradores se envía un enlace de un solo uso, válido por 24 horas, para definir su contraseña. Las solicitudes de restablecimiento envían correo a cuentas activas con correo verificado (clientes, empleados y administradores); las respuestas siguen siendo genéricas para no revelar si una cuenta existe. Nunca se envían contraseñas en texto plano. Los correos de confirmación/cancelación de citas se envían solo al cliente, empleados y doctor asignado con correo verificado; los administradores no reciben esos avisos. Los doctores se verifican con un enlace firmado y reciben una bienvenida como “Doctores”, sin contraseña ni cuenta de acceso. Aplica las migraciones `accounts.0005` y `citas.0004`/`citas.0005` con `python manage.py migrate`.
Primer administrador sin carga masiva: `python manage.py createsuperuser` (se crea con rol administrador).

## Equivalencias
| Spring Boot | Django |
|---|---|
| `model/*` (JPA) | `accounts`, `servicios`, `citas`, `inventario` → `models.py` (mismas tablas y columnas) |
| `service/*` | `*/services.py` (misma lógica) |
| `controller/*` (MVC) | `*/views.py` + `*/urls.py` (mismas rutas) |
| Thymeleaf | Plantillas Django en `templates/` |
| Spring Security + roles | `core.decorators.rol_requerido` + sesiones de Django |
| JWT en cookie HttpOnly | Sesión de Django (cookie HttpOnly, SameSite=Strict). JWT solo en `/api/auth/**` |
| OAuth2 Google | django-allauth (`/accounts/google/login/`) |
| BCrypt (`PasswordEncoder`) | Hash nativo de Django; **acepta hashes `$2a$` de Spring** y los re-hashea al primer login |
| iText 7 / Apache POI | ReportLab / openpyxl (`core/reportes.py`) |
| JavaMail | `django.core.mail` (`core/emails.py`) |
| `HiddenHttpMethodFilter` | `core.middleware.MethodOverrideMiddleware` (`_method=put|delete|patch`) |
| `NoStoreCacheFilter`, `SesionActivaPublicoInterceptor` | middlewares homónimos en `core/middleware.py` |
| `CargaMasivaRunner` | `manage.py carga_masiva` |

## Notas de migración
- **Datos existentes (MySQL de Spring):** las tablas/columnas coinciden, pero Django añade `last_login`, `is_superuser` y sus tablas de auth/sesiones. Lo más seguro: crear BD nueva, `migrate`, y copiar datos con `INSERT ... SELECT`. Las contraseñas BCrypt existentes siguen funcionando.
- `USE_TZ=False` y zona `America/Bogota`: igual que `LocalDateTime` de Java (sin conversión de zona).
- Aislamiento `SERIALIZABLE` de Java → bloqueo `select_for_update` por día al agendar (efectivo en MySQL/InnoDB; en SQLite no aplica).
- Bloqueo optimista `@Version` de Inventario → campo `version` incrementado en cada escritura + `select_for_update` al descontar/aumentar stock.
- En producción: `DJANGO_DEBUG=0`, `DJANGO_SECRET_KEY` propia, `COOKIE_SECURE=1`, servir `/static/` y `/uploads/` con Nginx/WhiteNoise, y ejecutar con gunicorn.

## Hallazgos del proyecto original (conservados o corregidos)
1. **El README Java describe un módulo de Ventas que no existe en el código** (no hay entidad, servicio ni controlador de ventas/compras). `descontar_stock`, `aumentar_stock` y `MovimientoStock` están implementados pero **ningún flujo los usa**; se migraron tal cual para cuando se construya ese módulo.
2. Las citas canceladas mantienen bloqueado su horario durante 10 minutos desde la cancelación, para permitir recuperarse de una cancelación accidental; después, el horario queda disponible. Las cancelaciones antiguas sin fecha de cancelación se consideran liberadas.
3. `application.yml` incluía un **secreto JWT por defecto en el repositorio** y credenciales de ejemplo: rotarlo. Aquí solo se lee del entorno (el valor por defecto es solo para desarrollo).
4. El dashboard Java fijaba el año 2026 como mínimo y por defecto; ahora el año por defecto es el actual (mínimo 2026).
5. Se corrigió que el mensaje "Esta cuenta esta desactivada." quedaba oculto tras "Credenciales invalidas" en el login web.
6. Los controladores Admin/Empleado de citas e historial estaban duplicados; ahora son una sola vista parametrizada por panel.
