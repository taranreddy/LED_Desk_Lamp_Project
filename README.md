# LED Bedside-Lamp Production MES

A Python simulation and manufacturing execution system for producing LED
bedside lamps. Each lamp uses four tracked components: a base, stem, LED
module, and shade. Components are manufactured and quality-checked before
assembly; finished lamps pass final inspection, electrical testing, and
packaging.

## Run the HMI

```powershell
python hmi.py
```

The light sage-and-teal HMI supports:

- Work-order queues with editable targets and lamp-part variants.
- Built-in and locally saved recipes.
- Live line stage, batch progress, packaged quantity, rejection count, and yield.
- Rejection history with station and failure reason.
- Lamp genealogy linking each packaged lamp to component serials, variants,
  machine IDs, and timestamps.
- **Export production report PDF** for session totals, work orders, rejections,
  and genealogy.

The simulation runs work orders sequentially. Stop ends the active order; any
unfinished quantity is reported as partial production, and queued orders can
still be started. Configure a new queue after the current queue completes.
Production records are held in memory for the current application session and
are not retained after the app closes.

## Run the backend simulation

```powershell
python prod.py
```

## Run tests

```powershell
python -m unittest discover -s tests -v
```

## Create the animated production-line GIF

Install the animation dependencies, then run:

```powershell
python -m pip install matplotlib pillow
python anim.py
```

This creates `led_bedside_lamp.gif` in the project folder.
