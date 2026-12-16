@ Separate night rehearsal; old observations/assays retain their own handlers.
HelixExpedition_EventScript_Mira::
	lock
	faceplayer
	special BufferHelixNpcConversation
	msgbox gStringVar4, MSGBOX_YESNO
	closemessage
	goto_if_ne VAR_RESULT, YES, HelixExpedition_EventScript_Mira_UseAuthored
	setvar VAR_0x8004, 5
	special RequestLabDialogue
	waitstate
	goto_if_eq VAR_RESULT, 3, HelixExpedition_EventScript_Mira_SharedEnd
	goto_if_eq VAR_RESULT, 1, HelixExpedition_EventScript_Mira_SharedText
	special BufferHelixNpcUnavailable
HelixExpedition_EventScript_Mira_SharedText:
	msgbox gStringVar4, MSGBOX_DEFAULT
HelixExpedition_EventScript_Mira_SharedEnd:
	special EndAiDialogue
	closemessage
	releaseall
	end
HelixExpedition_EventScript_Mira_UseAuthored:
	releaseall
HelixExpedition_EventScript_Mira_Authored:
	lock
	faceplayer
	setvar VAR_0x8007, 1
	special ShowHelixExpeditionMenu
	goto_if_ne VAR_RESULT, 99, HelixExpedition_Unavailable
	waitstate
	goto_if_eq VAR_RESULT, 0, HelixExpedition_OldMira
	goto_if_eq VAR_RESULT, 2, HelixExpedition_Projects
	goto_if_ne VAR_RESULT, 1, HelixExpedition_Cancel
HelixExpedition_NewRoute::
	special GetHelixExpeditionState
	goto_if_eq VAR_RESULT, 65535, HelixExpedition_Invalid
	goto_if_eq VAR_RESULT, 0, HelixExpedition_Start
	goto_if_eq VAR_0x8004, 4, HelixExpedition_Installed
	goto_if_eq VAR_0x8004, 3, HelixExpedition_StationDirections
	goto_if_eq VAR_0x8004, 2, HelixExpedition_StationDirections
	goto_if_eq VAR_0x8004, 1, HelixExpedition_StationDirections
HelixExpedition_Directions:
	setvar VAR_0x8005, 1
	call HelixExpedition_Say
	goto HelixExpedition_End
HelixExpedition_StationDirections:
	setvar VAR_0x8005, 23
	call HelixExpedition_Say
	goto HelixExpedition_End
HelixExpedition_EventScript_Station::
	lockall
	call HelixDynamic_OfferResume
	setvar VAR_0x8007, 4
	special ShowHelixExpeditionMenu
	goto_if_eq VAR_RESULT, 98, HelixExpedition_OldAnalysis
	goto_if_ne VAR_RESULT, 99, HelixExpedition_Unavailable
	waitstate
	goto_if_eq VAR_RESULT, 0, HelixExpedition_OldAnalysis
	goto_if_ne VAR_RESULT, 1, HelixExpedition_Cancel
	special GetHelixExpeditionState
	goto_if_eq VAR_RESULT, 65535, HelixExpedition_Invalid
	goto_if_eq VAR_0x8004, 4, HelixExpedition_Installed
	goto_if_eq VAR_0x8004, 3, HelixExpedition_Install
	goto_if_eq VAR_0x8004, 2, HelixExpedition_Assay
	goto_if_eq VAR_0x8004, 1, HelixExpedition_Single
	goto HelixExpedition_Directions
HelixExpedition_OldAnalysis:
	special ClearHelixExpeditionPreview
	special ClearHelixFieldAdvice
	releaseall
	goto HelixGenesisLab_Analysis
HelixExpedition_Start:
	setvar VAR_0x8006, 1
	special PrepareHelixExpeditionAction
	goto_if_ne VAR_RESULT, 1, HelixExpedition_Unavailable
	setvar VAR_0x8005, 0
	call HelixExpedition_Ask
	goto_if_ne VAR_RESULT, YES, HelixExpedition_Cancel
	special CommitHelixExpeditionAction
	goto_if_ne VAR_RESULT, 1, HelixExpedition_Unavailable
	goto HelixExpedition_Directions
HelixExpedition_Single:
	setvar VAR_0x8006, 4
	special PrepareHelixExpeditionAction
	goto_if_ne VAR_RESULT, 1, HelixExpedition_Unavailable
	setvar VAR_0x8005, 18
	call HelixExpedition_Ask
	goto_if_ne VAR_RESULT, YES, HelixExpedition_Cancel
	special CommitHelixExpeditionAction
	goto_if_ne VAR_RESULT, 1, HelixExpedition_Unavailable
HelixExpedition_Assay:
	setvar VAR_0x8005, 24
	call HelixExpedition_Say
	setvar VAR_0x8005, 6
	call HelixExpedition_Say
	setvar VAR_0x8005, 7
	call HelixExpedition_Say
	closemessage
	setvar VAR_0x8007, 3
	special ShowHelixExpeditionMenu
	goto_if_ne VAR_RESULT, 99, HelixExpedition_Unavailable
	waitstate
	goto_if_eq VAR_RESULT, 0, HelixExpedition_Stable
	goto_if_eq VAR_RESULT, 1, HelixExpedition_Sensitive
	goto_if_eq VAR_RESULT, 2, HelixExpedition_ControlAdvice
	goto HelixExpedition_Cancel
HelixExpedition_Stable:
	setvar VAR_0x8006, 5
	goto HelixExpedition_ConfirmAssay
HelixExpedition_Sensitive:
	setvar VAR_0x8006, 6
HelixExpedition_ConfirmAssay:
	special PrepareHelixExpeditionAction
	goto_if_ne VAR_RESULT, 1, HelixExpedition_Unavailable
	setvar VAR_0x8005, 8
	call HelixExpedition_Ask
	goto_if_ne VAR_RESULT, YES, HelixExpedition_Cancel
	special CommitHelixExpeditionAction
	goto_if_ne VAR_RESULT, 1, HelixExpedition_Unavailable
HelixExpedition_Install:
	setvar VAR_0x8006, 7
	special PrepareHelixExpeditionAction
	goto_if_ne VAR_RESULT, 1, HelixExpedition_Unavailable
	setvar VAR_0x8005, 20
	call HelixExpedition_Ask
	goto_if_ne VAR_RESULT, YES, HelixExpedition_Cancel
	special CommitHelixExpeditionAction
	goto_if_ne VAR_RESULT, 1, HelixExpedition_Unavailable
HelixExpedition_Installed:
	setvar VAR_0x8005, 11
	call HelixExpedition_Say
	goto HelixExpedition_End

HelixExpedition_EventScript_Shelter::
	lock
	call HelixDynamic_OfferResume
	faceplayer
	setvar VAR_0x8007, 2
	special ShowHelixExpeditionMenu
	goto_if_ne VAR_RESULT, 99, HelixExpedition_Unavailable
	waitstate
	goto_if_eq VAR_RESULT, 0, HelixExpedition_OldShelter
	goto_if_eq VAR_RESULT, 2, HelixExpedition_WaterAdvice
	goto_if_eq VAR_RESULT, 3, HelixExpedition_Close
	goto_if_eq VAR_RESULT, 4, HelixExpedition_Wait
	goto_if_ne VAR_RESULT, 1, HelixExpedition_Cancel
	setvar VAR_0x8006, 2
	setvar VAR_0x8005, 2
	goto HelixExpedition_Habit
HelixExpedition_EventScript_Exposure::
	lock
	call HelixDynamic_OfferResume
	faceplayer
	setvar VAR_0x8007, 2
	special ShowHelixExpeditionMenu
	goto_if_ne VAR_RESULT, 99, HelixExpedition_Unavailable
	waitstate
	goto_if_eq VAR_RESULT, 0, HelixExpedition_OldExposure
	goto_if_eq VAR_RESULT, 2, HelixExpedition_SignalAdvice
	goto_if_eq VAR_RESULT, 3, HelixExpedition_Close
	goto_if_eq VAR_RESULT, 4, HelixExpedition_Wait
	goto_if_ne VAR_RESULT, 1, HelixExpedition_Cancel
	special GetHelixExpeditionState
	goto_if_eq VAR_0x8004, 4, HelixExpedition_UseDevice
	setvar VAR_0x8006, 3
	setvar VAR_0x8005, 3
HelixExpedition_Habit:
	special PrepareHelixExpeditionAction
	goto_if_ne VAR_RESULT, 1, HelixExpedition_Unavailable
	call HelixExpedition_Ask
	goto_if_ne VAR_RESULT, YES, HelixExpedition_Cancel
	special CommitHelixExpeditionAction
	goto_if_ne VAR_RESULT, 1, HelixExpedition_Unavailable
	closemessage
	showmonpic VAR_0x8009, 2, 1
	goto_if_eq VAR_0x8006, 2, HelixExpedition_WaterSeen
	goto_if_eq VAR_0x8006, 9, HelixExpedition_CloseSeen
	goto_if_eq VAR_0x8006, 10, HelixExpedition_WaitSeen
	setvar VAR_0x8005, 5
	goto HelixExpedition_HabitSeen
HelixExpedition_WaterSeen:
	setvar VAR_0x8005, 4
HelixExpedition_HabitSeen:
	call HelixExpedition_Say
	hidemonpic
	goto HelixExpedition_End
HelixExpedition_UseDevice:
	setvar VAR_0x8006, 8
	special PrepareHelixExpeditionAction
	goto_if_ne VAR_RESULT, 1, HelixExpedition_Unavailable
	setvar VAR_0x8005, 21
	call HelixExpedition_Ask
	goto_if_ne VAR_RESULT, YES, HelixExpedition_Cancel
	special CommitHelixExpeditionAction
	goto_if_ne VAR_RESULT, 1, HelixExpedition_Unavailable
	closemessage
	goto_if_eq VAR_0x8008, 2, HelixExpedition_SensorTravel
	warp MAP_HELIX_RESEARCH_POST, 5, 8
	waitstate
	goto HelixExpedition_End
HelixExpedition_SensorTravel:
	warp MAP_HELIX_SHELTER_TRAIL, 5, 22
	waitstate
	goto HelixExpedition_End

HelixExpedition_Projects:
	special ClearHelixExpeditionPreview
	special ClearHelixFieldAdvice
	releaseall
	goto HelixJevProjects_EventScript_Director
HelixExpedition_OldMira:
	special ClearHelixExpeditionPreview
	special ClearHelixFieldAdvice
	releaseall
	goto HelixInterview_EventScript_Mira
HelixExpedition_OldShelter:
	special ClearHelixExpeditionPreview
	special ClearHelixFieldAdvice
	releaseall
	goto HelixRegion_EventScript_Shelter
HelixExpedition_OldExposure:
	special ClearHelixExpeditionPreview
	special ClearHelixFieldAdvice
	releaseall
	goto HelixRegion_EventScript_Exposure
HelixExpedition_Cancel:
	setvar VAR_0x8005, 14
	call HelixExpedition_Say
	goto HelixExpedition_End
HelixExpedition_Unavailable:
	setvar VAR_0x8005, 15
	call HelixExpedition_Say
	goto HelixExpedition_End
HelixExpedition_Invalid:
	setvar VAR_0x8005, 16
	call HelixExpedition_Say
HelixExpedition_End:
	special ClearHelixExpeditionPreview
	special ClearHelixFieldAdvice
	closemessage
	releaseall
	end
HelixExpedition_Say:
	special BufferHelixExpeditionText
	msgbox gStringVar4, MSGBOX_DEFAULT
	return
HelixExpedition_Ask:
	special BufferHelixExpeditionText
	msgbox gStringVar4, MSGBOX_YESNO
	return

HelixExpedition_Close:
	setvar VAR_0x8006, 9
	setvar VAR_0x8005, 30
	goto HelixExpedition_Habit
HelixExpedition_Wait:
	setvar VAR_0x8006, 10
	setvar VAR_0x8005, 32
	goto HelixExpedition_Habit
HelixExpedition_CloseSeen:
	setvar VAR_0x8005, 31
	goto HelixExpedition_HabitSeen
HelixExpedition_WaitSeen:
	setvar VAR_0x8005, 33
	goto HelixExpedition_HabitSeen
HelixExpedition_WaterAdvice:
	setvar VAR_0x8007, 1
	call HelixFieldAdvice_Show
	goto HelixExpedition_End
HelixExpedition_SignalAdvice:
	setvar VAR_0x8007, 2
	call HelixFieldAdvice_Show
	goto HelixExpedition_End
HelixExpedition_ControlAdvice:
	setvar VAR_0x8007, 3
	call HelixFieldAdvice_Show
	goto HelixExpedition_Assay
HelixFieldAdvice_Show::
	closemessage
	special StartHelixFieldAdvice
	goto_if_ne VAR_RESULT, 99, HelixFieldAdvice_Say
	waitstate
HelixFieldAdvice_Say:
	special BufferHelixFieldAdvice
	msgbox gStringVar4, MSGBOX_DEFAULT
	return
