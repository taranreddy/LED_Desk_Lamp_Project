# Table E10 Production Line

A Python simulation of a wooden-table production line, adapted from the
supplied ball-pen production reference. The line makes and inspects a tabletop,
leg set, apron set, and hardware kit; assembles and inspects each table; then
simulates wood finishing, curing, and packaging.

The desktop HMI shows production and reject counts, a live process diagram,
PID-controlled finish-curing oven status, and an oven alarm. It publishes
telemetry to InfluxDB, and the provisioned Grafana dashboard graphs oven
temperature, heater output, packaged tables, rejects, oven faults, and
production state. The oven is simulated; this project does not control real
heating equipment.

## Run the desktop HMI

Install the Python dependency and start the interface:

```powershell
python -m pip install -r requirements.txt
python hmi.py
```

The HMI connects to InfluxDB at `http://localhost:8086` by default. To run it
with the Docker services, start the stack below first. The local demo token is
the default; customize it by creating a root `.env` file from `.env.example`.

## Run the Docker stack

From the repository root, copy `.env.example` to `.env` if you want to change
the local demo credentials, then run:

```powershell
docker compose -f e10/docker-compose.yml up --build -d
```

This starts the `table-e10` telemetry producer, InfluxDB, and Grafana. Open
Grafana at <http://localhost:3000> and sign in with the values configured by
`GRAFANA_ADMIN_USER` and `GRAFANA_ADMIN_PASSWORD` in `.env` (defaults:
`admin` / `table-e10-local-admin`). The **Table E10 Production** dashboard is
provisioned automatically. The headless container producer and desktop HMI
appear as separate sources in its producer selector.

Stop the services with:

```powershell
docker compose -f e10/docker-compose.yml down
```

Data is retained in named Docker volumes. To remove the volumes and all stored
telemetry, use `docker compose -f e10/docker-compose.yml down -v`.

## Run the backend without the HMI

Run a short console production report:

```powershell
python prod.py
```

The container producer runs continuously and sends one telemetry sample per
second. Docker Compose starts it with InfluxDB and Grafana.
