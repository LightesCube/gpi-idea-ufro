# GPI · Gestor de Proyectos iDEA UFRO

Prototipo del trabajo de título **«Sistema de seguimiento de proyectos de un instituto universitario mediante la
integración de plataformas de código abierto y alertas tempranas»**, de Diego Marillán Cuevas (Ingeniería Civil
Informática, Universidad de La Frontera, 2026).

GPI reúne los proyectos adjudicados del instituto iDEA UFRO en **OpenProject Community 17.9**, que se usa sin modificar
su código, y le agrega componentes propios en Python. Estos componentes cargan la cartera desde la planilla del
instituto y avisan por correo, con anticipación, cada informe y cada boleta de garantía que está por vencer. También
ofrecen un panel para la coordinación con el saldo de cada proyecto y un informe de cierre como respaldo para la
rendición.

![Inicio del panel de GPI con la muestra sintética](docs/diseno/02_inicio.png)

## Para la comisión: qué revisar y dónde

| Documento | Archivo | Para qué sirve |
|---|---|---|
| Informe de titulación | [docs/informe/](docs/informe/) | Problema, metodología, resultados y discusión. La versión final se agrega al entregarla (etiqueta `entrega-final`) |
| Especificación de requisitos (SRS), Revisión 4.1 | [PDF](docs/srs/SRS_GPI_Rev4.1.pdf) · [Word](docs/srs/SRS_GPI_Rev4.1.docx) | Requisitos RF-01 a RF-13 y RNF-01 a RNF-08, casos de uso, pruebas P-01 a P-13 y acuerdos |
| Documento de arquitectura, Revisión 2.0 | [PDF](docs/arquitectura/Arquitectura_GPI_Rev2.0.pdf) · [Word](docs/arquitectura/Arquitectura_GPI_Rev2.0.docx) | Vistas 4+1, componentes C-01 a C-06, decisiones DA-01 a DA-09, calidad y riesgos |
| Vistas del panel | [docs/diseno/](docs/diseno/) · [Figma](https://www.figma.com/design/IvQJZd5PbabKcGR444IFOz) | Las nueve pantallas, el mapa de navegación, el ciclo de un hito y la escalera de avisos |
| Manual de uso | [PDF](docs/manual/Manual_de_uso_GPI.pdf) · [Word](docs/manual/Manual_de_uso_GPI.docx) | Paso a paso del panel y de OpenProject, con capturas de la muestra sintética |
| Diagramas | [docs/arquitectura/diagramas/](docs/arquitectura/diagramas/) · [docs/diagramas/srs/](docs/diagramas/srs/) · [docs/diagramas/proceso_actual/](docs/diagramas/proceso_actual/) | Fuentes editables (.dot, .mmd) y exportaciones (.png, .svg), incluido el modelo BPMN del proceso actual |
| Evaluación | [docs/externos/](docs/externos/) | Formato de consentimiento informado y formularios de la tarea cronometrada, los avisos y el SUS |
| Código y pruebas | [src/gpi/](src/gpi/) · [tests/](tests/) | Unas 3.100 líneas de Python y 46 pruebas automáticas |

Los PDF se generaron a partir de los archivos Word. La numeración de páginas del índice puede variar unos números
según el programa con que se abran.

**Datos.** Todos los proyectos, personas y montos del repositorio son **sintéticos** (`datos/muestra_sintetica.csv`,
20 proyectos y 108 hitos, marcados como «[SINTÉTICO]»). Las planillas reales del instituto, los correos de los
destinatarios y las credenciales no se versionan (ver `.gitignore`).

## Qué hace la plataforma y qué agrega GPI

| | OpenProject Community (sin cambios) | Componentes propios de GPI |
|---|---|---|
| Datos | Proyectos, hitos, roles, documentos adjuntos, carta Gantt | Carga y validación de la planilla del instituto (C-02), sin duplicar al repetirla |
| Avisos | Avisos por fecha hasta 7 días antes | Correos a 15, 10, 5, 3 y 1 días; desde los 3 días y en vencidos, con copia a la coordinación; vencidos cada 7 días (C-03) |
| Seguimiento | Listas y filtros genéricos | Panel de la cartera: lo urgente, saldo por proyecto y por fuente, proyectos por rendir, informe de cierre (C-03) |
| Operación | Despliegue oficial con Docker Compose | Instalación con una orden, configuración versionada (C-04), respaldo y restauración (C-05) |

GPI registra el presupuesto adjudicado y el saldo que informa el ejecutor. No lleva gastos ni rendiciones, que
corresponden a la entidad financiadora.

## Probarlo en un computador

Requisitos: macOS o Linux con **Docker** (en Docker Desktop, 8 GB de memoria en *Settings → Resources*).

```bash
git clone https://github.com/LightesCube/gpi-idea-ufro.git
cd gpi-idea-ufro
./gpi instalar
```

`./gpi instalar` genera el archivo `.env` con secretos aleatorios y levanta OpenProject con el Docker Compose oficial
(`infra/openproject`, rama `stable/17`). Después configura los tipos de hito y los atributos de proyecto, ejecuta las
pruebas, carga la muestra sintética y activa el panel y el servicio de avisos. La primera vez tarda entre 10 y 20
minutos. Al terminar muestra las direcciones y las claves:

| Qué | Dónde |
|---|---|
| Panel de la cartera | http://localhost:8090 |
| OpenProject | http://localhost:8080 |
| Buzón de correo de pruebas | http://localhost:8025 (aquí llegan todos los avisos) |

Después se crean los usuarios. Cada uno entra con **el mismo usuario y la misma clave** al panel y a OpenProject:

```bash
./gpi usuario admin                                # cambia la clave del administrador
./gpi usuario fabiola "Fabiola Apellido" correo@ufrontera.cl   # crea un usuario nuevo
```

La orden pide la clave dos veces (mínimo 10 caracteres) sin mostrarla en pantalla.

Para revisar solo las pruebas automáticas, sin Docker: `pip install -r requirements.txt && python -m pytest -q`.

## Órdenes principales

```bash
./gpi iniciar | detener | estado        # encender, apagar y revisar el sistema
./gpi validar datos/planilla.csv        # RF-01: valida la planilla e informa fila, campo y motivo
./gpi cargar  datos/planilla.csv        # RF-01: carga; repetirla actualiza y no duplica
python3 herramientas/convertir_seguimiento.py seguimiento.xlsx datos/seguimiento_idea.csv
                                         # convierte la planilla «Seguimiento - Avances Proyectos» del instituto (requiere openpyxl)
./gpi avisos                            # RF-08: avisos escalonados y de vencidos
./gpi resumen --forzar                  # RF-11: resumen semanal a la coordinación
./gpi consulta vencimientos --dias 30   # RF-09: hitos que vencen en los próximos días
./gpi consulta saldo                    # RF-06, RF-10: presupuesto y saldo por proyecto (CSV)
./gpi informe CODIGO                    # RF-10: informe de cierre de un proyecto
./gpi correo agregar nombre@ufrontera.cl  # correos que reciben todos los avisos
./gpi respaldo | restaurar ARCHIVO      # RF-13: respaldo de base de datos y adjuntos
./gpi pruebas                           # RNF-06: pruebas automáticas
```

El formato de la planilla, con una fila por hito, está en [`datos/LEEME.md`](datos/LEEME.md) y
[`datos/plantilla.csv`](datos/plantilla.csv).

## Estructura del repositorio

| Ruta | Contenido | Relación |
|---|---|---|
| `gpi` | Lanzador de órdenes | RNF-06 |
| `infra/openproject/` | Despliegue oficial de OpenProject (stable/17), sin cambios | C-01, C-06 |
| `infra/docker-compose.gpi.yml` | Superposición propia: idioma, correo y servicios de GPI | RNF-06 |
| `config/gpi.json` | Fuentes, tipos de hito, escalones de aviso, estados y colores del panel | C-04 |
| `config/configurar_openproject.rb` | Guion repetible que configura la plataforma | C-04 |
| `src/gpi/planilla.py`, `carga.py`, `cliente.py` | Validación, carga y cliente de la API v3 | C-02; RF-01 |
| `src/gpi/avisos.py`, `seguimiento.py`, `indicadores.py` | Avisos, resumen semanal e indicadores | C-03; RF-08 a RF-11 |
| `src/gpi/panel.py`, `acciones.py`, `informe.py` | Panel, acciones sobre hitos y saldo, informe de cierre | C-03; RF-05, RF-06, RF-10 |
| `tests/` | Pruebas automáticas y simulador de la API | RNF-06 |
| `datos/`, `scripts/generar_muestra.py` | Plantilla y muestra sintética | RF-01 |
| `docs/` | SRS, arquitectura, informe, diagramas y vistas | — |
| `resultados/`, `respaldos/` | Registros y respaldos generados al operar (no se versionan) | Capítulo 4; RF-13 |

## Seguridad y datos personales

- `.env` contiene los secretos y nunca se versiona (RNF-03). `.env.example` solo muestra las variables.
- Cada persona entra al panel con su usuario y clave, los mismos de OpenProject (`./gpi usuario`). El panel guarda
  solo una derivación de la clave (PBKDF2 con sal), en `datos/usuarios.json`, que no se versiona, y firma la sesión. Los cambios que hace (marcar un hito como cumplido, reabrirlo y actualizar
  el estado o el saldo) se guardan en OpenProject y quedan en su historial.
- Las planillas reales, el registro de avisos y los correos de los destinatarios contienen datos personales y no se
  versionan (Ley 19.628). El repositorio solo tiene la muestra sintética.

## Despliegue de evaluación y servidor definitivo

Durante la evaluación (diciembre de 2026) el prototipo corre en un servidor virtual temporal de la universidad
(Ubuntu Server 24.04 LTS, 4 vCPU, 8 GB, 100 GB SSD). Se instala con `./gpi servidor <IP o dominio>` y
`./gpi instalar --sin-muestra`; el SMTP institucional (puerto 587) se ajusta en `.env`.

Ese servidor se eliminará al término del segundo semestre de 2026, así que sus respaldos se descargan periódicamente a
un equipo externo. La instalación definitiva es un computador del instituto: se instala igual, se restaura el último
respaldo con `./gpi restaurar` y se programa el respaldo diario en un disco independiente. El detalle está en la
sección 7 del documento de arquitectura y en la sección 3.6.5 del informe.

## Autor

Diego Marillán Cuevas · Ingeniería Civil Informática · Universidad de La Frontera, Temuco, Chile.

OpenProject es software libre de OpenProject GmbH (GPLv3). Su despliegue oficial se incluye sin modificaciones en
`infra/openproject/`.
