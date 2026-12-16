HelixContentExpansion_EventScript_Offer::
	setvar VAR_0x8005, 0
	call HelixContentExpansion_Say
	closemessage
	setvar VAR_0x8007, 0
	special ShowHelixContentExpansionMenu
	goto_if_ne VAR_RESULT, 99, HelixContentExpansion_Unavailable
	waitstate
	goto_if_eq VAR_RESULT, 0, HelixPractice_EventScript_Offer
	goto_if_eq VAR_RESULT, 1, HelixContentExpansion_Talo
	goto_if_eq VAR_RESULT, 2, HelixContentExpansion_Brisa
	goto HelixContentExpansion_Cancel
HelixContentExpansion_Talo:
	setvar VAR_0x8004, 5
	goto HelixContentExpansion_Trial
HelixContentExpansion_Brisa:
	setvar VAR_0x8004, 6
HelixContentExpansion_Trial:
	setvar VAR_0x8005, 1
	call HelixContentExpansion_Ask
	goto_if_ne VAR_RESULT, YES, HelixContentExpansion_Cancel
	special AcceptHelixExpansionTrial
	goto_if_ne VAR_RESULT, 1, HelixContentExpansion_Unavailable
	setvar VAR_0x8005, 2
	call HelixContentExpansion_Ask
	goto_if_ne VAR_RESULT, YES, HelixContentExpansion_Cancel
	special PrepareHelixPractice
	goto_if_ne VAR_RESULT, 1, HelixContentExpansion_Unavailable
	cleartrainerflag TRAINER_HELIX_PRACTICE
	trainerbattle_earlyrival TRAINER_HELIX_PRACTICE, RIVAL_BATTLE_HEAL_AFTER, HelixGenesisLab_Text_RivalDefeat, HelixGenesisLab_Text_RivalVictory
	special FinishHelixPractice
	goto_if_ne VAR_RESULT, 1, HelixContentExpansion_Unavailable
	setvar VAR_0x8005, 3
	goto HelixContentExpansion_Feedback
HelixContentExpansion_EventScript_Station::
	lockall
	call HelixDynamic_OfferResume
	setvar VAR_0x8007, 1
	special ShowHelixContentExpansionMenu
	goto_if_ne VAR_RESULT, 99, HelixContentExpansion_Unavailable
	waitstate
	goto_if_eq VAR_RESULT, 0, HelixContentExpansion_PreviousStation
	goto_if_ne VAR_RESULT, 1, HelixContentExpansion_Cancel
	special GetHelixContentExpansionState
	goto_if_eq VAR_RESULT, 65535, HelixContentExpansion_Unavailable
	goto_if_ge VAR_RESULT, 179, HelixContentExpansion_Installed
	goto_if_eq VAR_RESULT, 178, HelixContentExpansion_Choose
	setvar VAR_0x8006, 0
	special PrepareHelixExpansionField
	goto_if_ne VAR_RESULT, 1, HelixContentExpansion_NoClues
	setvar VAR_0x8005, 6
	call HelixContentExpansion_Ask
	goto_if_ne VAR_RESULT, YES, HelixContentExpansion_Cancel
	special CommitHelixExpansionField
	goto_if_ne VAR_RESULT, 1, HelixContentExpansion_Unavailable
HelixContentExpansion_Choose:
	setvar VAR_0x8005, 7
	call HelixContentExpansion_Say
	closemessage
	setvar VAR_0x8007, 2
	special ShowHelixContentExpansionMenu
	goto_if_ne VAR_RESULT, 99, HelixContentExpansion_Unavailable
	waitstate
	goto_if_eq VAR_RESULT, 0, HelixContentExpansion_Warm
	goto_if_eq VAR_RESULT, 1, HelixContentExpansion_Paced
	goto HelixContentExpansion_Cancel
HelixContentExpansion_Warm:
	setvar VAR_0x8006, 1
	goto HelixContentExpansion_Install
HelixContentExpansion_Paced:
	setvar VAR_0x8006, 2
HelixContentExpansion_Install:
	special PrepareHelixExpansionField
	goto_if_ne VAR_RESULT, 1, HelixContentExpansion_Unavailable
	setvar VAR_0x8005, 8
	call HelixContentExpansion_Ask
	goto_if_ne VAR_RESULT, YES, HelixContentExpansion_Cancel
	special CommitHelixExpansionField
	goto_if_ne VAR_RESULT, 1, HelixContentExpansion_Unavailable
HelixContentExpansion_Installed:
	setvar VAR_0x8005, 9
	goto HelixContentExpansion_Feedback
HelixContentExpansion_EventScript_Device::
	lockall
	call HelixDynamic_OfferResume
	special GetHelixContentExpansionState
	goto_if_eq VAR_RESULT, 65535, HelixContentExpansion_Unavailable
	goto_if_lt VAR_RESULT, 179, HelixContentExpansion_NoClues
	goto_if_eq VAR_RESULT, 179, HelixContentExpansion_UseWarm
	goto_if_eq VAR_RESULT, 181, HelixContentExpansion_UseWarm
	setvar VAR_0x8005, 11
	goto HelixContentExpansion_Use
HelixContentExpansion_UseWarm:
	setvar VAR_0x8005, 10
HelixContentExpansion_Use:
	setvar VAR_0x8006, 3
	special PrepareHelixExpansionField
	goto_if_ne VAR_RESULT, 1, HelixContentExpansion_Unavailable
	call HelixContentExpansion_Ask
	goto_if_ne VAR_RESULT, YES, HelixContentExpansion_Cancel
	special CommitHelixExpansionField
	goto_if_ne VAR_RESULT, 1, HelixContentExpansion_Unavailable
	special GetHelixContentExpansionState
	goto_if_eq VAR_RESULT, 181, HelixContentExpansion_UsedWarm
	setvar VAR_0x8005, 13
	goto HelixContentExpansion_Feedback
HelixContentExpansion_UsedWarm:
	setvar VAR_0x8005, 12
	goto HelixContentExpansion_Feedback
HelixContentExpansion_NoClues:
	setvar VAR_0x8005, 14
	goto HelixContentExpansion_Feedback
HelixContentExpansion_PreviousStation:
	special ClearHelixContentExpansionPreview
	releaseall
	goto HelixExpedition_EventScript_Station
HelixContentExpansion_Cancel:
	setvar VAR_0x8005, 4
	goto HelixContentExpansion_Feedback
HelixContentExpansion_Unavailable:
	setvar VAR_0x8005, 5
HelixContentExpansion_Feedback:
	call HelixContentExpansion_Say
	special ClearHelixContentExpansionPreview
	closemessage
	releaseall
	end
HelixContentExpansion_Say:
	special BufferHelixContentExpansionText
	msgbox gStringVar4, MSGBOX_DEFAULT
	return
HelixContentExpansion_Ask:
	special BufferHelixContentExpansionText
	msgbox gStringVar4, MSGBOX_YESNO
	return
