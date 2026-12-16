@ ADA's offline exhibition; no effect before explicit final confirmation.
HelixExhibition_EventScript_Ada::
	special GetHelixExhibitionState
	goto_if_eq VAR_RESULT, 0, HelixInterview_EventScript_Ada
	lock
	faceplayer
	special ClearHelixExhibition
	setvar VAR_0x8005, 0
	call HelixExhibition_Say
	setvar VAR_0x8007, 0
	call HelixExhibition_Menu
	goto_if_eq VAR_RESULT, 0, HelixExhibition_Home
	goto_if_eq VAR_RESULT, 1, HelixExhibition_Water
	goto HelixExhibition_End
HelixExhibition_Water:
	special ClearHelixExhibition
	closemessage
	goto HelixInterview_EventScript_Ada
HelixExhibition_Home:
	setvar VAR_0x8005, 1
	call HelixExhibition_Say
	setvar VAR_0x8007, 1
	call HelixExhibition_Menu
	goto_if_eq VAR_RESULT, 0, HelixExhibition_Read
	goto_if_eq VAR_RESULT, 1, HelixExhibition_Setup
	goto HelixExhibition_End
HelixExhibition_Setup:
	special BeginHelixExhibition
	goto_if_ne VAR_RESULT, 1, HelixExhibition_Unavailable
	setvar VAR_0x8005, 2
	call HelixExhibition_Say
	setvar VAR_0x8007, 2
	call HelixExhibition_Menu
	goto_if_ge VAR_RESULT, 6, HelixExhibition_Cancel
	copyvar VAR_0x8006, VAR_RESULT
	special ChooseHelixExhibition
	goto_if_ne VAR_RESULT, 1, HelixExhibition_Incomplete
	setvar VAR_0x8005, 3
	call HelixExhibition_Say
	setvar VAR_0x8007, 3
	call HelixExhibition_Menu
	goto_if_ge VAR_RESULT, 2, HelixExhibition_Cancel
	copyvar VAR_0x8006, VAR_RESULT
	special ChooseHelixExhibition
	goto_if_ne VAR_RESULT, 1, HelixExhibition_Unavailable
	setvar VAR_0x8005, 4
	special BufferHelixExhibitionText
	msgbox gStringVar4, MSGBOX_YESNO
	goto_if_ne VAR_RESULT, YES, HelixExhibition_Cancel
	special CommitHelixExhibition
	goto_if_eq VAR_RESULT, 2, HelixExhibition_Companion
	goto_if_eq VAR_RESULT, 3, HelixExhibition_Already
	goto_if_ne VAR_RESULT, 1, HelixExhibition_Unavailable
	call HelixExhibition_Refresh
	setvar VAR_0x8005, 5
	call HelixExhibition_Say
	goto HelixExhibition_End
HelixExhibition_Already:
	setvar VAR_0x8005, 11
	call HelixExhibition_Say
	goto HelixExhibition_End
HelixExhibition_Incomplete:
	setvar VAR_0x8005, 7
	call HelixExhibition_Say
	goto HelixExhibition_End
HelixExhibition_Companion:
	setvar VAR_0x8005, 8
	call HelixExhibition_Say
	goto HelixExhibition_End
HelixExhibition_Cancel:
	setvar VAR_0x8005, 6
	call HelixExhibition_Say
	goto HelixExhibition_End
HelixExhibition_Unavailable:
	setvar VAR_0x8005, 10
	call HelixExhibition_Say
	goto HelixExhibition_End
HelixExhibition_EventScript_Panel::
	lock
	faceplayer
HelixExhibition_Read:
	special ReadHelixExhibition
	goto_if_ne VAR_RESULT, 1, HelixExhibition_Absent
	setvar VAR_0x8005, 12
	call HelixExhibition_Say
	setvar VAR_0x8005, 26
	call HelixScience_Say
	setvar VAR_0x8005, 25
	call HelixScience_Say
	setvar VAR_0x8005, 24
	call HelixScience_Say
	setvar VAR_0x8005, 21
	call HelixScience_Say
	setvar VAR_0x8005, 22
	call HelixScience_Say
	goto HelixExhibition_End
HelixExhibition_Absent:
	setvar VAR_0x8005, 9
	call HelixExhibition_Say
HelixExhibition_End:
	special ClearHelixExhibition
	special ClearHelixSciencePreview
	releaseall
	end
HelixExhibition_Menu:
	closemessage
	special ShowHelixExhibitionMenu
	goto_if_ne VAR_RESULT, 99, HelixExhibition_MenuFailed
	waitstate
	return
HelixExhibition_MenuFailed:
	setvar VAR_RESULT, 127
	return
HelixExhibition_Say:
	special BufferHelixExhibitionText
	msgbox gStringVar4, MSGBOX_DEFAULT
	return
HelixExhibition_Refresh:
	removeobject 5
	removeobject 6
	special ProjectHelixExhibition
	goto_if_eq VAR_RESULT, 1, HelixExhibition_AddNorth
	goto_if_eq VAR_RESULT, 2, HelixExhibition_AddWest
	return
HelixExhibition_AddNorth:
	addobject 5
	return
HelixExhibition_AddWest:
	addobject 6
	return
