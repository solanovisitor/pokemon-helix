HelixJevProjects_EventScript_Terminal::
	lock
	faceplayer
	setvar VAR_0x8007, 1
	special ShowHelixJevProjectsMenu
	goto_if_ne VAR_RESULT, 99, HelixJevProjects_Unavailable
	waitstate
	goto_if_eq VAR_RESULT, 0, HelixJevProjects_OldNotes
	goto_if_ne VAR_RESULT, 1, HelixJevProjects_Cancel
	special GetHelixJevProjectsState
	goto_if_eq VAR_RESULT, 65535, HelixJevProjects_Unavailable
	goto_if_eq VAR_RESULT, 0, HelixJevProjects_NoPair
	goto_if_eq VAR_0x8004, 0, HelixJevProjects_Pair
	setvar VAR_0x8005, 21
	call HelixJevProjects_Say
HelixJevProjects_Pair:
	setvar VAR_0x8005, 0
	call HelixJevProjects_Say
	setvar VAR_0x8005, 1
	call HelixJevProjects_Say
	closemessage
	setvar VAR_0x8007, 2
	special ShowHelixJevProjectsMenu
	goto_if_ne VAR_RESULT, 99, HelixJevProjects_Unavailable
	waitstate
	goto_if_eq VAR_RESULT, 0, HelixJevProjects_NightGoal
	goto_if_eq VAR_RESULT, 1, HelixJevProjects_SocialGoal
	goto_if_eq VAR_RESULT, 2, HelixJevProjects_ScoutAdvice
	goto HelixJevProjects_Cancel
HelixJevProjects_NightGoal:
	setvar VAR_0x8006, 1
	setvar VAR_0x8005, 2
	goto HelixJevProjects_ConfirmGoal
HelixJevProjects_SocialGoal:
	setvar VAR_0x8006, 2
	setvar VAR_0x8005, 3
HelixJevProjects_ConfirmGoal:
	special PrepareHelixJevProjectsAction
	goto_if_ne VAR_RESULT, 1, HelixJevProjects_Unavailable
	call HelixJevProjects_Ask
	goto_if_ne VAR_RESULT, YES, HelixJevProjects_Cancel
	special CommitHelixJevProjectsAction
	goto_if_ne VAR_RESULT, 1, HelixJevProjects_Unavailable
	setvar VAR_0x8005, 4
	call HelixJevProjects_Say
	goto HelixJevProjects_End
HelixJevProjects_NoPair:
	setvar VAR_0x8005, 5
	call HelixJevProjects_Say
	goto HelixJevProjects_End
HelixJevProjects_EventScript_Director::
	lock
	faceplayer
	special GetHelixJevProjectsState
	goto_if_eq VAR_RESULT, 65535, HelixJevProjects_Unavailable
	goto_if_eq VAR_0x8008, 0, HelixJevProjects_NoOffer
	setvar VAR_0x8005, 20
	call HelixJevProjects_Say
	setvar VAR_0x8005, 8
	call HelixJevProjects_Say
	closemessage
	setvar VAR_0x8007, 3
	special ShowHelixJevProjectsMenu
	goto_if_ne VAR_RESULT, 99, HelixJevProjects_Unavailable
	waitstate
	goto_if_eq VAR_RESULT, 0, HelixJevProjects_GardenOffer
	goto_if_eq VAR_RESULT, 1, HelixJevProjects_ExpeditionOffer
	goto_if_eq VAR_RESULT, 2, HelixJevProjects_Defer
	goto_if_eq VAR_RESULT, 3, HelixJevProjects_DirectorAdvice
	goto HelixJevProjects_Cancel
HelixJevProjects_GardenOffer:
	setvar VAR_0x8006, 3
	setvar VAR_0x8005, 6
	goto HelixJevProjects_ConfirmOffer
HelixJevProjects_ExpeditionOffer:
	setvar VAR_0x8006, 4
	setvar VAR_0x8005, 7
HelixJevProjects_ConfirmOffer:
	special PrepareHelixJevProjectsAction
	goto_if_ne VAR_RESULT, 1, HelixJevProjects_Unavailable
	call HelixJevProjects_Ask
	goto_if_ne VAR_RESULT, YES, HelixJevProjects_Cancel
	special CommitHelixJevProjectsAction
	goto_if_ne VAR_RESULT, 1, HelixJevProjects_Unavailable
	setvar VAR_0x8005, 9
	call HelixJevProjects_Say
	goto_if_eq VAR_0x8006, 4, HelixJevProjects_ResumeExpedition
	closemessage
	warp MAP_HELIX_QUIET_GARDEN, 10, 17
	waitstate
	goto HelixJevProjects_End
HelixJevProjects_ResumeExpedition:
	special ClearHelixJevProjectsPreview
	special ClearHelixFieldAdvice
	goto HelixExpedition_NewRoute
HelixJevProjects_Defer:
	setvar VAR_0x8006, 5
	special PrepareHelixJevProjectsAction
	goto_if_ne VAR_RESULT, 1, HelixJevProjects_Unavailable
	special CommitHelixJevProjectsAction
	goto_if_ne VAR_RESULT, 1, HelixJevProjects_Unavailable
	setvar VAR_0x8005, 10
	call HelixJevProjects_Say
	goto HelixJevProjects_End
HelixJevProjects_NoOffer:
	setvar VAR_0x8005, 11
	call HelixJevProjects_Say
	goto HelixJevProjects_End
HelixJevProjects_OldNotes:
	special ClearHelixJevProjectsPreview
	special ClearHelixFieldAdvice
	releaseall
	goto HelixGenesisLab_Followup
HelixJevProjects_Cancel:
	setvar VAR_0x8005, 12
	call HelixJevProjects_Say
	goto HelixJevProjects_End
HelixJevProjects_Unavailable:
	setvar VAR_0x8005, 13
	call HelixJevProjects_Say
HelixJevProjects_End:
	special ClearHelixJevProjectsPreview
	special ClearHelixFieldAdvice
	closemessage
	releaseall
	end
HelixJevProjects_Say:
	special BufferHelixJevProjectsText
	msgbox gStringVar4, MSGBOX_DEFAULT
	return
HelixJevProjects_Ask:
	special BufferHelixJevProjectsText
	msgbox gStringVar4, MSGBOX_YESNO
	return

HelixJevProjects_ScoutAdvice:
	setvar VAR_0x8007, 4
	call HelixFieldAdvice_Show
	goto HelixJevProjects_Pair
HelixJevProjects_DirectorAdvice:
	setvar VAR_0x8007, 5
	call HelixFieldAdvice_Show
	goto HelixJevProjects_EventScript_Director
