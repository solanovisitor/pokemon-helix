@ Offline public study. B in any choice discards the entire unrecorded draft.
HelixScience_EventScript_Mira::
	special GetHelixScienceState
	goto_if_eq VAR_RESULT, 0, HelixInterview_EventScript_Mira
	lock
	faceplayer
	special ClearHelixSciencePreview
	setvar VAR_0x8005, 0
	call HelixScience_Say
	setvar VAR_0x8007, 0
	call HelixScience_Menu
	goto_if_eq VAR_RESULT, 0, HelixScience_Book
	goto_if_eq VAR_RESULT, 1, HelixScience_Practice
	goto HelixScience_End
HelixScience_Practice:
	special ClearHelixSciencePreview
	closemessage
	goto HelixInterview_EventScript_Mira
HelixScience_Book:
	setvar VAR_0x8005, 1
	call HelixScience_Say
	setvar VAR_0x8007, 1
	call HelixScience_Menu
	goto_if_eq VAR_RESULT, 0, HelixScience_PickOpen
	goto_if_eq VAR_RESULT, 1, HelixScience_PickNote
	goto_if_eq VAR_RESULT, 2, HelixScience_Source
	goto HelixScience_End
HelixScience_Source:
	setvar VAR_0x8005, 23
	call HelixScience_Say
	goto HelixScience_Book
HelixScience_PickOpen:
	setvar VAR_0x8008, 0
	goto HelixScience_Pick
HelixScience_PickNote:
	setvar VAR_0x8008, 1
HelixScience_Pick:
	setvar VAR_0x8007, 4
	call HelixScience_Menu
	goto_if_ge VAR_RESULT, 6, HelixScience_Book
	copyvar VAR_0x8006, VAR_RESULT
	special SelectHelixScienceCase
	goto_if_ne VAR_RESULT, 1, HelixScience_Unavailable
	goto_if_eq VAR_0x8008, 0, HelixScience_Open
HelixScience_Note:
	setvar VAR_0x8005, 26
	call HelixScience_Say
	setvar VAR_0x8005, 25
	call HelixScience_Say
	setvar VAR_0x8005, 24
	call HelixScience_Say
	setvar VAR_0x8005, 22
	call HelixScience_Say
	goto HelixScience_Book
HelixScience_Open:
	special BeginHelixScience
	goto_if_eq VAR_RESULT, 0, HelixScience_Unavailable
	copyvar VAR_0x8008, VAR_RESULT
	setvar VAR_0x8005, 20
	call HelixScience_Say
	goto_if_eq VAR_0x8008, 2, HelixScience_Evidence
	setvar VAR_0x8005, 2
	call HelixScience_Say
	setvar VAR_0x8007, 2
	call HelixScience_Menu
	goto_if_ge VAR_RESULT, 3, HelixScience_Cancel
	copyvar VAR_0x8006, VAR_RESULT
	special CommitHelixScienceChoice
	goto_if_ne VAR_RESULT, 1, HelixScience_Unavailable
HelixScience_Evidence:
	setvar VAR_0x8005, 21
	call HelixScience_Say
	setvar VAR_0x8007, 3
	special CommitHelixScienceChoice
	goto_if_ne VAR_RESULT, 1, HelixScience_Unavailable
	setvar VAR_0x8005, 3
	call HelixScience_Say
	setvar VAR_0x8007, 3
	call HelixScience_Menu
	goto_if_ge VAR_RESULT, 3, HelixScience_Cancel
	copyvar VAR_0x8009, VAR_RESULT
	setvar VAR_0x8005, 4
	special BufferHelixScienceText
	msgbox gStringVar4, MSGBOX_YESNO
	goto_if_ne VAR_RESULT, YES, HelixScience_Cancel
	copyvar VAR_0x8006, VAR_0x8009
	setvar VAR_0x8007, 4
	special CommitHelixScienceChoice
	goto_if_ne VAR_RESULT, 1, HelixScience_Unavailable
	setvar VAR_0x8005, 22
	call HelixScience_Say
	setvar VAR_0x8005, 5
	call HelixScience_Say
	goto HelixScience_End
HelixScience_Cancel:
	setvar VAR_0x8005, 6
	call HelixScience_Say
	goto HelixScience_End
HelixScience_Unavailable:
	setvar VAR_0x8005, 7
	call HelixScience_Say
HelixScience_End:
	special ClearHelixSciencePreview
	releaseall
	end
HelixScience_Menu:
	closemessage
	special ShowHelixScienceMenu
	goto_if_ne VAR_RESULT, 99, HelixScience_MenuFailed
	waitstate
	return
HelixScience_MenuFailed:
	setvar VAR_RESULT, 127
	return
HelixScience_Say:
	special BufferHelixScienceText
	msgbox gStringVar4, MSGBOX_DEFAULT
	return
