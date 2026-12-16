HelixEngineFixture_Event::
	lock
	faceplayer
	msgbox HelixEngineFixture_Warning, MSGBOX_DEFAULT
	special ShowHelixEngineFixtureMenu
	goto_if_ne VAR_RESULT, 99, HelixEngineFixture_End
	waitstate
	goto_if_ge VAR_RESULT, 4, HelixEngineFixture_End
	copyvar VAR_0x8004, VAR_RESULT
	addvar VAR_0x8004, 1
	special PrepareHelixEngineFixture
	goto_if_ne VAR_RESULT, 1, HelixEngineFixture_End
	cleartrainerflag TRAINER_HELIX_ENGINE_FIXTURE
	trainerbattle_earlyrival TRAINER_HELIX_ENGINE_FIXTURE, RIVAL_BATTLE_HEAL_AFTER, HelixEngineFixture_Done, HelixEngineFixture_Done
	special FinishHelixEngineFixture
	msgbox HelixEngineFixture_Restored, MSGBOX_DEFAULT
HelixEngineFixture_End:
	closemessage
	releaseall
	end
HelixEngineFixture_Warning:
	.string "ENGINE TEST ROM ONLY.\nOrdinary temporary Pokémon.\pNo model or accepted Helix individual\nis used by these four fixtures.$"
HelixEngineFixture_Done:
	.string "Native engine fixture finished.$"
HelixEngineFixture_Restored:
	.string "Temporary party removed.\nNo fixture progress receipt is saved.$"
