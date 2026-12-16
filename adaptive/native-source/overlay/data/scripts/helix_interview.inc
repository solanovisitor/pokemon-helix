@ V19 compiled interview. Existing lab effects/receipts retain their meanings.
HelixInterview_EventScript_Ada::
	lock
	faceplayer
	special BufferHelixNpcConversation
	msgbox gStringVar4, MSGBOX_YESNO
	closemessage
	goto_if_ne VAR_RESULT, YES, HelixInterview_EventScript_Ada_UseAuthored
	setvar VAR_0x8004, 6
	special RequestLabDialogue
	waitstate
	goto_if_eq VAR_RESULT, 3, HelixInterview_EventScript_Ada_SharedEnd
	goto_if_eq VAR_RESULT, 1, HelixInterview_EventScript_Ada_SharedText
	special BufferHelixNpcUnavailable
HelixInterview_EventScript_Ada_SharedText:
	msgbox gStringVar4, MSGBOX_DEFAULT
HelixInterview_EventScript_Ada_SharedEnd:
	special EndAiDialogue
	closemessage
	releaseall
	end
HelixInterview_EventScript_Ada_UseAuthored:
	releaseall
HelixInterview_EventScript_Ada_Authored:
	special GetHelixLabItemsState
	goto_if_eq VAR_RESULT, 0, HelixLabItems_EventScript_Ada
	goto_if_eq VAR_RESULT, 3, HelixLabItems_EventScript_Ada
	goto_if_eq VAR_RESULT, 65535, HelixLabItems_EventScript_Ada
	lock
	faceplayer
	setvar VAR_0x8005, 0
	call HelixInterview_Say
	closemessage
	setvar VAR_0x8007, 1
	special AskHelixInterviewQuestion
	goto_if_ne VAR_RESULT, 99, HelixInterview_Unavailable
	waitstate
	goto_if_eq VAR_RESULT, 0, HelixInterview_ChooseShelter
	goto_if_eq VAR_RESULT, 1, HelixInterview_ChooseExposure
	goto HelixInterview_Cancel
HelixInterview_ChooseShelter:
	setvar VAR_0x8006, 0
	goto HelixInterview_Keep
HelixInterview_ChooseExposure:
	setvar VAR_0x8006, 1
HelixInterview_Keep:
	special CommitHelixInterviewChoice
	goto_if_ne VAR_RESULT, 1, HelixInterview_Unavailable
	setvar VAR_0x8005, 3
	call HelixInterview_Say
	goto HelixLabItems_End
HelixInterview_EventScript_Mira::
	special GetHelixLabItemsState
	goto_if_ne VAR_RESULT, 2, HelixLabItems_EventScript_Mira
	special GetHelixInterviewState
	goto_if_eq VAR_RESULT, 0, HelixLabItems_EventScript_Mira
	lock
	faceplayer
	special ClearHelixLabItemsPreview
	goto_if_eq VAR_RESULT, 65535, HelixInterview_Unavailable
	setvar VAR_0x8005, 1
	call HelixInterview_Say
	closemessage
	setvar VAR_0x8007, 2
	special AskHelixInterviewQuestion
	goto_if_ne VAR_RESULT, 99, HelixInterview_Unavailable
	waitstate
	goto_if_eq VAR_RESULT, 0, HelixInterview_UsePlan
	goto_if_eq VAR_RESULT, 1, HelixInterview_Compare
	goto HelixInterview_Cancel
HelixInterview_UsePlan:
	setvar VAR_0x8006, 0
	special CommitHelixInterviewChoice
	goto_if_ne VAR_RESULT, 1, HelixInterview_Unavailable
	goto HelixLabItems_AskPrediction
HelixInterview_Compare:
	setvar VAR_0x8006, 1
	special CommitHelixInterviewChoice
	goto_if_ne VAR_RESULT, 2, HelixInterview_Unavailable
	goto HelixLabItems_Assay
HelixInterview_Cancel:
	special ClearHelixInterviewQuestion
	goto HelixLabItems_Cancelled
HelixInterview_Unavailable:
	special ClearHelixInterviewQuestion
	setvar VAR_0x8005, 4
	call HelixInterview_Say
	goto HelixLabItems_End
HelixInterview_Say:
	special BufferHelixInterviewText
	msgbox gStringVar4, MSGBOX_DEFAULT
	return
