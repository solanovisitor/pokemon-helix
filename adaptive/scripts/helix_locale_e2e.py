"""Additional ordinary-button locale views for an existing InterviewRun.

Import-only helper: this file never starts or controls an emulator by itself.
State assertions verify selection/preservation; screenshots still need human
review. Scope is these menus, not every vanilla conversation or graphical word.
"""
from __future__ import annotations

from copy import deepcopy


def _start_action(run, action, checkpoint=None):
    run.require(run.free(run.emu.state()), 'Locale menu entry requires free overworld')
    run.press('START', settle=60)
    run.emu.wait(lambda s: run.task(s, 'Task_ShowStartMenu'), description='locale Start menu')
    if checkpoint:
        run.checkpoint(checkpoint)
    for _ in range(16):
        state = run.emu.state()
        actions, cursor = state['start_menu_actions'], state['start_menu_cursor']
        run.require(0 <= cursor < len(actions), 'Invalid Start menu cursor')
        if actions[cursor] == action:
            break
        run.press('DOWN', frames=3, settle=12)
    else:
        raise AssertionError('Required locale Start menu action absent')
    run.press('A', frames=3, settle=180)


def _options(run, prefix):
    _start_action(run, 6, prefix + '-start-menu')
    run.emu.wait(lambda s: run.task(s, 'Task_OptionMenuProcessInput'),
                 description='locale classic Options')
    run.require(run.emu.state()['settings']['page'] == 0, 'Expected classic Options page')
    run.checkpoint(prefix + '-classic-options')
    run.press('R', frames=3, settle=30)
    run.require(run.emu.state()['settings']['page'] == 1, 'Helix settings page absent')
    run.checkpoint(prefix + '-helix-settings')
    run.press('B', frames=3, settle=120)
    run.close_menus()


def _trainer(run, prefix):
    # MENU_ACTION_PLAYER is 4. Local card: A flips front to back, then B flips
    # back to front; a second B exits. No card data is edited by these inputs.
    _start_action(run, 4)
    run.emu.wait(lambda s: run.task(s, 'Task_TrainerCard'), description='locale Trainer card')
    callback = run.emu.state()['callback2']
    run.checkpoint(prefix + '-trainer-front')
    run.press('A', frames=3, settle=180)
    run.emu.wait(lambda s: run.task(s, 'Task_TrainerCard')
                 and not run.task(s, 'Task_DoCardFlipTask'), description='locale Trainer card back')
    run.require(run.emu.state()['callback2'] == callback, 'Trainer card flip left its callback')
    run.checkpoint(prefix + '-trainer-back')
    run.press('B', frames=3, settle=180)
    run.emu.wait(lambda s: run.task(s, 'Task_TrainerCard')
                 and not run.task(s, 'Task_DoCardFlipTask'), description='locale Trainer card front again')
    run.press('B', frames=3, settle=180)
    run.close_menus()


def _bag_pockets(run, prefix):
    _start_action(run, 2)
    run.emu.wait(lambda s: run.task(s, 'Task_BagMenu_HandleInput'), description='locale Bag')

    def pocket_page(pocket):
        for _ in range(6):
            if run.emu.state()['companion']['bag_pocket'] == pocket:
                break
            run.press('RIGHT', frames=3, settle=60)
            run.emu.wait(lambda s: run.task(s, 'Task_BagMenu_HandleInput'),
                         description='locale Bag pocket transition')
        run.require(run.emu.state()['companion']['bag_pocket'] == pocket,
                    'Locale Bag pocket did not select requested page')

    for pocket in (0, 4):
        pocket_page(pocket)
        # These route seeds contain few items. Always issue at least five UP
        # presses, so the previous locale's CLOSE BAG cursor cannot hide the
        # medium/reader description. Refuse if the bounded navigation fails.
        for attempt in range(9):
            run.press('UP', frames=3, settle=30)
            if attempt >= 4 and run.emu.state()['companion']['bag_cursor'] == 0:
                break
        run.require(run.emu.state()['companion']['bag_cursor'] == 0,
                    'Locale Bag description did not return to its first row')
        for row in range(5):
            run.checkpoint(prefix + f'-bag-descriptions-pocket-{pocket}-row-{row}')
            run.press('DOWN', frames=3, settle=30)
    for pocket in range(5):
        pocket_page(pocket)
        run.checkpoint(prefix + '-bag-pocket-' + str(pocket))
    run.press('B', frames=3, settle=180)
    run.close_menus()


def _summary(run, prefix):
    # Same non-mutating Summary entry as inherited GenesisRun.summary(), with
    # an extra context-menu capture before A and all four authored page views.
    run.party_open()
    run.emu.wait(lambda s: run.task(s, 'Task_HandleChooseMonInput'), description='locale party menu')
    run.checkpoint(prefix + '-party')
    run.press('A', frames=3, settle=30)
    run.emu.wait(lambda s: run.task(s, 'Task_HandleSelectionMenuInput'),
                 description='locale party action menu')
    run.checkpoint(prefix + '-party-context-summary')
    party_callback = run.emu.state()['callback2']
    run.press('A', frames=3, settle=180)
    run.emu.wait(lambda s: s['callback2'] != party_callback
                 and not run.task(s, 'Task_HandleSelectionMenuInput')
                 and not run.task(s, 'Task_HandleChooseMonInput') and not run.overworld(s),
                 description='locale Summary entry')
    summary_callback = run.emu.state()['callback2']
    for page, label in enumerate(('info-types', 'skills', 'battle-moves-types', 'contest-moves-types')):
        if page:
            run.press('RIGHT', frames=3, settle=90)
        run.require(run.emu.state()['callback2'] == summary_callback,
                    'Summary view unexpectedly left its callback')
        run.checkpoint(prefix + '-summary-' + label)
        if page >= 2:
            run.press('A', frames=3, settle=90)
            run.emu.wait(lambda s: run.task(s, 'Task_HandleInput_MoveSelect'),
                         description='locale move detail selection')
            for move in range(4):
                if move:
                    run.press('DOWN', frames=3, settle=60)
                run.require(run.task(run.emu.state(), 'Task_HandleInput_MoveSelect'),
                            'Move detail view unexpectedly entered move reordering')
                run.checkpoint(prefix + '-summary-' + label + '-detail-' + str(move))
            # Only B leaves this selection: a second A could reorder moves.
            run.press('B', frames=3, settle=90)
            run.require(run.emu.state()['callback2'] == summary_callback
                        and not run.task(run.emu.state(), 'Task_HandleInput_MoveSelect'),
                        'Move detail cancellation did not return to Summary')
    # The existing observer has no Summary page-index field. Button order and
    # unchanged callback are asserted here; human review verifies the four pages.
    run.close_menus()


def _pokedex(run, prefix):
    """Browse the original list/search controls; B discards every parameter.

    The copied route seeds have the Hoenn dex. National-mode unlocks, an actual
    search and applying a sort order are outside this menu tour. Opening the
    dex increments Emerald's ordinary GAME_STAT_CHECKED_POKEDEX view counter.
    """
    _start_action(run, 0)
    if (run.emu.state().get('helixPokedex') or {}).get('open'):
        run.press('SELECT', frames=3, settle=180)
    run.emu.wait(lambda s: run.task(s, 'Task_HandlePokedexInput'),
                 description='locale original Pokedex list')
    run.checkpoint(prefix + '-pokedex-list')
    run.press('START', frames=3, settle=90)
    run.emu.wait(lambda s: run.task(s, 'Task_HandlePokedexStartMenuInput'),
                 description='locale Pokedex Start menu')
    run.checkpoint(prefix + '-pokedex-list-menu')
    run.press('B', frames=3, settle=90)
    run.emu.wait(lambda s: run.task(s, 'Task_HandlePokedexInput'),
                 description='locale Pokedex list menu cancelled')
    run.press('SELECT', frames=3, settle=180)
    run.emu.wait(lambda s: run.task(s, 'Task_HandleSearchTopBarInput'),
                 description='locale Pokedex search top bar')
    for index, name in enumerate(('search', 'shift', 'cancel')):
        if index:
            run.press('RIGHT', frames=3, settle=30)
        run.checkpoint(prefix + '-pokedex-top-' + name)
    run.press('LEFT', frames=3, settle=30)
    run.press('LEFT', frames=3, settle=30)
    run.press('A', frames=3, settle=60)
    run.emu.wait(lambda s: run.task(s, 'Task_HandleSearchMenuInput'),
                 description='locale Pokedex search fields')
    # These counts are the actual Hoenn search option arrays (excluding their
    # terminal sentinel). Each parameter uses B, so scrolling never commits it.
    for field, movement, count in (
        ('name', (), 10), ('color', ('DOWN',), 11),
        ('type-left', ('DOWN',), 19), ('type-right', ('RIGHT',), 19),
        ('order', ('DOWN',), 6),
    ):
        for button in movement:
            run.press(button, frames=3, settle=30)
        run.require(run.task(run.emu.state(), 'Task_HandleSearchMenuInput'),
                    'Pokedex field navigation left search menu')
        run.checkpoint(prefix + '-pokedex-field-' + field)
        run.press('A', frames=3, settle=60)
        run.emu.wait(lambda s: run.task(s, 'Task_HandleSearchParameterInput'),
                     description='locale Pokedex parameter list')
        for row in range(count):
            if row:
                run.press('DOWN', frames=3, settle=30)
            run.require(run.task(run.emu.state(), 'Task_HandleSearchParameterInput'),
                        'Pokedex parameter view unexpectedly committed or exited')
            run.checkpoint(prefix + f'-pokedex-{field}-option-{row}')
        run.press('B', frames=3, settle=60)
        run.emu.wait(lambda s: run.task(s, 'Task_HandleSearchMenuInput'),
                     description='locale Pokedex parameter cancelled')
        run.emu.command('release')
    run.press('B', frames=3, settle=60)
    run.emu.wait(lambda s: run.task(s, 'Task_HandleSearchTopBarInput'),
                 description='locale Pokedex fields cancelled')
    run.emu.command('release')
    run.press('B', frames=3, settle=180)
    run.emu.wait(lambda s: run.task(s, 'Task_HandlePokedexInput'),
                 description='locale Pokedex search cancelled')
    run.emu.command('release')
    run.press('B', frames=3, settle=180)
    run.close_menus()
    run.emu.wait(run.free, description='locale Pokedex returned to field')
    run.emu.command('release')


def verify_locale_ui(run):
    """View both locales, restore the initial preference, and mutate no gameplay."""
    run.boot_continue()
    initial = run.emu.state()
    original = initial['settings']['language']
    run.require(original in (0, 1), 'Invalid initial native language')
    run.require(run.report.get('host_bridge_loaded') is False, 'Locale route requires native-only run')
    before = deepcopy(run.invariant())
    receipt = run.lab()['raw'], run.interview()['raw'], run.lab()['medium'], run.lab()['reader']
    classic = initial['settings']['classic_raw']
    saved = initial['saved']
    request = initial['request']
    position = tuple(initial[k] for k in ('group', 'map', 'x', 'y'))
    first_checkpoint = len(run.report['checkpoints'])
    ordinary_saves = len(run.report.get('ordinary_saves', []))

    def preserved():
        state = run.emu.state()
        run.require(run.invariant() == before, 'Locale views changed gameplay or a companion')
        run.require((run.lab()['raw'], run.interview()['raw'], run.lab()['medium'], run.lab()['reader'])
                    == receipt, 'Locale views changed interview/assay/inventory')
        run.require(state['settings']['classic_raw'] == classic, 'Locale views changed classic settings')
        run.require(state['saved'] == saved and len(run.report.get('ordinary_saves', [])) == ordinary_saves,
                    'Locale helper unexpectedly saved the game')
        run.require(state['request'] == request and not state['settings']['available'],
                    'Locale views issued dialogue inference or received host acknowledgement')
        run.require(tuple(state[k] for k in ('group', 'map', 'x', 'y')) == position,
                    'Locale views moved the player')

    for language in (original, 1 - original):
        name = 'pt' if language else 'en'
        if run.emu.state()['settings']['language'] != language:
            run.language(name)
        run.require(run.emu.state()['settings']['language'] == language, 'Wrong locale before menu review')
        prefix = 'locale-' + name
        _options(run, prefix)
        preserved()
        _trainer(run, prefix)
        preserved()
        _bag_pockets(run, prefix)
        preserved()
        _summary(run, prefix)
        preserved()
        _pokedex(run, prefix)
        preserved()
    run.language('pt' if original else 'en')
    run.require(run.emu.state()['settings']['language'] == original, 'Locale route did not restore language')
    preserved()
    run.checkpoint('locale-original-language-restored')
    run.report.setdefault('locale_ui', []).append({
        'status': 'passed-input-and-state-assertions-pending-visual-review',
        'original_language': original, 'restored_language': original,
        'checkpoint_indices': [first_checkpoint, len(run.report['checkpoints']) - 1],
        'languages_viewed': [original, 1 - original],
        'scope': 'Start, classic Options, Helix settings, Trainer card front/back, five Bag pockets, party context, four Summary views and four move details on each move page; original Hoenn Pokedex list/menu, search top bar, all name/color/type/order parameter rows cancelled with B',
        'summary_page_assertion': 'button order and callback only; page labels/types require screenshot review',
        'ordinary_saves_added': 0, 'host_bridge_loaded': False,
        'pokedex_view_counter': 'Opening each locale view increments the ordinary checked-Pokedex statistic; no search/sort/parameter selection is committed.',
        'gameplay_preserved': True, 'interview_raw': receipt[1], 'lab_raw': receipt[0],
    })
    run.write_report()
