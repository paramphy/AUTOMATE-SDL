"""Submit a test instruction to one Station's shared-folder inbox.

Examples:
  python examples/submit_task.py --shared Z:/SDL-SHARED --machine DEMO-PC --station PI_DEMO --instrument PI-DEMO --operation demo.estimate_pi --parameters '{"samples": 1000000, "seed": 7}'
  python examples/submit_task.py --shared Z:/SDL-SHARED --machine SULFURIZATION-PC --station THORCAM --instrument THORCAM --operation camera.capture --parameters '{"output_path":"data/EXP_0001/hyperspectral/thorcam_test.tif","exposure_ms":10,"gain":0}'
"""
from __future__ import annotations
import argparse, json, uuid
from datetime import datetime, timezone
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument('--shared', required=True, help='Root of SDL-SHARED')
p.add_argument('--machine', required=True, help='Physical computer MACHINE_ID')
p.add_argument('--station', required=True, help='Unique logical STATION_ID')
p.add_argument('--instrument', required=True, help='INSTRUMENT_ID controlled by the Station')
p.add_argument('--operation', required=True)
p.add_argument('--parameters', default='{}', help='JSON object')
p.add_argument('--experiment', default='EXP_DEMO')
p.add_argument('--sample', default='SAMPLE_DEMO')
p.add_argument('--instructions', default='Transfer/position the sample and prepare the instrument, then press Ready / Start.')
a = p.parse_args()
params = json.loads(a.parameters)
if not isinstance(params, dict):
    raise SystemExit('--parameters must decode to a JSON object')
task_id = 'task-' + uuid.uuid4().hex[:12]
task = {'task_id': task_id, 'experiment_id': a.experiment, 'sample_id': a.sample,
        'machine_id': a.machine, 'station_id': a.station, 'instrument_id': a.instrument, 'operation': a.operation,
        'parameters': params, 'operator_instructions': a.instructions,
        'created_at': datetime.now(timezone.utc).isoformat()}
inbox = Path(a.shared) / 'instructions' / a.station
inbox.mkdir(parents=True, exist_ok=True)
path = inbox / f'{task_id}.json'
with path.open('x', encoding='utf-8') as f:
    json.dump(task, f, indent=2)
print(f'Submitted {task_id}: {path}')
