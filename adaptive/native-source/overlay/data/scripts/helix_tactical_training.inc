HelixTraining_EventScript_Offer::
	setvar VAR_0x8005, 0
	call HelixTraining_Say
	closemessage
	special ShowHelixTrainingMenu
	goto_if_ne VAR_RESULT, 99, HelixTraining_Unavailable
	waitstate
	goto_if_eq VAR_RESULT, 0, HelixContentExpansion_EventScript_Offer
	goto_if_ne VAR_RESULT, 1, HelixTraining_Cancel
	setvar VAR_0x8005, 1
	call HelixTraining_Say
	setvar VAR_0x8005, 2
	call HelixTraining_Ask
	goto_if_ne VAR_RESULT, YES, HelixTraining_Cancel
	setvar VAR_0x8005, 3
	call HelixTraining_Ask
	goto_if_ne VAR_RESULT, YES, HelixTraining_Cancel
	setvar VAR_0x8004, 7
	special PrepareHelixPractice
	goto_if_ne VAR_RESULT, 1, HelixTraining_Unavailable
	cleartrainerflag TRAINER_HELIX_PRACTICE
	trainerbattle_earlyrival TRAINER_HELIX_PRACTICE, RIVAL_BATTLE_HEAL_AFTER, HelixGenesisLab_Text_RivalDefeat, HelixGenesisLab_Text_RivalVictory
	special FinishHelixPractice
	goto_if_ne VAR_RESULT, 1, HelixTraining_Unavailable
	setvar VAR_0x8005, 4
	goto HelixTraining_Feedback
HelixTraining_Cancel:
	setvar VAR_0x8005, 5
	goto HelixTraining_Feedback
HelixTraining_Unavailable:
	setvar VAR_0x8005, 6
HelixTraining_Feedback:
	call HelixTraining_Say
	closemessage
	releaseall
	end
HelixTraining_Say:
	special BufferHelixTrainingText
	msgbox gStringVar4, MSGBOX_DEFAULT
	return
HelixTraining_Ask:
	special BufferHelixTrainingText
	msgbox gStringVar4, MSGBOX_YESNO
	return
