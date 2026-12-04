# Usuarios, sesiones y permisos del panel

El panel tiene cuatro roles:

- El **administrador** entra con la credencial de Railway (`ADMIN` y `password`). Puede todo.
- Los **coordinadores** los crea el administrador. Tienen **todos los permisos del administrador** (importar, unir,
  eliminar o suprimir habitantes, editar cualquier campo de la ficha sin las restricciones del planillero, mapa y
  zonas, tablero, calidad, auditoría, ver los datos políticos, la cédula completa y los sensibles, crear planilleros y
  consultores…) **salvo** estas cosas, que son solo del administrador:
  - **descargar** datos de personas: la base única y lo filtrado en Excel, y los asistentes de una reunión en CSV.
    Los demás consultan en pantalla (la plantilla vacía de la planilla sigue disponible);
  - crear, editar, desactivar, reactivar o restablecer la clave de un **coordinador**;
  - **cambiar el rol** de cualquier usuario (el rol se fija al crearlo);
  - **eliminar** un usuario (`usuarios.eliminar`);
  - cambiar los **ajustes que son permisos**: presupuestos diarios, sesiones, política de contacto del consultor,
    datos sensibles, tope de cédulas dictadas, versión del compromiso, qué campos propios son sensibles y los del
    asistente (quiénes lo usan, si propone cambios, Mnemo para coordinadores, retención y mensajes por día). El
    coordinador los ve en **Ajustes**, en solo lectura;
  - **conectar o desconectar Mnemo** (Ajustes → Asistente): la cuenta de Mnemo cuyos modelos y créditos usa el
    asistente es la del administrador. El coordinador ve el estado de la conexión, sin el nombre ni el correo de esa
    cuenta (`agente.conectar`).
- Los **planilleros** (trabajo de campo) y los **consultores** (llaman y escriben) los crean el administrador o un
  coordinador en **Usuarios**.

El servidor impone todo esto (responde 403 «Su rol no permite esta acción»); la interfaz solo oculta lo que no se puede.

## Alta de un usuario

1. **Usuarios › Nuevo usuario**: usuario (minúsculas, números, punto, guion o guion bajo; de 3 a 40), nombre, rol,
   teléfono de contacto y **asignación** (barrios, veredas y áreas dibujadas en el mapa). El coordinador solo puede
   elegir planillero o consultor. Un coordinador no tiene asignación: trabaja sobre toda la base.
2. El panel muestra **una sola vez** una clave temporal de 12 caracteres, que vence a las **72 horas**. Entréguela en
   persona o por un medio seguro: no queda en la auditoría ni en ninguna pantalla.
3. En su primer ingreso, el usuario (también el coordinador) **cambia la clave** y **acepta el compromiso de
   confidencialidad**. Hasta hacerlo, solo puede abrir **Mi cuenta**.

No se pueden usar los nombres reservados (`sistema`, `consola`, `desconocido`, `admin`, `migracion`) ni el del
administrador, sin distinguir mayúsculas. Si al arrancar un usuario tiene el nombre del administrador, queda
desactivado y el registro lo dice.

## Acciones sobre un usuario

El coordinador ve a todos los usuarios y sus indicadores, pero solo actúa sobre planilleros y consultores: en la fila de
un coordinador no aparecen acciones, y **Cambiar rol** no aparece nunca.

| Acción | Efecto |
|---|---|
| Desactivar | No puede ingresar hasta que lo activen de nuevo; sus sesiones caen en la siguiente acción que haga. |
| Cambiar rol | Solo el administrador: coordinador, planillero o consultor. Cierra sus sesiones. Quien pasa a coordinador deja su asignación. |
| Restablecer clave | Nueva clave temporal (72 h). Cierra sus sesiones. |
| Cerrar sesiones | Cierra todas sus sesiones abiertas. |
| Desbloquear | Borra sus ingresos fallidos recientes (si se equivocó varias veces y quedó esperando). |
| Editar | Nombre, teléfono y asignación. No cierra sesiones: la asignación vale en la petición siguiente. |
| Eliminar | Solo el administrador, con una confirmación. Ya no puede entrar y **no se puede deshacer**. Lo que registró (fichas, acercamientos, planillas, auditoría) sigue a su nombre. Se borran su clave, su teléfono, su asignación, sus sesiones, sus conversaciones con el asistente y sus claves de MCP, y suelta las personas que tenía tomadas en la cola. Deja de salir en Usuarios (lo que hizo sigue en los totales del equipo) y en los selectores; su nombre de usuario no se puede volver a usar. |

Cambiar la clave del administrador en Railway cierra **todas** las sesiones, también las de los usuarios.

## Sesiones

- Las de coordinadores, planilleros y consultores duran como mucho **10 horas** (una jornada de campo), caen tras
  **60 minutos sin uso** y cada usuario tiene como mucho **2** abiertas: al abrir una tercera se cierra la más vieja.
  Los tres valores los cambia el administrador en **Ajustes** (`sesion.horas_max`, `sesion.inactividad_min`,
  `sesion.max_por_usuario`).
- Si la sesión vence con un formulario a medias, el panel pide la clave en un diálogo y guarda lo escrito; sin nada
  pendiente, vuelve a la pantalla de ingreso.
- Sin señal, una petición se corta a los 15 s (lecturas) o 30 s (escrituras) con «Sin conexión. Lo escrito sigue aquí;
  intente de nuevo». Los formularios envían una `Idempotency-Key`: reintentar no duplica nada.

## Ingreso y bloqueos

- Cinco fallos desde una misma red en 15 minutos hacen esperar a esa red. Un navegador que ya entró antes a **su**
  cuenta solo cuenta sus propios fallos: en una red compartida (datos móviles), los errores de otros no lo bloquean.
- No hay bloqueo por nombre de usuario: nadie puede dejar a otro sin entrar a propósito. Si un nombre suma más de 20
  fallos en 24 horas, el administrador ve la alerta **Ingresos** en Usuarios.
- La respuesta es la misma, y tarda lo mismo, para un usuario que existe y uno inventado.

## Permisos

El servidor decide: cada ruta de la API declara sus permisos (`app/acceso.py`, `PERMISOS`) y la interfaz solo oculta.
El permiso `agente.usar` (planilleros y consultores) deja entrar al asistente, pero solo si su rol está marcado en
**Ajustes → Asistente** (ver [`agente.md`](agente.md)). Conectar el asistente con Mnemo pide `agente.conectar`, que es
solo del administrador.

Los datos políticos de una ficha (el tipo de persona —líder, votante, concejal— y el «Liderado por») los ven y los
cambian el administrador y los coordinadores. El planillero solo suma, en las personas de su zona y en las que
registra: `personas.tipo` marca un tipo (al registrar, en Completar y en la ficha) y `lideres.asignar` busca al líder o
concejal en toda la campaña, por nombre (3 letras o más) o por la cédula completa, y se lo asigna; quitar un tipo o un
líder, la lista de líderes con sus conteos, los filtros por tipo y por líder, la columna de Habitantes y la exportación
siguen sin ser suyos. Si le cambia el barrio, la dirección o la ubicación a una persona que no era de su zona, eso no
se la vuelve de su zona. El consultor no tiene ninguno de los dos. Ver
[`reuniones-y-lideres.md`](reuniones-y-lideres.md#privacidad).

| Rol | Menú |
|---|---|
| Administrador y coordinador | Panel · Mapa 3D · Habitantes · Mi trabajo · Reuniones · Calidad de datos · Importar y exportar · Usuarios · Ajustes · Mi cuenta |
| Planillero | Mi trabajo (inicio) · Habitantes · Reuniones · Mi cuenta |
| Consultor | Mi trabajo (inicio) · Mi cuenta |

En el código, lo que el administrador hace con los datos se comprueba con `quien.puede(permiso)` o `quien.administra`
(administrador o coordinador), nunca con el nombre del rol; lo exclusivo del administrador son los permisos de
`SOLO_ADMIN` (`usuarios.coordinadores`, `usuarios.roles`, `permisos.modificar`, `exportar`, `agente.conectar` y
`usuarios.eliminar`). Un ajuste de permisos se valida con
`acceso.exigir_ajustes`.

Cada ficha o fila que el panel sirve, y cada líder que responde la barra del «Liderado por», queda en `lecturas`
(también las del administrador y los coordinadores).
No hay tope de personas consultadas por día para ningún rol: planilleros y consultores consultan y actualizan sin
frenarse (el ajuste «presupuesto diario» que se haya guardado antes ya no se aplica), y cada consulta queda en
`lecturas`. Las búsquedas y listas de planilleros y consultores tienen un límite de 120 consultas por minuto. El
administrador y los coordinadores no tienen límite de frecuencia.

## Indicadores

**Usuarios** muestra, para el periodo elegido (por defecto, los últimos 30 días), los de todos los usuarios, también
los coordinadores (los ven el administrador y los coordinadores):

- **Administración** (administrador y coordinadores): importaciones, exportaciones, fichas unidas, supresiones y
  usuarios creados. Lo que crean o editan en las fichas cuenta como en los planilleros.
- **Planilleros**: fichas creadas (y netas, sin las que se unieron por duplicadas), personas actualizadas (con las
  correcciones: datos que cambió sin completarlos; marcar un tipo de persona no es una corrección), personas con
  datos nuevos, datos completados por primera vez (cédula, teléfono, puesto, mesa…), teléfonos agregados,
  autorizaciones, asistencias, ubicadas y fichas vistas. Lo que se carga de una planilla con «Capturado por» cuenta
  para ese planillero. Vaciar un dato y volver a llenarlo no suma.
- **Consultores**: acercamientos (sin los anulados), personas, contactadas, por canal y por resultado, autorizaciones
  obtenidas, cédulas dictadas y fuera de horario.
- **Calidad**: números agregados que luego resultaron equivocados, cédulas en conflicto y fichas unidas por duplicadas.
- **Avance por zona**: por cada barrio, vereda o área asignada, sus responsables y el porcentaje de personas vigentes
  con cédula, con puesto y mesa, con teléfono usable y contactadas.

La serie por día (o semana, o mes) cuenta personas distintas en cada periodo: **no suma al total**. Cada usuario ve
los suyos en **Mi cuenta**. Los indicadores de los trabajadores son datos personales: el compromiso lo informa.

**De la cifra a las fichas.** Para ver *cuáles* son las fichas que alguien registró o modificó no hace falta contarlas
aquí: en **Habitantes**, la barra **Registradas y modificadas** (administrador y coordinadores) las lista por periodo
(hoy, ayer, 7 o 30 días, o dos fechas), por tipo (intervenidas, registradas o modificadas) y por persona del equipo, con
cuándo y quién registró cada una y cuál fue su último cambio, y se exportan a Excel (solo el administrador). En
**Usuarios**, las cifras «Creadas» y «Actualizadas» de cada fila, y los enlaces del detalle de un usuario, abren esa
lista ya filtrada; y el **Panel** abre con la actividad del equipo de hoy. La lista muestra las fichas que siguen
activas y cuenta como modificación cualquier cambio que quedó en el historial de la ficha (también una asistencia o
un acercamiento) que no sea su propio registro, así que su total puede diferir del indicador «Actualizadas», que solo
cuenta los cambios de datos. Lo cargado de una planilla es de quien la capturó, como en los indicadores.
Los filtros (`cambio_tipo`, `cambio_desde`, `cambio_hasta`, `cambio_por`) y el resumen
(`GET /api/personas/actividad`, con el permiso `usuarios.gestionar`) no son de planilleros ni consultores.

### El total de un periodo

En la barra de Habitantes, la cifra de cada periodo (*Hoy*, *Ayer*, *7 días*, *30 días*) y la del botón
**Intervenidas** (el de defecto) son el **total**: las personas registradas o modificadas en esos días, cada una una
sola vez (`las_dos` del resumen). **Registradas + Modificadas = Intervenidas**: «Modificadas» son las fichas que ya
existían antes del periodo y se cambiaron en él; la que se registró en el periodo y luego se modificó cuenta solo en
«Registradas». Lo mismo vale para cada persona del equipo («Quién»): sus registradas más sus modificadas son su total.
El Excel de esa lista trae a todas esas personas, y el aviso tras descargar dice cuántas lleva.

Crear, desactivar, eliminar o cambiar el rol de un usuario (también de un coordinador) queda en la auditoría con quién
lo hizo (`uid` y `rol`).

## Exportación

Exporta solo el administrador: `GET /api/exportar.xlsx` y `GET /api/reuniones/{id}/asistentes.csv` piden el permiso
`exportar`, que nadie más tiene (el coordinador, los planilleros y los consultores reciben 403 y no ven los botones). Las **listas** y los **datos sensibles** salen solo si se marcan y se
escribe un motivo; incluir a quien no autorizó admite un motivo opcional (por defecto, «operación interna»). Todo queda
en la auditoría, y lo buscado se guarda solo como su largo, nunca en claro.

Las exportaciones del panel (Habitantes, «Descargar base única» y el mapa) traen a **todas** las personas de lo
filtrado, también a quien marcó «No autorizó» (la autorización no cuenta para exportar ni para contar): las filas del
Excel son el total de la lista. La respuesta lo dice en la cabecera `X-Filas`, y el aviso tras descargar también
(«Excel con 798 personas»). Quien llame a `GET /api/exportar.xlsx` sin `incluir_sin_autorizacion=1` sigue recibiendo
lo filtrado sin quienes no autorizaron.
