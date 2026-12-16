"""Exercise both village site collisions with ordinary inputs; never writes RAM."""
from pathlib import Path
import argparse
import importlib.util

spec = importlib.util.spec_from_file_location('utility_collision_run', Path(__file__).with_name('run-helix-utility-e2e.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('directory', type=Path)
parser.add_argument('--label', required=True)
args = parser.parse_args()
run = module.UtilityRun(args.directory)
try:
    run.boot_continue()
    run.village()
    before = run.invariant()
    for name, point, facing in [('wall', (8, 9), 'UP'), ('reeds', (6, 20), 'DOWN')]:
        run.walk('HelixFieldVillage', point)
        run.press(facing, frames=8, settle=90)
        state = run.emu.state()
        run.require(run.map_of(state) == (75, 0) and (state['x'], state['y']) == point,
                    'Site collision allowed entry into solid work marker/bench')
        run.require(run.invariant() == before, 'Collision changed gameplay')
        run.checkpoint(args.label + '-' + name + '-collision')
except BaseException as error:
    run.report.setdefault('diagnostics', []).append(str(error))
    run.write_report()
    raise
finally:
    run.emu.command('release')
