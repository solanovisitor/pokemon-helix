HelixDynamic_Start::
	special ShowHelixInactiveMenu
	goto_if_ne VAR_RESULT, 99, HelixDynamic_Cancel
	waitstate
	goto_if_ge VAR_RESULT, 3, HelixDynamic_Cancel
	copyvar VAR_0x800A, VAR_RESULT
	special ShowHelixDynamicSlots
	goto_if_ne VAR_RESULT, 99, HelixDynamic_Unavailable
	waitstate
	goto_if_ge VAR_RESULT, 2, HelixDynamic_Cancel
	copyvar VAR_0x8007, VAR_RESULT
	goto_if_ne VAR_0x800A, 0, HelixInactive_Begin
	special BeginHelixDynamic
	goto_if_ne VAR_RESULT, 1, HelixDynamic_Unavailable
	waitstate
	goto_if_eq VAR_RESULT, 2, HelixDynamic_Planning
	goto_if_ne VAR_RESULT, 1, HelixDynamic_Unavailable
HelixDynamic_Loop:
	special GetHelixSegmentBoundary
	goto_if_eq VAR_RESULT, 0, HelixDynamic_NonSegmentLoop
	goto_if_eq VAR_RESULT, 2, HelixDynamic_SegmentNeedsSave
	special ShowHelixSegmentMenu
	goto_if_ne VAR_RESULT, 99, HelixDynamic_Cancel
	waitstate
	goto_if_ne VAR_RESULT, 0, HelixDynamic_UserCancel
	setvar VAR_0x8009, 4
	special BeginHelixSuccessor
	goto_if_ne VAR_RESULT, 1, HelixDynamic_Cancel
	waitstate
	goto_if_eq VAR_RESULT, 2, HelixDynamic_Planning
	goto_if_ne VAR_RESULT, 1, HelixDynamic_Cancel
	special BufferHelixSuccessorReview
	goto_if_ne VAR_RESULT, 1, HelixDynamic_SegmentKeep
	msgbox gStringVar4, MSGBOX_YESNO
	goto_if_eq VAR_RESULT, NO, HelixDynamic_SegmentDecline
	special AcceptHelixSuccessor
	goto_if_eq VAR_RESULT, 1, HelixDynamic_Loop
	goto HelixDynamic_Cancel
HelixDynamic_SegmentDecline:
	special RecordHelixDynamicCancel
HelixDynamic_SegmentKeep:
	special CancelHelixSuccessor
	goto HelixDynamic_Cancel
HelixDynamic_SegmentNeedsSave:
	special BufferHelixSegmentNeedsSave
	msgbox gStringVar4, MSGBOX_DEFAULT
	goto HelixDynamic_Cancel
HelixDynamic_NonSegmentLoop:
	special GetHelixSuccessorAvailable
	goto_if_eq VAR_RESULT, 0, HelixDynamic_RenderStep
	special ShowHelixSuccessorMenu
	goto_if_ne VAR_RESULT, 99, HelixDynamic_RenderStep
	waitstate
	goto_if_eq VAR_RESULT, 0, HelixDynamic_RenderStep
	goto_if_ne VAR_RESULT, 1, HelixDynamic_UserCancel
	special ShowHelixSuccessorGoals
	goto_if_ne VAR_RESULT, 99, HelixDynamic_RenderStep
	waitstate
	goto_if_ge VAR_RESULT, 4, HelixDynamic_RenderStep
	copyvar VAR_0x8009, VAR_RESULT
	special BeginHelixSuccessor
	goto_if_ne VAR_RESULT, 1, HelixDynamic_RenderStep
	waitstate
	goto_if_eq VAR_RESULT, 2, HelixDynamic_Planning
	goto_if_ne VAR_RESULT, 1, HelixDynamic_RenderStep
	special BufferHelixSuccessorReview
	goto_if_ne VAR_RESULT, 1, HelixDynamic_SuccessorKeep
	msgbox gStringVar4, MSGBOX_YESNO
	goto_if_eq VAR_RESULT, NO, HelixDynamic_SuccessorDecline
	special AcceptHelixSuccessor
	goto HelixDynamic_RenderStep
HelixDynamic_SuccessorDecline:
	special RecordHelixDynamicCancel
HelixDynamic_SuccessorKeep:
	special CancelHelixSuccessor
HelixDynamic_RenderStep:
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
	special GetHelixDynamicActionCapability
	goto_if_eq VAR_RESULT, 9, HelixDynamic_TrainingStart
	setvar VAR_0x8006, 0
HelixDynamic_Advance:
	special AdvanceHelixDynamicStep
	goto_if_eq VAR_RESULT, 1, HelixDynamic_Loop
	goto_if_eq VAR_RESULT, 4, HelixDynamic_Finish
	goto HelixDynamic_Cancel
HelixDynamic_Planning:
	special BufferHelixDynamicPlanning
	msgbox gStringVar4, MSGBOX_DEFAULT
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

HelixInactive_Begin:
	special BeginHelixInactive
	goto_if_ne VAR_RESULT, 1, HelixInactive_Result
	waitstate
	goto_if_ne VAR_RESULT, 1, HelixInactive_Result
HelixInactive_Review:
	special BufferHelixInactiveReview
	goto_if_ne VAR_RESULT, 1, HelixInactive_Cancel
	goto_if_eq VAR_0x800A, 1, HelixInactive_Park
	msgbox gStringVar4, MSGBOX_DEFAULT
	closemessage
	special ShowHelixInactiveReviewMenu
	goto_if_ne VAR_RESULT, 99, HelixInactive_Cancel
	waitstate
	goto_if_eq VAR_RESULT, 0, HelixInactive_Confirm
	goto_if_ne VAR_RESULT, 1, HelixInactive_Cancel
	special BeginHelixInactiveNext
	goto_if_ne VAR_RESULT, 1, HelixInactive_Result
	waitstate
	goto_if_eq VAR_RESULT, 1, HelixInactive_Review
	goto HelixInactive_Result
HelixInactive_Park:
	msgbox gStringVar4, MSGBOX_YESNO
	goto_if_eq VAR_RESULT, NO, HelixInactive_Cancel
HelixInactive_Confirm:
	setvar VAR_RESULT, 1
	special ConfirmHelixInactive
	goto HelixInactive_Result
HelixInactive_Cancel:
	special CancelHelixInactive
HelixInactive_Result:
	special BufferHelixInactiveResult
	msgbox gStringVar4, MSGBOX_DEFAULT
	special CancelHelixInactive
	goto HelixDynamic_Finish

HelixDynamic_TrainingStart:
	special BeginHelixDynamicTraining
	goto_if_eq VAR_RESULT, 2, HelixDynamic_TrainingAdvance
	goto_if_ne VAR_RESULT, 1, HelixDynamic_Unavailable
	cleartrainerflag TRAINER_HELIX_PRACTICE
	trainerbattle_earlyrival TRAINER_HELIX_PRACTICE, RIVAL_BATTLE_HEAL_AFTER, HelixGenesisLab_Text_RivalDefeat, HelixGenesisLab_Text_RivalVictory
	special FinishHelixDynamicTraining
	goto_if_ne VAR_RESULT, 1, HelixDynamic_Cancel
HelixDynamic_TrainingAdvance:
	setvar VAR_0x8006, 0
	goto HelixDynamic_Advance
