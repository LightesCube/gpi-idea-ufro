# Diseño del panel GPI

Archivo de Figma (equipo «Diego Marillan»):
https://www.figma.com/design/IvQJZd5PbabKcGR444IFOz

El archivo tiene tres páginas:

- **Portada**: qué contiene el archivo, cómo está armado el sistema, las nueve pantallas y la paleta de colores.
- **Vistas del panel**: las nueve pantallas como marcos editables de 1360 px de ancho. También incluye el componente con el logo vectorial.
- **Funcionamiento**: mapa de navegación, ciclo de vida de un hito, escalera de avisos por correo y el proceso diario.

## Imágenes de esta carpeta

Son capturas del panel real (`src/gpi/panel.py`), tomadas con los datos sintéticos de prueba (`datos/muestra_sintetica.csv`, 20 proyectos y 108 hitos). La fecha de referencia es el 30-11-2026.

| Archivo | Pantalla |
|---|---|
| 01_ingreso.png | Ingreso con la clave del panel |
| 02_inicio.png | Resumen de la cartera e hitos que requieren atención |
| 03_proyectos.png | Cartera completa con búsqueda y filtros |
| 04_ficha_proyecto.png | Ficha: presupuesto, hitos y actualización de estado y saldo |
| 05_responsables.png | Carga por responsable y totales por fuente |
| 06_correos_y_avisos.png | Escalera de avisos, correos adicionales y registro de envíos |
| 07_ayuda.png | Uso diario y preguntas frecuentes |
| 08_informe_de_cierre.png | Informe imprimible, usado como respaldo para la rendición |
| 09_correo_de_aviso.png | Correo que recibe el responsable de un hito |

`logo_idea_ufro.svg` es el logo vectorizado a partir de `config/logo.png`. El componente de Figma usa una versión simplificada del mismo archivo.

Si el panel cambia, hay que volver a tomar las capturas y actualizar el marco que corresponda en Figma.
