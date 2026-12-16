HelixLaboratory_MapScripts::
	map_script MAP_SCRIPT_ON_TRANSITION, HelixGenesisLab_OnTransition
	map_script MAP_SCRIPT_ON_FRAME_TABLE, HelixGenesisLab_OnFrame
	.byte 0
HelixGenesisLab_OnTransition:
	special GetHelixGenesisState
	setvar VAR_TEMP_1, 0
	end
HelixGenesisLab_OnFrame:
	map_script_2 VAR_TEMP_0, 1, HelixGenesisLab_Welcome
	.2byte 0
HelixGenesisLab_Welcome:
	lockall
	setvar VAR_TEMP_0, 0
	special MarkHelixGenesisWelcome
	msgbox HelixGenesisLab_Text_Welcome, MSGBOX_DEFAULT
	releaseall
	end
HelixGenesisLab_Exit::
	lockall
	special GetHelixGenesisState
	goto_if_ge VAR_RESULT, 6, HelixGenesisLab_Leave
	msgbox HelixGenesisLab_Text_Stay, MSGBOX_DEFAULT
	applymovement LOCALID_PLAYER, HelixGenesisLab_StepBack
	waitmovement 0
	releaseall
	end
HelixGenesisLab_Leave:
	warp MAP_OLDALE_TOWN_HOUSE1, 4, 6
	waitstate
	releaseall
	end
HelixGenesisLab_StepBack:
	walk_up
	step_end

HelixGenesisLab_Reception::
	lock
	faceplayer
	msgbox HelixGenesisLab_Text_Reception, MSGBOX_DEFAULT
	closemessage
	multichoice 9, 0, MULTI_HELIX_RECEPTION, FALSE
	switch VAR_RESULT
	case 0, HelixGenesisLab_RegistrationLocked
	case 1, HelixGenesisLab_ChatReception
	case 2, HelixGenesisLab_Progress
	case 4, HelixDynamic_Start
	goto HelixGenesisLab_Finish
HelixGenesisLab_Registration::
	lockall
HelixGenesisLab_RegistrationLocked:
	msgbox HelixGenesisLab_Text_Soul, MSGBOX_DEFAULT
	closemessage
	multichoice 10, 0, MULTI_HELIX_SOUL, FALSE
	goto_if_ge VAR_RESULT, 3, HelixGenesisLab_Finish
	copyvar VAR_0x8004, VAR_RESULT
	addvar VAR_0x8004, 1
	special SetHelixGenesisSoul
	msgbox HelixGenesisLab_Text_Dna, MSGBOX_DEFAULT
	closemessage
	multichoice 8, 0, MULTI_HELIX_DNA, FALSE
	goto_if_ge VAR_RESULT, 2, HelixGenesisLab_Registered
	copyvar VAR_0x8004, VAR_RESULT
	special SetHelixGenesisDnaTutorial
	goto_if_eq VAR_0x8004, 0, HelixGenesisLab_Registered
	msgbox HelixGenesisLab_Text_Synthetic, MSGBOX_DEFAULT
HelixGenesisLab_Registered:
	msgbox HelixGenesisLab_Text_Registered, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish

HelixGenesisLab_Geneticist::
	lock
	faceplayer
	msgbox HelixGenesisLab_Text_Geneticist, MSGBOX_DEFAULT
	closemessage
	multichoice 8, 0, MULTI_HELIX_GENETICIST, FALSE
	switch VAR_RESULT
	case 0, HelixGenesisLab_AnalysisLocked
	case 1, HelixGenesisLab_GeneticsDepth
	case 2, HelixGenesisLab_ChatGeneticist
	goto HelixGenesisLab_Finish
HelixGenesisLab_Analysis::
	lockall
HelixGenesisLab_AnalysisLocked:
	special GetHelixGenesisState
	goto_if_lt VAR_RESULT, 2, HelixGenesisLab_NeedRegister
	goto_if_ge VAR_RESULT, 4, HelixGenesisLab_LockedRecipe
	msgbox HelixGenesisLab_Text_Analysis, MSGBOX_DEFAULT
	closemessage
	multichoice 7, 0, MULTI_HELIX_RECIPES, FALSE
	goto_if_ge VAR_RESULT, 2, HelixGenesisLab_Finish
	copyvar VAR_0x8004, VAR_RESULT
	addvar VAR_0x8004, 1
	goto_if_eq VAR_0x8004, 2, HelixGenesisLab_SecondRecipe
	msgbox HelixGenesisLab_Text_RecipeOne, MSGBOX_DEFAULT
	showmonpic SPECIES_HELIX_FOUNDER_ONE, 10, 3
	goto HelixGenesisLab_ConfirmRecipe
HelixGenesisLab_SecondRecipe:
	msgbox HelixGenesisLab_Text_RecipeTwo, MSGBOX_DEFAULT
	showmonpic SPECIES_HELIX_FOUNDER_TWO, 10, 3
HelixGenesisLab_ConfirmRecipe:
	msgbox HelixGenesisLab_Text_ConfirmRecipe, MSGBOX_YESNO
	hidemonpic
	goto_if_eq VAR_RESULT, NO, HelixGenesisLab_Cancel
	special SelectHelixGenesisRecipe
	goto_if_ne VAR_RESULT, 1, HelixGenesisLab_Invalid
	msgbox HelixGenesisLab_Text_RecipeSelected, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_GeneticsDepth:
	msgbox HelixGenesisLab_Text_Depth, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_LockedRecipe:
	special BufferHelixGenesis
	msgbox HelixGenesisLab_Text_LockedRecipe, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish

HelixGenesisLab_Preparation::
	lockall
	special GetHelixGenesisState
	goto_if_lt VAR_RESULT, 3, HelixGenesisLab_NeedRecipe
	goto_if_ge VAR_RESULT, 4, HelixGenesisLab_AlreadyPrepared
	special BufferHelixGenesis
	msgbox HelixGenesisLab_Text_Prepare, MSGBOX_YESNO
	goto_if_eq VAR_RESULT, NO, HelixGenesisLab_Cancel
	special PrepareHelixGenesis
	goto_if_ne VAR_RESULT, 1, HelixGenesisLab_Invalid
	fadescreen FADE_TO_BLACK
	delay 24
	fadescreen FADE_FROM_BLACK
	msgbox HelixGenesisLab_Text_Prepared, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_AlreadyPrepared:
	msgbox HelixGenesisLab_Text_AlreadyPrepared, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish

HelixGenesisLab_Nursery::
	lock
	faceplayer
	msgbox HelixGenesisLab_Text_Nursery, MSGBOX_DEFAULT
	closemessage
	multichoice 9, 0, MULTI_HELIX_NURSERY, FALSE
	switch VAR_RESULT
	case 0, HelixGenesisLab_IncubatorLocked
	case 1, HelixGenesisLab_FollowupLocked
	case 2, HelixGenesisLab_ChatNursery
	goto HelixGenesisLab_Finish
HelixGenesisLab_Incubator::
	lockall
HelixGenesisLab_IncubatorLocked:
	special GetHelixGenesisState
	goto_if_lt VAR_RESULT, 4, HelixGenesisLab_NeedPreparation
	goto_if_ge VAR_RESULT, 6, HelixGenesisLab_Cross
	goto_if_eq VAR_RESULT, 5, HelixGenesisLab_HatchOffer
	msgbox HelixGenesisLab_Text_Incubate, MSGBOX_YESNO
	goto_if_eq VAR_RESULT, NO, HelixGenesisLab_Cancel
	special IncubateHelixGenesis
	goto_if_ne VAR_RESULT, 1, HelixGenesisLab_Invalid
	fadescreen FADE_TO_BLACK
	delay 60
	fadescreen FADE_FROM_BLACK
	msgbox HelixGenesisLab_Text_Incubated, MSGBOX_DEFAULT
HelixGenesisLab_HatchOffer:
	special BufferHelixGenesis
	msgbox HelixGenesisLab_Text_Hatch, MSGBOX_YESNO
	goto_if_eq VAR_RESULT, NO, HelixGenesisLab_Cancel
	special AdmitHelixGenesis
	goto_if_eq VAR_RESULT, 7, HelixGenesisLab_Full
	goto_if_ne VAR_RESULT, 1, HelixGenesisLab_Invalid
	playfanfare MUS_OBTAIN_ITEM
	msgbox HelixGenesisLab_Text_Born, MSGBOX_DEFAULT
	waitfanfare
	special GetHelixGenesisState
	goto_if_eq VAR_0x8005, 1, HelixGenesisLab_BondCurious
	goto_if_eq VAR_0x8005, 2, HelixGenesisLab_BondCare
	msgbox HelixGenesisLab_Text_BondPatient, MSGBOX_DEFAULT
	goto HelixGenesisLab_AfterBirth
HelixGenesisLab_BondCurious:
	msgbox HelixGenesisLab_Text_BondCurious, MSGBOX_DEFAULT
	goto HelixGenesisLab_AfterBirth
HelixGenesisLab_BondCare:
	msgbox HelixGenesisLab_Text_BondCare, MSGBOX_DEFAULT
HelixGenesisLab_AfterBirth:
	giveitem ITEM_POKE_BALL, 5
	msgbox HelixGenesisLab_Text_Next, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_AlreadyBorn:
	msgbox HelixGenesisLab_Text_AlreadyBorn, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish

HelixGenesisLab_Followup::
	lockall
HelixGenesisLab_FollowupLocked:
	closemessage
	special GetHelixLabLanguage
	goto_if_eq VAR_RESULT, 1, HelixGenesisLab_NotesPT
	multichoice 1, 0, MULTI_HELIX_NOTES_EN, FALSE
	goto HelixGenesisLab_NotesChoice
HelixGenesisLab_NotesPT:
	multichoice 1, 0, MULTI_HELIX_NOTES_PT, FALSE
HelixGenesisLab_NotesChoice:
	goto_if_ge VAR_RESULT, 5, HelixGenesisLab_Finish
	copyvar VAR_0x8004, VAR_RESULT
	special BufferHelixLabPage
	goto_if_ne VAR_0x8004, 4, HelixGenesisLab_NotesPage
	goto_if_lt VAR_RESULT, 2, HelixGenesisLab_NotesPage
	goto_if_gt VAR_RESULT, 3, HelixGenesisLab_NotesPage
	msgbox gStringVar4, MSGBOX_YESNO
	goto_if_eq VAR_RESULT, NO, HelixGenesisLab_FollowupLocked
	special HealPlayerParty
	setvar VAR_0x8004, 5
	special BufferHelixLabPage
HelixGenesisLab_NotesPage:
	goto_if_eq VAR_0x8009, 0, HelixGenesisLab_NotesText
	showmonpic VAR_0x8009, 10, 3
	msgbox gStringVar4, MSGBOX_DEFAULT
	hidemonpic
	goto HelixGenesisLab_FollowupLocked
HelixGenesisLab_NotesText:
	msgbox gStringVar4, MSGBOX_DEFAULT
	goto HelixGenesisLab_FollowupLocked

HelixGenesisLab_Rival::
	lock
	faceplayer
	special GetHelixGenesisState
	goto_if_lt VAR_RESULT, 6, HelixGenesisLab_RivalWait
	goto_if_eq VAR_0x8007, 1, HelixGenesisLab_RivalDone
	msgbox HelixGenesisLab_Text_Rival, MSGBOX_YESNO
	goto_if_eq VAR_RESULT, NO, HelixGenesisLab_Finish
	special PrepareHelixRival
	goto_if_ne VAR_RESULT, 1, HelixGenesisLab_RivalHeal
	cleartrainerflag TRAINER_HELIX_NOA
	trainerbattle_earlyrival TRAINER_HELIX_NOA, RIVAL_BATTLE_HEAL_AFTER, HelixGenesisLab_Text_RivalDefeat, HelixGenesisLab_Text_RivalVictory
	special FinishHelixRival
	special HealPlayerParty
	msgbox HelixGenesisLab_Text_RivalAfter, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_RivalWait:
	msgbox HelixGenesisLab_Text_RivalWait, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_RivalDone:
	call HelixDynamic_OfferResume
	goto HelixTraining_EventScript_Offer
HelixGenesisLab_RivalHeal:
	msgbox HelixGenesisLab_Text_RivalHeal, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish

HelixGenesisLab_ChatReception:
	setvar VAR_0x8004, 2
	goto HelixGenesisLab_Chat
HelixGenesisLab_ChatGeneticist:
	setvar VAR_0x8004, 3
	goto HelixGenesisLab_Chat
HelixGenesisLab_ChatNursery:
	setvar VAR_0x8004, 4
HelixGenesisLab_Chat:
	special RequestLabDialogue
	waitstate
	msgbox gStringVar4, MSGBOX_DEFAULT
	special EndAiDialogue
	goto HelixGenesisLab_Finish
HelixGenesisLab_Progress:
	special GetHelixGenesisState
	goto_if_lt VAR_RESULT, 2, HelixGenesisLab_NeedRegister
	goto_if_lt VAR_RESULT, 3, HelixGenesisLab_NeedRecipe
	goto_if_lt VAR_RESULT, 4, HelixGenesisLab_NeedPreparation
	goto_if_lt VAR_RESULT, 6, HelixGenesisLab_NeedIncubator
	msgbox HelixGenesisLab_Text_Next, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_NeedRegister:
	msgbox HelixGenesisLab_Text_NeedRegister, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_NeedRecipe:
	msgbox HelixGenesisLab_Text_NeedRecipe, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_NeedPreparation:
	msgbox HelixGenesisLab_Text_NeedPreparation, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_NeedIncubator:
	msgbox HelixGenesisLab_Text_NeedIncubator, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_Cancel:
	msgbox HelixGenesisLab_Text_Cancel, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_Full:
	msgbox HelixGenesisLab_Text_Full, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_Invalid:
	msgbox HelixGenesisLab_Text_Invalid, MSGBOX_DEFAULT
HelixGenesisLab_Finish:
	releaseall
	end

HelixGenesisLab_Text_Welcome::
	.string "Welcome to the HELIX lab!\nLet's meet your first partner!\pTalk to LIA at the front desk.\nShe'll help you get started.$"
HelixGenesisLab_Text_Stay::
	.string "Your first partner is waiting here!\nTalk to LIA for a hand.\pNeed a break? Save your game\nand come back anytime.$"
HelixGenesisLab_Text_Reception::
	.string "Hi! I'm LIA.\nWhat brings you on this adventure?$"
HelixGenesisLab_Text_Soul::
	.string "Are you curious, caring, or happy\nto take things slowly? It's up to you!\pThis is your choice, not your DNA.\nYou can change your answer later.$"
HelixGenesisLab_Text_Dna::
	.string "We can show you some pretend DNA.\nIt doesn't use anyone's real data.\pWould you like a look?$"
HelixGenesisLab_Text_Synthetic::
	.string "Real DNA uses four letters: A, C, G, T.\nA variant is a difference in DNA.\pOur game uses simpler, virtual values.\nEach region has two versions.\pThese codes guide our study.\nThey don't predict a partner's looks.\pThis example uses made-up data.\nIt can't predict health or talents.$"
HelixGenesisLab_Text_Registered::
	.string "All set! Let's choose your partner.\nGo to the bench at the top right.$"
HelixGenesisLab_Text_Geneticist::
	.string "Hi! I'm ENZO.\nLet's find a partner for you!$"
HelixGenesisLab_Text_Analysis::
	.string "This old sample comes from a POKéMON\nthat lived long ago.\pIt isn't a living parent. We mix it\nwith a sample from another POKéMON.\pTwo partners are ready to choose.\nLet's take a look!$"
HelixGenesisLab_Text_RecipeOne::
	.string "Meet NAUTIL! It has a spiral shell\nand little paddle feet.\pIt comes from an ancient sample\nand a POKéMON from the coast.\pNo personal DNA was used.$"
HelixGenesisLab_Text_RecipeTwo::
	.string "Meet FERRO! Look at those long legs\nand the plates on its back!\pIt comes from an ancient sample\nand a POKéMON from the reeds.\pThis project also uses made-up DNA.\nNone of it came from a real person.$"
HelixGenesisLab_Text_ConfirmRecipe::
	.string "Choose this partner?\nYou can still look at the other one.$"
HelixGenesisLab_Text_RecipeSelected::
	.string "Good choice! Use the computer\non the left wall to get ready.$"
HelixGenesisLab_Text_Depth::
	.string "A genome is a POKéMON's set of DNA.\nVariants are differences in that DNA.\pTraits come from how parts work\ntogether, not an average of colors.\pOur model only allows some mixes.\nA match doesn't promise a future baby.\pThe ancient sample isn't alive.\nIt gets no XP when a partner hatches.$"
HelixGenesisLab_Text_LockedRecipe::
	.string "{STR_VAR_1}'s project is ready!\nLet's finish at the left computer.$"
HelixGenesisLab_Text_Prepare::
	.string "Ready to choose {STR_VAR_1} for good?\nYou can't switch after this step.$"
HelixGenesisLab_Text_Prepared::
	.string "Ready! INA will help your partner\nhatch at the bench on the right.$"
HelixGenesisLab_Text_AlreadyPrepared::
	.string "Everything is ready!\nGo see INA by the incubator.$"
HelixGenesisLab_Text_Nursery::
	.string "I'm INA! I'll help your partner\nhatch, then help you care for it.$"
HelixGenesisLab_Text_Incubate::
	.string "Shall we warm up the egg?\nYour partner will be ready soon!$"
HelixGenesisLab_Text_Incubated::
	.string "All ready! Your partner can hatch.\nLet's welcome it together!$"
HelixGenesisLab_Text_Hatch::
	.string "Ready to welcome {STR_VAR_1}\nas your first partner?$"
HelixGenesisLab_Text_Born::
	.string "{STR_VAR_1} comes closer!\nYour new partner joined the team!$"
HelixGenesisLab_Text_BondCurious::
	.string "An adventure full of discoveries!\nWhat will you two find first?$"
HelixGenesisLab_Text_BondCare::
	.string "Take good care of each other!\nYou'll learn what your partner likes.$"
HelixGenesisLab_Text_BondPatient::
	.string "Take your time and watch closely.\nYour partner has lots to show you!$"
HelixGenesisLab_Text_Next::
	.string "Open POKéMON, then SUMMARY\nto meet your new partner!\pRemember to save your game.\nNOA is here if you'd like to battle.\pWhen you're ready, visit IVO\nin LITTLEROOT.$"
HelixGenesisLab_Text_AlreadyBorn::
	.string "Your partner has already hatched!\nCheck your team or the PC.$"
HelixGenesisLab_Text_Followup::
	.string "How are you and {STR_VAR_1} doing?\nWould your team like a rest?$"
HelixGenesisLab_Text_Healed::
	.string "Your team feels great!\nYou're ready for more adventures!$"
HelixGenesisLab_Text_NeedRegister::
	.string "Talk to LIA at the front desk first.\nShe'll help you get started!$"
HelixGenesisLab_Text_NeedRecipe::
	.string "Choose a partner at the bench\nin the top-right corner.$"
HelixGenesisLab_Text_NeedPreparation::
	.string "Next, use the computer\non the left wall.$"
HelixGenesisLab_Text_NeedIncubator::
	.string "Your partner is ready to hatch!\nVisit INA at the right-hand bench.$"
HelixGenesisLab_Text_Cancel::
	.string "No rush! Your progress is safe.\nCome back whenever you're ready.$"
HelixGenesisLab_Text_Full::
	.string "Your team is full! Make room\nat the PC, then come back.$"
HelixGenesisLab_Text_Invalid::
	.string "I can't read this record right now.\nYour partner's data is safe.$"
HelixGenesisLab_Text_Rival::
	.string "NOA: Want a practice battle?\nWe'll heal both teams afterward.\pThere's no prize or bet.\nIt's just for fun!$"
HelixGenesisLab_Text_RivalWait::
	.string "NOA: Hatch your partner first!\nI'll be here when you're ready.$"
HelixGenesisLab_Text_RivalDone::
	.string "NOA: That was fun!\nWe're not ready for a rematch yet.\pGo explore with your partner!$"
HelixGenesisLab_Text_RivalHeal::
	.string "NOA: Let's help your team rest.\nINA can heal them!$"
HelixGenesisLab_Text_RivalDefeat::
	.string "That was a great battle!\nYou two make a good team!$"
HelixGenesisLab_Text_RivalVictory::
	.string "Let's help everyone rest.\nThen you can try again!$"
HelixGenesisLab_Text_RivalAfter::
	.string "NOA: Everyone's healed!\nGo enjoy your adventure!$"

@ The only prepared living-parent cross. Preview/cancel never call admission.
HelixGenesisLab_Cross:
	special GetHelixLabLanguage
	copyvar VAR_TEMP_2, VAR_RESULT
	special GetHelixCrossState
	switch VAR_RESULT
	case 0, HelixGenesisLab_CrossInvalid
	case 2, HelixGenesisLab_CrossBorn
	case 3, HelixGenesisLab_CrossOther
	case 4, HelixGenesisLab_CrossWait
	case 5, HelixGenesisLab_CrossBoxed
	case 6, HelixGenesisLab_CrossHeal
	case 7, HelixGenesisLab_CrossFull
	case 8, HelixGenesisLab_CrossMissing
	case 9, HelixGenesisLab_CrossLocked
	showmonpic SPECIES_HELIX_CHILD, 10, 3
	goto_if_eq VAR_TEMP_2, 1, HelixGenesisLab_CrossPreviewPT
	msgbox HelixGenesisLab_Text_CrossPreviewEN, MSGBOX_DEFAULT
	msgbox HelixGenesisLab_Text_CrossConfirmEN, MSGBOX_YESNO
	goto HelixGenesisLab_CrossChoice
HelixGenesisLab_CrossPreviewPT:
	msgbox HelixGenesisLab_Text_CrossPreviewPT, MSGBOX_DEFAULT
	msgbox HelixGenesisLab_Text_CrossConfirmPT, MSGBOX_YESNO
HelixGenesisLab_CrossChoice:
	hidemonpic
	goto_if_ne VAR_RESULT, YES, HelixGenesisLab_CrossCancel
	special AdmitHelixCross
	goto_if_ne VAR_RESULT, 1, HelixGenesisLab_Cross
	playfanfare MUS_OBTAIN_ITEM
	goto_if_eq VAR_TEMP_2, 1, HelixGenesisLab_CrossSuccessPT
	msgbox HelixGenesisLab_Text_CrossSuccessEN, MSGBOX_DEFAULT
	goto HelixGenesisLab_CrossSuccessWait
HelixGenesisLab_CrossSuccessPT:
	msgbox HelixGenesisLab_Text_CrossSuccessPT, MSGBOX_DEFAULT
HelixGenesisLab_CrossSuccessWait:
	waitfanfare
	goto HelixGenesisLab_Finish
HelixGenesisLab_CrossInvalid:
	goto_if_eq VAR_TEMP_2, 1, HelixGenesisLab_CrossInvalidPT
	msgbox HelixGenesisLab_Text_CrossInvalidEN, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_CrossInvalidPT:
	msgbox HelixGenesisLab_Text_CrossInvalidPT, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_CrossBorn:
	goto_if_eq VAR_TEMP_2, 1, HelixGenesisLab_CrossBornPT
	msgbox HelixGenesisLab_Text_CrossBornEN, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_CrossBornPT:
	msgbox HelixGenesisLab_Text_CrossBornPT, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_CrossOther:
	goto_if_eq VAR_TEMP_2, 1, HelixGenesisLab_CrossOtherPT
	msgbox HelixGenesisLab_Text_CrossOtherEN, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_CrossOtherPT:
	msgbox HelixGenesisLab_Text_CrossOtherPT, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_CrossWait:
	goto_if_eq VAR_TEMP_2, 1, HelixGenesisLab_CrossWaitPT
	msgbox HelixGenesisLab_Text_CrossWaitEN, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_CrossWaitPT:
	msgbox HelixGenesisLab_Text_CrossWaitPT, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_CrossBoxed:
	goto_if_eq VAR_TEMP_2, 1, HelixGenesisLab_CrossBoxedPT
	msgbox HelixGenesisLab_Text_CrossBoxedEN, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_CrossBoxedPT:
	msgbox HelixGenesisLab_Text_CrossBoxedPT, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_CrossHeal:
	goto_if_eq VAR_TEMP_2, 1, HelixGenesisLab_CrossHealPT
	msgbox HelixGenesisLab_Text_CrossHealEN, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_CrossHealPT:
	msgbox HelixGenesisLab_Text_CrossHealPT, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_CrossFull:
	goto_if_eq VAR_TEMP_2, 1, HelixGenesisLab_CrossFullPT
	msgbox HelixGenesisLab_Text_CrossFullEN, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_CrossFullPT:
	msgbox HelixGenesisLab_Text_CrossFullPT, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_CrossMissing:
	goto_if_eq VAR_TEMP_2, 1, HelixGenesisLab_CrossMissingPT
	msgbox HelixGenesisLab_Text_CrossMissingEN, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_CrossMissingPT:
	msgbox HelixGenesisLab_Text_CrossMissingPT, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_CrossCancel:
	goto_if_eq VAR_TEMP_2, 1, HelixGenesisLab_CrossCancelPT
	msgbox HelixGenesisLab_Text_CrossCancelEN, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_CrossCancelPT:
	msgbox HelixGenesisLab_Text_CrossCancelPT, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_Text_CrossInvalidEN:
	.string "This family record needs a check.\nNothing has been changed.$"
HelixGenesisLab_Text_CrossInvalidPT:
	.string "O registro precisa ser conferido.\nNada foi alterado.$"
HelixGenesisLab_Text_CrossBornEN:
	.string "CORAL has already joined your story!\nThis birth cannot happen twice.\pNAUTIL and REVA keep their birth XP.\nFind CORAL in your party or PC.$"
HelixGenesisLab_Text_CrossBornPT:
	.string "CORAL já faz parte da sua história!\nEste nascimento acontece uma só vez.\pNAUTIL e REVA mantêm o XP recebido.\nVeja CORAL na equipe ou no PC.$"
HelixGenesisLab_Text_CrossOtherEN:
	.string "FERRO has no prepared cross yet.\nThis cradle pairs NAUTIL with REVA.\pYour companion stays with you.\nMore families await future research.$"
HelixGenesisLab_Text_CrossOtherPT:
	.string "FERRO ainda não tem um par aqui.\nEste berço combina NAUTIL com REVA.\pSeu companheiro continua com você.\nOutras famílias aguardam pesquisa.$"
HelixGenesisLab_Text_CrossWaitEN:
	.string "Welcome your first companion first.\nThen we can study a new family.$"
HelixGenesisLab_Text_CrossWaitPT:
	.string "Receba seu primeiro companheiro.\nDepois, veremos uma nova família.$"
HelixGenesisLab_Text_CrossBoxedEN:
	.string "NAUTIL is resting in the PC.\nWithdraw it to join REVA here.\pCORAL will wait for you.\nNothing has been born or rewarded.$"
HelixGenesisLab_Text_CrossBoxedPT:
	.string "NAUTIL está descansando no PC.\nRetire-o para encontrar REVA aqui.\pCORAL vai esperar por você.\nNada nasceu nem recebeu recompensa.$"
HelixGenesisLab_Text_CrossHealEN:
	.string "NAUTIL needs care before this birth.\nRest with INA, then try again.\pCORAL will wait unchanged.\nNo birth XP has been awarded.$"
HelixGenesisLab_Text_CrossHealPT:
	.string "NAUTIL precisa de cuidados primeiro.\nDescanse com INA e tente de novo.\pCORAL vai esperar sem mudanças.\nNinguém ganhou XP de nascimento.$"
HelixGenesisLab_Text_CrossFullEN:
	.string "Make one free place in your party.\nThe CENTER PC can help.\pCORAL will wait unchanged.\nNo birth XP has been awarded.$"
HelixGenesisLab_Text_CrossFullPT:
	.string "Abra um lugar na sua equipe.\nO PC do CENTRO pode ajudar.\pCORAL vai esperar sem mudanças.\nNinguém ganhou XP de nascimento.$"
HelixGenesisLab_Text_CrossMissingEN:
	.string "We cannot find your NAUTIL.\nBring your original companion here.\pIts identity is safely kept.\nWe will never create a replacement.$"
HelixGenesisLab_Text_CrossMissingPT:
	.string "Não encontramos seu NAUTIL.\nTraga seu companheiro original.\pSua identidade continua registrada.\nNão vamos criar uma cópia.$"
HelixGenesisLab_Text_CrossCancelEN:
	.string "Take your time. CORAL will wait.\nNo birth or XP reward happened.\pReturn to this cradle to continue.\nThe same family will be waiting.$"
HelixGenesisLab_Text_CrossCancelPT:
	.string "Tudo bem. CORAL vai esperar.\nNão houve nascimento nem XP.\pVolte a este berço para continuar.\nA mesma família estará esperando.$"
HelixGenesisLab_Text_CrossPreviewEN:
	.string "NAUTIL + REVA can welcome CORAL!\nNOA brings REVA, a living parent.\pCORAL has a spiral shell and a long,\nsplit tail: traits from both parents.\pThis is one prepared family.\nEach parent gains 125 XP at birth.$"
HelixGenesisLab_Text_CrossPreviewPT:
	.string "NAUTIL + REVA podem receber CORAL!\nNOA traz REVA, um progenitor vivo.\pCORAL tem concha espiral e uma longa\ncauda dividida: traços dos dois.\pEsta é uma família preparada.\nCada progenitor ganha 125 XP uma vez.$"
HelixGenesisLab_Text_CrossConfirmEN:
	.string "Welcome CORAL into your party now?\nNOA keeps REVA as their companion.$"
HelixGenesisLab_Text_CrossConfirmPT:
	.string "Receber CORAL na sua equipe agora?\nREVA fica com NOA.$"
HelixGenesisLab_Text_CrossSuccessEN:
	.string "CORAL joins your party!\nNAUTIL and REVA each gained 125 XP.\pCheck its birthday on ORIGIN.\nSave normally to keep this new life.\pPOKéDEX: R opens the companion sheet.\nSTART switches between your family.$"
HelixGenesisLab_Text_CrossSuccessPT:
	.string "CORAL entrou na sua equipe!\nNAUTIL e REVA ganharam 125 XP cada.\pVeja a data de nascimento em ORIGEM.\nSalve para guardar esta nova vida.\pPOKéDEX: R abre a ficha.\nSTART alterna entre sua família.$"

HelixGenesisLab_CrossLocked:
	goto_if_eq VAR_TEMP_2, 1, HelixGenesisLab_CrossLockedPT
	msgbox HelixGenesisLab_Text_CrossLockedEN, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_CrossLockedPT:
	msgbox HelixGenesisLab_Text_CrossLockedPT, MSGBOX_DEFAULT
	goto HelixGenesisLab_Finish
HelixGenesisLab_Text_CrossLockedEN:
	.string "CORAL isn't ready to join us yet.\nKeep exploring with your partner!\pWe'll need a new adventure first.\nNo new birth or XP happens here.$"
HelixGenesisLab_Text_CrossLockedPT:
	.string "CORAL ainda não pode vir com vocês.\nContinue explorando com seu parceiro!\pAntes, falta uma nova aventura.\nAqui não há nascimento nem XP.$"
