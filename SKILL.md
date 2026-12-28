---
name: codec-forge-ui
description: Cambiar la interfaz de Codec Forge con su sistema de diseño.
---

# Interfaz de Codec Forge

Antes de tocar cualquier vista, token o componente, lee `DESIGN.md` en la raíz
del repositorio (`/opt/data/work/codec-forge/DESIGN.md`). Este archivo resume
el flujo operativo; `DESIGN.md` manda en valores y reglas.

## Cuándo se aplica

- Cualquier cambio en `static/style.css`, `static/index.html` o en el render
  de vistas de `static/app.js` (clases, estados, textos de controles).
- Cualquier revisión visual de la app (home, biblioteca, pendientes, cola,
  pruebas, perfiles, ajustes) en escritorio, tablet o móvil.
- La skill está instalada en `/opt/data/skills/software-development/codec-forge-ui/SKILL.md`. Para
  otra instalación de Hermes: copiar esa carpeta a `~/.hermes/skills/` (o al
  directorio de skills del perfil) y reiniciar la sesión. Crear solo un
  `SKILL.md` en la raíz del proyecto **no** la activa.

## Flujo obligatorio

1. **Investigar** la vista y las clases/Tokens existentes.
2. **Diseñar** según `DESIGN.md`; si falta un token, añadirlo a `:root` y
   documentarlo allí antes de usarlo.
3. **Desarrollar** el cambio en la rama de la tarea (nunca en `main`).
4. **Desplegar** en la instancia de pruebas: `static/` está montado por
   volumen en `mini PC:~/Docker/codec-forge/static`, así que basta
   `scp` de los ficheros tocados; un cambio en `app/*.py` sí requiere
   recrear el contenedor.
5. **Renderizar y capturar** con la app corriendo:
   ```sh
   cd /opt/data/work/codec-forge
   CF_APP_URL=http://192.168.2.127:8099/ CF_CDP_URL=http://192.168.2.127:9222 \
     python3 scripts/design_audit.py --out /tmp/auditoria
   ```
   Genera las 7 vistas × 3 anchos (1440, 768, 390) y `auditoria.json`.
6. **Auditar** las capturas afectadas con `vision_analyze`; no basta con leer
   el JSON: buscar desalineados, jerarquía, contraste, texto partido o
   controles tapados. El JSON avisa de desbordes horizontales y celdas de
   tabla.
7. **Corregir** y repetir captura/auditoría de la vista afectada.
8. **Validar**: `sh tests/run.sh` (625 pruebas, ~4 min) y auditoría con 21/21
   sin desbordes. `--theme` solo en instancia de pruebas: el selector guarda
   al instante; el script restaura el tema original, verifica que sigue igual
   tras terminar.

No se afirma haber auditado una vista sin captura real. Si el headless o la
app no están disponibles, decirlo y dejar la comprobación pendiente.

## Reglas de código

- Colores, radios, sombras, z-index y tamaños salen de los tokens de
  `:root`; los colores crudos solo viven en `:root` y en los bloques de tema.
- Espaciado en múltiplos de 4 px; la escala tipográfica es la de
  `--text-*`; no inventar valores.
- Componentes con los existentes (`.btn`, `.chip`, `.tab`, `.field`, tabla,
  tarjeta). No duplicar CSS ni crear una segunda barra de selección.
- Un campo es etiqueta + control dentro de `.field`; no separarlos con
  estilos que impidan que fluyan juntos.
- Los iconos de control se dibujan con máscara SVG y `currentColor`, no con
  emoji (en equipos sin fuente emoji salen como tofu).
- Al tocar el layout móvil: el elemento que se sale debe deslizarse en su
  propia caja (`overflow-x:auto`) o perder columnas secundarias; nunca
  ensanchar la página. `scrollWidth == innerWidth` es el criterio.
- Un `thead` fijo dentro de una caja con `overflow` se ancla mal: dentro de
  esa caja debe ser `position:static`.
- No cambies el tema del usuario al probar; el tema es ajuste persistente.

## Validación final (checklist)

- [ ] Rutas modificadas coherentes con `DESIGN.md` y en su rama.
- [ ] `auditoria.json`: 0 desbordamientos en 21 capturas.
- [ ] Revisión visual de las vistas afectadas en escritorio, tablet y móvil.
- [ ] Tema claro revisado si se tocó color.
- [ ] `sh tests/run.sh` en verde.
- [ ] Sin valores crudos nuevos fuera de `:root`/temas.
- [ ] Documentado en `DESIGN.md` cualquier componente o regla nueva.
