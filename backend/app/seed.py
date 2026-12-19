from app.database.session import SessionLocal
from app.models import Machine, Instrument
from app.database.schema_compat import ensure_schema

STATIONS = [
    ("DEPOSITION-PC", "Deposition PC", [("Sputtering system", "Thin-film deposition", "SPUTTERING")]),
    ("SULFURIZATION-PC", "Sulfurization PC", [("Sulfurization system", "Post-processing", "SULFURIZATION"), ("ThorCam", "Scientific camera", "THORCAM")]),
    ("HYPERSPECTRAL-PC", "Hyperspectral PC", [("Hyperspectral camera", "Optical characterization", "HYPERSPECTRAL")]),
    ("RAMAN-PC", "Raman PC", [("Raman spectrometer", "Raman spectroscopy", "RAMAN")]),
    ("SHEET-RESISTANCE-PC", "Sheet Resistance PC", [("Sheet resistance system", "Electrical characterization", "SHEET_RESISTANCE")]),
    ("XRD-PC", "XRD PC", [("XRD system", "X-ray diffraction", "XRD")]),
    ("SEM-EDS-PC", "SEM-EDS PC", [("SEM-EDS system", "Electron microscopy and EDS", "SEM_EDS")]),
    ("PROFILOMETRY-PC", "Profilometry PC", [("Profilometer", "Surface profilometry", "PROFILOMETRY")]),
]

def seed():
    ensure_schema()
    db = SessionLocal()
    try:
        for machine_id, name, instruments in STATIONS:
            machine = db.query(Machine).filter_by(machine_id=machine_id).first()
            if not machine:
                machine = Machine(machine_id=machine_id, name=name, description="SDL instrument station", location="Laboratory", status="unknown", is_online=None)
                db.add(machine); db.flush()
            for instrument_name, instrument_type, instrument_id in instruments:
                item = db.query(Instrument).filter_by(instrument_id=instrument_id).first()
                if not item:
                    db.add(Instrument(instrument_id=instrument_id, name=instrument_name, instrument_type=instrument_type, status="unknown", machine_id=machine.id))
                else:
                    item.machine_id = machine.id
        db.commit()
        print("SDL stations and instruments are ready.")
    finally:
        db.close()

if __name__ == "__main__": seed()
