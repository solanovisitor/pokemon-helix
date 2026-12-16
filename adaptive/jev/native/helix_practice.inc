@ Called from the already locked NOA RivalDone path. It never calls the first-duel helpers.
HelixPractice_EventScript_Offer::
	special GetHelixPracticeState
	goto_if_ne VAR_RESULT, 1, HelixPractice_Unavailable
	setvar VAR_0x8005, 0
	call HelixPractice_Ask
	goto_if_ne VAR_RESULT, YES, HelixPractice_Cancel
	setvar VAR_0x8005, 1
	call HelixPractice_Say
	closemessage
	special ShowHelixPracticeMenu
	goto_if_ne VAR_RESULT, 99, HelixPractice_Unavailable
	waitstate
	goto_if_ge VAR_RESULT, VAR_0x8009, HelixPractice_Cancel
	copyvar VAR_0x8004, VAR_RESULT
	setvar VAR_0x8005, 2
	call HelixPractice_Ask
	goto_if_ne VAR_RESULT, YES, HelixPractice_Cancel
	special PrepareHelixPractice
	goto_if_ne VAR_RESULT, 1, HelixPractice_Unavailable
	cleartrainerflag TRAINER_HELIX_PRACTICE
	trainerbattle_earlyrival TRAINER_HELIX_PRACTICE, RIVAL_BATTLE_HEAL_AFTER, HelixGenesisLab_Text_RivalDefeat, HelixGenesisLab_Text_RivalVictory
	special FinishHelixPractice
	goto_if_ne VAR_RESULT, 1, HelixPractice_NotRecorded
	setvar VAR_0x8005, 3
	goto HelixPractice_MessageEnd
HelixPractice_Unavailable:
	setvar VAR_0x8005, 4
	goto HelixPractice_MessageEnd
HelixPractice_Cancel:
	setvar VAR_0x8005, 5
	goto HelixPractice_MessageEnd
HelixPractice_NotRecorded:
	setvar VAR_0x8005, 6
HelixPractice_MessageEnd:
	call HelixPractice_Say
	closemessage
	releaseall
	end
HelixPractice_Say:
	special BufferHelixPracticeText
	msgbox gStringVar4, MSGBOX_DEFAULT
	return
HelixPractice_Ask:
	special BufferHelixPracticeText
	msgbox gStringVar4, MSGBOX_YESNO
	return
