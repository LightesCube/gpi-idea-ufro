# Diagramas de la SRS (Revisión 4.0) y del informe de titulación

| Figura | Archivo fuente | Exportaciones | Herramienta |
|---|---|---|---|
| SRS Figura 1 / Informe Figura 4.1. Arquitectura de componentes y despliegue | fig_arquitectura_componentes.dot | .png (200 dpi), .svg | Graphviz |
| Figura 2. Despliegue de OpenProject 17 con Docker Compose | fig2_despliegue_contenedores.dot | .png (200 dpi), .svg | Graphviz |
| Figura 3. Procedimiento de descarga, instalación y puesta en marcha | fig3_instalacion_puesta_en_marcha.dot | .png (200 dpi), .svg | Graphviz |
| Figura 5. Secuencia de validación y carga (RF-01, RF-02) | fig5_secuencia_carga.mmd + mermaid.config.json | .png, .svg | Mermaid CLI |

Regenerar:

    dot -Tpng -Gdpi=200 fig_arquitectura_componentes.dot -o fig_arquitectura_componentes.png

    dot -Tpng -Gdpi=200 fig2_despliegue_contenedores.dot -o fig2_despliegue_contenedores.png
    dot -Tsvg fig2_despliegue_contenedores.dot -o fig2_despliegue_contenedores.svg
    dot -Tpng -Gdpi=200 fig3_instalacion_puesta_en_marcha.dot -o fig3_instalacion_puesta_en_marcha.png
    dot -Tsvg fig3_instalacion_puesta_en_marcha.dot -o fig3_instalacion_puesta_en_marcha.svg
    mmdc -i fig5_secuencia_carga.mmd -o fig5_secuencia_carga.png -c mermaid.config.json -w 1300 -s 2 -b white
    mmdc -i fig5_secuencia_carga.mmd -o fig5_secuencia_carga.svg -c mermaid.config.json -b white

Los .svg se pueden abrir y editar en draw.io (Archivo → Importar) o Inkscape.
En el repositorio del proyecto van en docs/diagramas/ (Apéndice H del SRS).
