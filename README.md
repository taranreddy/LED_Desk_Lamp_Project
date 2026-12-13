# LED Desk Lamp Manufacturing MES

This Python project implements a configurable manufacturing production line for
LED desk lamps. It follows a backend/domain model, Tkinter HMI, MES, InfluxDB,
Grafana, work-order recipes, rejection logging, and component genealogy.

## Product and process

One desk lamp contains four components:

1. Base
2. LED module
3. Adjustable or fixed arm
4. Shade or diffuser

The process is component making, component quality control, bin storage,
assembly, final inspection, electrical testing, packaging, and shipment.

## Run the HMI

```powershell
python mes_hmi.py
```

## Run InfluxDB and Grafana

```powershell
docker compose up -d
```

- Grafana: http://localhost:3000
- InfluxDB: http://localhost:8086
- Grafana login: `admin` / `ledlamp-admin`

The HMI publishes production and rejection counts to InfluxDB automatically
when the database is available.

## Run tests

```powershell
python -m unittest discover -s tests -v
```
