HelixDynamic_Start::
	special ShowHelixDynamicSlots
	goto_if_ne VAR_RESULT, 99, HelixDynamic_Unavailable
	waitstate
	goto_if_ge VAR_RESULT, 2, HelixDynamic_Cancel
	copyvar VAR_0x8007, VAR_RESULT
	special BeginHelixDynamic
	goto_if_ne VAR_RESULT, 1, HelixDynamic_Unavailable
	waitstate
	goto_if_ne VAR_RESULT, 1, HelixDynamic_Unavailable
HelixDynamic_Loop:
	setvar VAR_0x8007, 0
	special ShowHelixDynamicStep
	copyvar VAR_0x8008, VAR_RESULT
	goto_if_eq VAR_RESULT, 0, HelixDynamic_Unavailable
	goto_if_eq VAR_RESULT, 3, HelixDynamic_Confirm
	msgbox gStringVar4, MSGBOX_DEFAULT
	closemessage
	goto_if_eq VAR_0x8008, 1, HelixDynamic_Choose
	setvar VAR_0x8006, 65535
	goto HelixDynamic_Advance
HelixDynamic_Choose:
	setvar VAR_0x8007, 1
	special ShowHelixDynamicStep
	waitstate
	special ResolveHelixDynamicChoice
	goto_if_eq VAR_RESULT, 99, HelixDynamic_Choose
	copyvar VAR_0x8006, VAR_RESULT
	goto HelixDynamic_Advance
HelixDynamic_Confirm:
	msgbox gStringVar4, MSGBOX_YESNO
	goto_if_eq VAR_RESULT, NO, HelixDynamic_UserCancel
	setvar VAR_0x8006, 0
HelixDynamic_Advance:
	special AdvanceHelixDynamicStep
	goto_if_eq VAR_RESULT, 1, HelixDynamic_Loop
	goto_if_eq VAR_RESULT, 4, HelixDynamic_Finish
	goto HelixDynamic_Cancel
HelixDynamic_Unavailable:
	special BufferHelixDynamicUnavailable
	msgbox gStringVar4, MSGBOX_DEFAULT
	goto HelixDynamic_Cancel
HelixDynamic_UserCancel:
	special RecordHelixDynamicCancel
HelixDynamic_Cancel:
	special CancelHelixDynamic
HelixDynamic_Finish:
	closemessage
	releaseall
	end

HelixDynamic_OfferResume::
	special BufferHelixDynamicResume
	msgbox gStringVar4, MSGBOX_YESNO
	closemessage
	goto_if_eq VAR_RESULT, YES, HelixDynamic_Start
HelixDynamic_NoResume:
	return
