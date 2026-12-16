"""Build one reviewed immutable package, retaining independent ROM/ELF outputs.

Temporarily installs only the two new appearance slots and generated constants,
then restores the workspace files even if compilation fails. Never touches saves
or the existing Lumifin/RIPPLE artwork. Serialize all builds in this workspace.
"""
from __future__ import annotations

import argparse
import fcntl
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from genetics.adventure_package import ASSET_NAMES, content_header, verify_package
from genetics.individual_package import art_directory, combat_content_header, verify_compiled_combat
from hack_common import digest, write_json


def build(package: Path) -> Path:
    package=package.resolve()
    manifest=verify_package(package)
    output=package/"build"
    def retained():
      if (output/"build.json").exists():
        prior=json.loads((output/"build.json").read_text())
        if prior.get("exit_code")==0:
            if prior.get("adventure_package_sha256")!=manifest["package_sha256"]:
                raise ValueError("Successful build already exists with a different package binding")
            for info in prior["artifacts"].values():
                if digest(Path(info["path"]))!=info["sha256"]:
                    raise ValueError("Retained immutable ROM/ELF was changed")
            print(f"Reusing identical retained build: {output}")
            return True
      return False
    locks=ROOT/"artifacts/adventures"
    locks.mkdir(parents=True,exist_ok=True)
    with (locks/".build.lock").open("a+b") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if retained():
            return output
        combat = manifest.get("schema_version") == 2
        header = combat_content_header(manifest,package) if combat else content_header(manifest)
        installed={ROOT/"game/include/constants/aurora_adventure_content.h":header}
        folders=("aurora_family_one","aurora_family_two","aurora_family_three") if combat else ("aurora_family_one","aurora_family_two")
        for slot,folder in enumerate(folders,1):
            for name in ASSET_NAMES:
                source=art_directory(package,slot) if combat else package/f"slot-{slot}"
                installed[ROOT/"game/graphics/pokemon"/folder/name]=(source/name).read_bytes()
        backups={path:path.read_bytes() if path.exists() else None for path in installed}
        try:
            for path,data in installed.items():
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(data)
            subprocess.run([sys.executable,str(ROOT/"scripts/build-hack.py"),"--output-dir",str(output)],cwd=ROOT,check=True)
            report=json.loads((output/"build.json").read_text())
            rom=Path(report["artifacts"]["pokeemerald.gba"]["path"]).read_bytes()
            address=report["symbols"]["gAuroraAdventureIds"]-0x08000000
            expected=bytes.fromhex(manifest["adventure_id"]+manifest["package_sha256"]+"".join(m["individual_id"] for m in manifest["native_mapping"][:2]))
            if rom[address:address+128]!=expected:
                raise ValueError("Built ROM does not contain the exact package/full identity binding")
            if combat:
                verify_compiled_combat(manifest, package, report, rom)
            report.update(adventure_package_sha256=manifest["package_sha256"],adventure_id=manifest["adventure_id"],
                          adventure_package=str(package),native_mapping=manifest["native_mapping"],
                          compiled_variant=manifest["variant"])
            write_json(output/"build.json",report)
        except BaseException as error:
            if (output/"build.json").exists():
                failed=json.loads((output/"build.json").read_text())
                failed.update(exit_code=1,validation_error=f"Prepared package build did not complete: {error}")
                write_json(output/"build.json",failed)
            raise
        finally:
            for path,data in backups.items():
                if data is None: path.unlink(missing_ok=True)
                else: path.write_bytes(data)
    print(f"Prepared immutable adventure ROM: {output}")
    return output


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package",type=Path)
    args=parser.parse_args()
    build(args.package)
