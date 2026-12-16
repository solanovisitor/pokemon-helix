"""Ordinary-button helpers for the isolated adventure runner; no direct execution.

Import this module and call ``reorder_family_first(run)`` from an AdventureRun.
No emulator operations happen during import. A failed assertion stops before
the next input. The parent runner owns screenshots, saving, and final evidence.

PC transfer recipe for this GEN_LATEST configuration (fresh box-zero storage):
* PC modes: Move=0, Deposit=1, Withdraw=2, Items=3, Exit=4.
* Deposit mode starts party area=1, cursor=0, auto-action off. A opens its
  submenu; first entry STORE is A; then A chooses the visible box. Check box0
  was selected and its first two slots were empty. Deposit writes first-free.
* Party compacts without moving cursor: the next original lead now occupies0.
  Repeat A,A,A, waiting for Task_PokeStorageMain after each completed transfer.
* B opens Continue BOX operations (YES default). B again exits to PC mode menu.
  The menu remembers Deposit1: DOWN,A enters Withdraw2 (box area0/cursor0).
* A,A withdraws the visible box mon, automatically appending to the first empty
  party slot and hiding the party panel. It restores boxcursor0. RIGHT selects
  slot1; A,A withdraws the second. B,B returns to PC mode menu; B closes it.

These steps depend on visually checking box0. Existing snapshots omit current
box and the deposit box-picker value, so this module does not blindly automate
PC transfers. Verify exact species/personality/OT and box/slot after each step.
Never press SELECT (toggles auto-action) or select RELEASE.
"""
from __future__ import annotations


# AdoptAuroraAdventureFamily creates precisely these four non-field moves.
ADOPTED_MOVES = (55, 33, 39, 48)  # WATER_GUN, TACKLE, TAIL_WHIP, SUPERSONIC


def _native_key(mon):
    return mon["species"], mon["personality"], mon["ot_id"]


def _wait_task(run, task):
    return run.emu.wait(lambda state: run.task(state, task), timeout=15, description=task)


def reorder_family_first(run):
    """Open field party, swap mapped identities to0/1, close back to overworld.

    Works with the initial five-member party, and after both withdrawals append
    the family back at3/4. Uses identity-derived source positions; the only
    tracked UI position comes from the native fresh-menu reset and each swap's
    documented destination cursor. No active party submenu may be open.
    """
    initial = run.emu.state()
    run.require(run.free(initial), "Reorder starts in the unlocked overworld")
    family = run.family(initial)
    run.require(all(mon["box"] == -1 for mon in family), "Both family members must be in the party")
    run.require(all(tuple(mon["moves"]) == ADOPTED_MOVES for mon in family),
                "Reorder submenu assumptions require the original four non-field moves")
    expected = [_native_key(mon) for mon in family]
    original_collection = sorted(_native_key(mon) for mon in initial["companion"]["party"])
    run.party_open()
    _wait_task(run, "Task_HandleChooseMonInput")
    cursor = 0  # ChooseMonFromParty resets cursor when entered from START.
    for destination, key in enumerate(expected):
        state = run.emu.state()
        matches = [mon for mon in state["companion"]["party"] if _native_key(mon) == key]
        run.require(len(matches) == 1 and matches[0]["checksum_valid"], "Expected one valid mapped party member")
        source = matches[0]["slot"]
        if source == destination:
            continue
        direction = "DOWN" if source > cursor else "UP"
        for _ in range(abs(source - cursor)):
            run.press(direction, frames=3, settle=20)
        cursor = source
        run.press("A", frames=3, settle=30)
        _wait_task(run, "Task_HandleSelectionMenuInput")
        run.press("DOWN", frames=3, settle=20)  # SUMMARY then SWITCH.
        run.press("A", frames=3, settle=30)
        _wait_task(run, "Task_HandleChooseMonInput")
        # The destination cursor starts at source; LEFT always selects slot0.
        run.press("LEFT", frames=3, settle=20)
        for _ in range(destination):
            run.press("DOWN", frames=3, settle=20)
        run.press("A", frames=3, settle=150)
        _wait_task(run, "Task_HandleChooseMonInput")
        cursor = destination  # FinishTwoMonAction adopts slotId2.
        after = run.emu.state()["companion"]["party"]
        run.require(any(mon["slot"] == destination and _native_key(mon) == key for mon in after),
                    "Normal party swap did not place the intended native identity")
        run.require(sorted(_native_key(mon) for mon in after) == original_collection,
                    "Party identity inventory changed during reorder")
    party = run.emu.state()["companion"]["party"]
    run.require([_native_key(mon) for mon in sorted(party, key=lambda item: item["slot"])[:2]] == expected,
                "The two mapped family identities must lead the party")
    run.checkpoint("family-reordered-first-two")
    run.press("B", frames=3, settle=150)  # Return to field with START menu open.
    run.press("B", frames=3, settle=45)
    run.emu.wait(run.free, timeout=15, description="closed party and START menus")
    run.assert_legacy()
    return run.emu.state()
