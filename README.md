# ✈️ Bot de vuelos baratos por WhatsApp

Un chatbot de WhatsApp, como el de un banco o una prepaga. Le escribís "hola" desde tu WhatsApp de siempre y te arma alertas con estas preguntas:

1. ¿En qué fecha querés viajar? — un mes (*marzo*), varios meses (*de marzo a mayo*) o días (*del 10 al 20 de marzo*)
2. ¿Desde dónde salís?
3. ¿Hacia dónde viajás?
4. ¿Cuántas personas? — adultos y niños
5. ¿Vuelo directo o con escalas?
6. ¿Vuelos, paquetes o ambos? — y si es ida y vuelta o solo ida, qué equipaje llevás (mochila, carry on, valija) y cuántos días te quedás, si hace falta
7. ¿Cuánto estás dispuesto a pagar **en total**?
8. ¿Cada cuánto reviso? — 15 o 30 minutos, 1, 3, 6 o 12 horas

**Al confirmar la alerta busca en el momento**, y después en cada revisión te escribe **siempre con al menos 3 opciones**: 🎉 si algo entra en tu presupuesto (si hay menos de 3, completa con las más baratas que se pasan un poco), o 🔎 las más baratas que encontró. Desde *Mis alertas* también podés tocar **🔎 Buscar ahora**.

Equipaje: en Kayak el precio ya suma el carry on o la valija. Google Flights y Aerolíneas muestran la tarifa básica, y el mensaje lo marca como *sin equipaje*.

## Dónde busca

| Sitio | Qué trae | Cómo |
|---|---|---|
| Google Flights | Precio total exacto para tus fechas, pasajeros y escalas | Navegador |
| Kayak | Más barato directo / con escalas (por persona × pasajeros) | Navegador |
| Aerolíneas Argentinas | Rutas que vuela Aerolíneas | Navegador |
| Promociones Aéreas | Ofertas y paquetes publicados | RSS |
| Secret Flying | Tarifas error y promos que salen de tu ciudad | RSS |

Despegar, Turismocity, Almundo/Avantrip, Flybondi, JetSMART y Skyscanner **bloquean los servidores** (probado en dic. 2026: muestran "verificá que no sos un robot"), así que no se pueden consultar automáticamente.

## Cómo está armado

| Pieza | Para qué | Dónde corre | Costo |
|---|---|---|---|
| Número del bot | El número al que le escribís | Meta (API oficial de WhatsApp, número de prueba) | Gratis |
| Servidor de chat (`bot/web.py`) | Recibe tus mensajes y contesta | Render | Gratis |
| Reloj | Visita `/cron` cada 5 min: mantiene despierto el servidor y lanza las búsquedas (y al instante cuando creás una alerta o tocás *Buscar ahora*) | cron-job.org | Gratis |
| Base de datos | Guarda tus alertas | Neon (Postgres) | Gratis |
| Buscador (`bot/checker.py`) | Revisa los sitios y te escribe | GitHub Actions | Gratis |

Tu celular no necesita nada especial: le escribís al bot desde tu WhatsApp de siempre.

## Actualización a la versión 2 (si ya tenías la versión 1 funcionando)

1. **Token de GitHub para lanzar búsquedas**: github.com → tu foto → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate new token. Nombre `vuelos-bot-cron`, vencimiento el máximo, *Repository access*: Only select repositories → `vuelos-bot`, *Permissions → Repository permissions → Actions*: **Read and write**. Copialo. 📝 `GH_DISPATCH_TOKEN`
2. **Render → vuelos-bot → Environment**: agregá `GH_DISPATCH_TOKEN` (el token), `GH_REPO` = `pazrussell/vuelos-bot` y `CRON_KEY` = una frase secreta que inventes (sin espacios). Guardá.
3. **cron-job.org**: creá una cuenta gratis → *Create cronjob* → URL `https://vuelos-bot.onrender.com/cron?key=TU_CRON_KEY` → cada **5 minutos** → Create.
4. **Plantillas**: en GitHub → Actions → "Crear plantilla de WhatsApp (una sola vez)" → Run workflow. Crea la nueva plantilla `resumen_alerta` (la vieja la deja como está).
5. Las alertas de la versión 1 no se pasan a la versión 2: creá las tuyas de nuevo desde el chat.

---

## Paso a paso (unos 45 minutos, una sola vez)

Mientras avanzás, anotá en un bloc de notas los datos marcados con 📝. Los vas a pegar en Render y en GitHub.

### 1. Base de datos en Neon

1. Entrá a <https://neon.com> y creá una cuenta gratis. No pide tarjeta.
2. Creá un proyecto, por ejemplo `vuelos-bot`. Como región, elegí **US West 2 (Oregon)**, la misma que usa Render, así el bot contesta más rápido.
3. Tocá **Connect** y copiá la *connection string*. Empieza con `postgresql://…`
   📝 `DATABASE_URL`

### 2. App de WhatsApp en Meta

1. Entrá a <https://developers.facebook.com> con tu cuenta de Facebook y registrate como desarrollador.
2. **Mis apps → Crear app**. Elegí el caso de uso de WhatsApp o el tipo **Empresa** (Business), ponele un nombre y creala.
3. Agregá el producto **WhatsApp** y entrá a **WhatsApp → Configuración de la API** (API Setup). Ahí vas a ver:
   - Un **número de prueba** (+1 555…). Es el número del bot.
   - **Identificador del número de teléfono** (Phone number ID). 📝 `WA_PHONE_NUMBER_ID`
   - **Identificador de la cuenta de WhatsApp Business** (WABA ID). 📝 `WA_WABA_ID`
4. En **Para** (To), tocá **Administrar lista de números** y agregá **tu** celular. Te llega un código por WhatsApp para verificarlo.
5. Agendá en tu celular el número de prueba del paso 3, por ejemplo como "Bot Vuelos".
6. **Token permanente.** El token que aparece en esa pantalla vence en 24 h, así que hay que crear uno que no venza:
   1. Entrá a <https://business.facebook.com> → **Configuración** → **Usuarios del sistema** → **Agregar**. Ponele un nombre y rol **Administrador**.
   2. Tocá **Asignar activos**. Elegí tu **app** con control total y tu **cuenta de WhatsApp** con control total.
   3. Tocá **Generar token**. Elegí tu app, vencimiento **Nunca**, y marcá los permisos `whatsapp_business_messaging` y `whatsapp_business_management`.
   📝 `WA_TOKEN`
7. En developers.facebook.com, entrá a **Configuración de la app → Básica → Clave secreta de la app** y tocá Mostrar. 📝 `WA_APP_SECRET`
8. Inventá una frase secreta cualquiera, por ejemplo `vuelos-baratos-2027`. 📝 `WA_VERIFY_TOKEN`

### 3. Subir el código a GitHub

1. Creá un repositorio **privado** en <https://github.com/new>.
2. Tocá *uploading an existing file* y subí todo lo que hay dentro de la carpeta `vuelos-bot`, **incluida la carpeta oculta `.github`**.
   - Windows: Explorador → Ver → Mostrar → Elementos ocultos.
   - Mac: Cmd + Shift + punto.

### 4. Servidor de chat en Render

1. Entrá a <https://render.com> y creá una cuenta gratis con tu GitHub.
2. Andá a **New → Blueprint** y elegí tu repo. Render lee `render.yaml` y te pide 5 valores: `DATABASE_URL`, `WA_TOKEN`, `WA_PHONE_NUMBER_ID`, `WA_VERIFY_TOKEN` y `WA_APP_SECRET`. Pegalos.
3. Tocá **Apply** y esperá a que diga *Live*. Copiá la dirección del servicio, algo como `https://vuelos-bot-xxxx.onrender.com`.

### 5. Conectar WhatsApp con tu servidor

1. En developers.facebook.com, entrá a tu app → **WhatsApp → Configuración** (Configuration) → **Webhook** → **Editar**.
2. Completá:
   - **URL de devolución de llamada:** `https://vuelos-bot-xxxx.onrender.com/webhook`
   - **Token de verificación:** tu `WA_VERIFY_TOKEN`
3. Tocá **Verificar y guardar**. Si Render estaba dormido puede tardar un minuto: si falla, probá de nuevo.
4. En **Campos del webhook**, suscribite a **messages**.

**Probalo:** mandale "hola" al número del bot. Te tiene que contestar con el menú. 🎉

### 6. Plantilla para los avisos

WhatsApp solo deja que un bot te escriba libremente durante 24 h después de tu último mensaje. Pasado ese tiempo, los avisos tienen que salir con una **plantilla** aprobada por Meta.

1. En GitHub, en tu repo: **Settings → Secrets and variables → Actions → New repository secret**. Cargá:
   - `DATABASE_URL`
   - `WA_TOKEN`
   - `WA_PHONE_NUMBER_ID`
   - `WA_WABA_ID`
2. Andá a **Actions → "Crear plantilla de WhatsApp (una sola vez)" → Run workflow**.
3. La aprobación suele tardar entre minutos y unas horas. Podés ver el estado en el **Administrador de WhatsApp → Plantillas de mensajes**. Se llama `alerta_vuelo`.

El aviso que te llega con la plantilla dice algo así: *"✈️ Encontré una oferta para tu alerta a Madrid: US$ 1.890 en total en Google Flights. Mirala acá: … Respondé VER para ver todas las ofertas."*

### 7. Reloj y búsqueda automática

Seguí los pasos 1 a 3 de **"Actualización a la versión 2"** (arriba): token de GitHub, variables en Render y tarea en cron-job.org cada 5 minutos. Con eso:

- el servidor nunca se duerme (las respuestas son instantáneas), y
- cada alerta se revisa con la frecuencia que elegiste en el chat.

El horario propio de GitHub queda solo como respaldo: GitHub avisa que puede atrasarlo o saltearlo.

---

## Comandos del chat

- `hola` / `menu`: menú principal
- `cancelar`: corta lo que estás haciendo
- `ver`: muestra el detalle de las últimas ofertas
- `ayuda`: explica cómo funciona

## Límites del número de prueba de Meta

- Solo puede chatear con hasta 5 números verificados (paso 2.4). Para vos alcanza, y podés sumar a tu familia.
- El nombre que ves en el chat es un número +1 555, no "Vuelos Bot". Para tener un número propio con nombre, hay que verificar una empresa en Meta y cargar un medio de pago. Ahí cada mensaje tiene un costo chico.
- Las plantillas creadas con el número de prueba no se pasan a un número real. Habría que volver a crearlas.

## Si algo no anda

- **El bot no contesta:** fijate en Render → Logs. Revisá que el webhook esté suscripto a `messages` y que tu número esté en la lista del paso 2.4.
- **Error 131030** (número no permitido): tu número no está en la lista de destinatarios. Con celulares argentinos, el bot ya reintenta solo con y sin el 9.
- **No llegan avisos después de 24 h:** la plantilla `alerta_vuelo` todavía no está aprobada (paso 6).
- **Una fuente no trae precios:** en cada corrida de Actions podés bajar el artefacto `debug`, con capturas de lo que vio el navegador. Cada fuente está en `bot/sources/`.
- **Tests:** `pip install -r requirements.txt && pytest`

Los buscadores cambian su diseño cada tanto: si uno deja de traer precios, en el registro de cada corrida de Actions se ve qué texto leyó el bot de cada página. Promociones Aéreas y Secret Flying, que se leen por RSS, son las fuentes más estables. Confirmá siempre fechas, equipaje e impuestos antes de comprar.
