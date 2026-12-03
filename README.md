# Observabilidad de pedidos con SigNoz

Una demo en Python en la que el servicio de **pedidos** consulta el stock a **inventario** por HTTP y ambos envían logs, métricas y trazas a un SigNoz local mediante OpenTelemetry.

```mermaid
flowchart LR
    A[Cliente] -->|POST /pedidos| B[Pedidos]
    B -->|GET /inventario| C[Inventario]
    B -. OTLP/HTTP .-> D[Recolector de SigNoz]
    C -. OTLP/HTTP .-> D
```

Pedidos genera un `request_id` y lo envía a inventario junto con `traceparent`, de modo que la entrada a pedidos, la llamada HTTP y la consulta de inventario aparecen como tres operaciones dentro de la misma traza.

## Instalación

Se necesita Git, Docker con contenedores Linux, Docker Compose **2.24.4 o posterior** y al menos 4 GB de memoria disponible para Docker.

```sh
git clone https://github.com/Vonchox/signoz-pedidos-demo.git
cd signoz-pedidos-demo
git clone --depth 1 --branch v0.128.0 https://github.com/SigNoz/signoz.git .signoz
```

La demo fija SigNoz en `v0.128.0` y utiliza los archivos de Compose de esa versión, mientras que `infra/signoz.local.yaml` publica solo la interfaz web en el equipo local y mantiene OTLP dentro de la red Docker `signoz-net`.

## Configuración

Los valores predeterminados permiten ejecutar la demo sin crear un archivo `.env`.

| Variable | Valor predeterminado | Para qué sirve |
| --- | --- | --- |
| `SIGNOZ_UI_PORT` | `18080` | Puerto local de la interfaz de SigNoz |
| `PEDIDOS_PORT` | `8000` | Puerto local de la API de pedidos |
| `LATENCIA_SIMULADA_MS` | `1200` | Pausa de inventario en el escenario `lento` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://otel-collector:4318` | Endpoint OTLP/HTTP visto desde los contenedores |

Si un puerto está ocupado puedes cambiarlo en un archivo `.env` en la raíz y usar el nuevo puerto al abrir la página o al llamar a la API desde el equipo anfitrión.

## Ejecución

1. Desde la raíz del repositorio, levanta SigNoz y después los dos servicios de la aplicación.

   ```sh
   docker compose -f .signoz/deploy/docker/docker-compose.yaml -f infra/signoz.local.yaml up -d
   docker compose up -d --build --wait
   ```

2. Abre [SigNoz local](http://127.0.0.1:18080), crea la cuenta administradora si es la primera vez, y confirma que el recolector esté listo antes de generar tráfico.

   ```sh
   docker compose exec -T pedidos python -c "from urllib.request import urlopen; print(urlopen('http://otel-collector:13133/', timeout=5).read().decode())"
   ```

   La primera vez ClickHouse y las migraciones pueden demorar, así que vuelve a ejecutar la comprobación hasta que aparezca `Server available`.

3. Ejecuta los casos desde el contenedor de pedidos, con lo que no hace falta instalar Python en el equipo anfitrión.

   ```sh
   docker compose exec -T pedidos python scripts/demo.py --repeticiones 3
   ```

   Cada línea de la salida incluye el estado HTTP, la duración, el `request_id` y el `trace_id` de la solicitud.

| Escenario | Qué ocurre | Respuesta | Evento representativo |
| --- | --- | --- | --- |
| `exito` | Inventario encuentra stock y pedidos confirma la operación | HTTP 201 | `INFO` — `pedido_confirmado` |
| `lento` | Inventario espera 1200 ms con la configuración inicial y luego responde | HTTP 201 | `WARNING` — `inventario_latencia_simulada` |
| `error` | Inventario lanza una excepción y devuelve HTTP 500 a pedidos | HTTP 502 al cliente | `ERROR` — `inventario_fallo_simulado` |

Puedes hacer una consulta individual desde PowerShell con el siguiente comando.

```powershell
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8000/pedidos' -ContentType 'application/json' -Body '{"producto":"CUADERNO","cantidad":2,"escenario":"lento"}'
```

El catálogo es ficticio y se usa para consultar disponibilidad, así que repetir la prueba no descuenta el stock.

## Evidencia y análisis en SigNoz

Las siguientes capturas se tomaron con la aplicación en Docker y los datos recibidos por la instancia local de SigNoz.

### Logs estructurados

En **Logs → Explorer** selecciona los últimos 30 minutos, busca los eventos `pedido_confirmado`, `inventario_latencia_simulada` y `inventario_fallo_simulado`, y abre una fila para ver sus atributos, como `request_id`, `producto`, `escenario` y el identificador de traza.

SigNoz muestra `WARNING` como `WARN`, y el mismo `request_id` permite relacionar el fallo original de inventario con `pedido_fallo_inventario`, que registra el HTTP 500 recibido por pedidos.

![Explorador de SigNoz con registros INFO, WARN y ERROR de los escenarios de pedidos](docs/capturas/logs.png)

![Detalle del aviso de latencia con el producto, el request_id y la espera de 1200 ms](docs/capturas/contexto-log.png)

Los registros también se pueden revisar como JSON en la consola de los contenedores.

```sh
docker compose logs --no-color pedidos inventario
```

### Traza distribuida del pedido lento

Copia el `trace_id` de la respuesta del escenario `lento` y abre `http://127.0.0.1:18080/trace/<trace_id>`, o busca la operación `POST /pedidos` desde el explorador de trazas.

En la captura, el pedido duró **1,21 s** y la consulta de inventario ocupó aproximadamente **1,20 s**, por lo que la espera se localiza en inventario aunque el pedido termine con HTTP 201.

![Traza lenta con el POST de pedidos y los dos spans de la llamada a inventario](docs/capturas/traza-lenta.png)

### Métricas

En **Metrics Explorer → Summary** busca `demo.solicitudes`, el contador de operaciones, y `demo.latencia.bucket`, parte del histograma que mide cuánto tarda cada operación en milisegundos.

En **Explorer** puedes filtrar por `service.name` y agrupar por `http.response.status_code` para comparar las respuestas exitosas con los errores, teniendo en cuenta que un único pedido genera una operación en cada servicio y sumar ambas series cuenta cada recorrido dos veces.

![Resumen de SigNoz con el histograma demo.latencia y el contador demo.solicitudes](docs/capturas/metricas.png)

## Detener la demo

```sh
docker compose down
docker compose -f .signoz/deploy/docker/docker-compose.yaml -f infra/signoz.local.yaml down
```

## Referencias técnicas

- [Despliegue de SigNoz con Docker en la versión fijada](https://github.com/SigNoz/signoz/blob/v0.128.0/deploy/docker/docker-compose.yaml)
- [Ingesta OTLP en SigNoz autogestionado](https://signoz.io/docs/ingestion/self-hosted/overview/)
- [Exportadores de OpenTelemetry para Python](https://opentelemetry.io/docs/languages/python/exporters/)
