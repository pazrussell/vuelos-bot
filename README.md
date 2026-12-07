# ✈️ Bot de vuelos baratos por WhatsApp

Un chatbot de WhatsApp, como el de un banco o una prepaga. Le escribís "hola" desde tu WhatsApp de siempre y te arma alertas con preguntas:

```
🤖 ¡Hola, Juan! 👋 Soy tu bot de vuelos baratos. ¿Qué querés hacer?
   [✈️ Nueva alerta] [📋 Mis alertas] [❓ Ayuda]
👤 Nueva alerta
🤖 ¿A dónde querés viajar? 🌎
👤 bariloche
🤖 Perfecto, San Carlos de Bariloche ✅ ¿Desde qué ciudad salís?   [lista]
🤖 ¿Cuánto querés pagar como máximo por persona? 💸
👤 200 mil pesos
🤖 ¿Qué estás buscando?   [Solo vuelos] [Vuelos y paquetes] [Solo paquetes]
🤖 ¿Cada cuánto querés que revise? ⏰   [3 h / 6 h / 12 h / 1 vez por día]
🤖 Revisá tu alerta: … [✅ Confirmar] [❌ Cancelar]
```

Después revisa **Promociones Aéreas, Despegar y Turismocity** con la frecuencia que elegiste, y te escribe a ese mismo chat cuando aparece algo por debajo de tu tope. Si ponés el tope en pesos y la oferta está en dólares, convierte con la cotización del dólar tarjeta.

## Cómo está armado

| Pieza | Para qué | Dónde corre | Costo |
|---|---|---|---|
| Número del bot | El número al que le escribís | Meta (API oficial de WhatsApp, número de prueba) | Gratis |
| Servidor de chat (`bot/web.py`) | Recibe tus mensajes y contesta | Render | Gratis |
| Base de datos | Guarda tus alertas | Neon (Postgres) | Gratis |
| Buscador (`bot/checker.py`) | Revisa los sitios cada hora y te avisa | GitHub Actions | Gratis |

Tu celular no necesita nada especial: le escribís al bot desde tu WhatsApp de siempre.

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

El aviso que te llega con la plantilla dice algo así: *"✈️ Encontré una oferta para tu alerta a Madrid: US$ 890 en Despegar. Mirala acá: … Respondé VER para ver todas las ofertas."*

### 7. Activar la búsqueda automática

Andá a **Actions → "Buscar vuelos baratos" → Run workflow** para probarlo. Desde ahí corre solo **cada hora**, y cada alerta se revisa con la frecuencia que elegiste en el chat.

### 8. (Opcional) Respuestas instantáneas

El plan gratis de Render "duerme" el servidor después de 15 minutos sin uso. Cuando lo despertás, la primera respuesta puede tardar un minuto. Para evitarlo tenés dos opciones:

- Gratis: creá una tarea en <https://cron-job.org> que visite `https://vuelos-bot-xxxx.onrender.com/` cada 10 minutos.
- Pagando: el plan Starter de Render (US$ 7/mes) no duerme nunca.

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

Despegar y Turismocity cambian su diseño cada tanto y pueden bloquear servidores. Promociones Aéreas, que se lee por RSS, es la fuente más estable. Confirmá siempre fechas, equipaje e impuestos antes de comprar.
