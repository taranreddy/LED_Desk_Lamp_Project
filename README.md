# LED Bedside-Lamp Production Line

A Python simulation of a bedside lamp assembly line, based on the supplied
ball-pen production-line reference.

The lamp consists of four components: a base, stem, LED module, and shade.
Each component is manufactured and inspected before the good parts are
assembled. Finished lamps pass final inspection, an LED electrical test, and
packaging. Defective parts and failed lamps are counted and shown with the
reason for rejection.

## Run the HMI

```powershell
python hmi.py
```

Use **Start** to run the continuous simulation and **Stop** to pause production.
The HMI displays the current station, packaged-lamp count, total rejects, and a
rejection log.

## Run the backend simulation

```powershell
python prod.py
```

## Create the animated production-line GIF

Install the animation dependencies, then run:

```powershell
python -m pip install matplotlib pillow
python anim.py
```

This creates `led_bedside_lamp.gif` in the project folder.
