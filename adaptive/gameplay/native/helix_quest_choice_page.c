#include "helix_quest_choice_page.h"
int HqcPage(uint32_t count, uint32_t page, struct HqcPage *out)
{
    struct HqcPage view={0,0,255,255,0};
    uint32_t first;
    if(!out || !count || count>32 || page>15) return 0;
    first=count<=4 ? 0 : page*2;
    if((count<=4 && page) || first>=count) return 0;
    view.first=first;
    view.choices=count<=4 ? count : (count-first<2 ? count-first : 2);
    view.rows=view.choices;
    if(page) view.previous=view.rows++;
    if(first+view.choices<count) view.next=view.rows++;
    *out=view;
    return 1;
}
int HqcSelect(uint32_t count, uint32_t page, int input, uint32_t *nextPage)
{
    struct HqcPage view;
    if(!nextPage || !HqcPage(count,page,&view)) return HQC_INVALID;
    if(input==HQC_CANCEL) return HQC_CANCEL;
    if(input<0 || input>=view.rows) return HQC_INVALID;
    if(input<view.choices) { *nextPage=page;return view.first+input; }
    if(input==view.previous) { *nextPage=page-1;return HQC_PAGE_CHANGED; }
    if(input==view.next) { *nextPage=page+1;return HQC_PAGE_CHANGED; }
    return HQC_INVALID;
}
