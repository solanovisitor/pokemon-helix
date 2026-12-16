from pathlib import Path
import struct
# Original fixed16x32 field panel. Six numbers plus distinct card colors.
colors=[(0,0,0),(41,37,51),(105,69,46),(178,125,75),(245,224,168),(255,249,218),(104,67,153),(65,140,158),(128,178,111),(236,171,78),(177,102,125),(123,141,159),(210,216,210),(72,71,79),(216,185,127),(255,255,255)]
digits=['010110010010111','110001010100111','110001010001110','101101111001001','111100110001110','011100110101010']
frames=[]
for idx in range(6):
 a=[[0]*16 for _ in range(32)]
 for y in range(26,31):
  for x in (3,4,11,12):a[y][x]=2 if x in(3,11) else 3
 for y in range(5,26):
  for x in range(1,15):a[y][x]=1 if x in(1,14) or y in(5,25) else 3 if x in(2,13) or y in(6,24) else 4
 for y in range(8,23):
  for x in range(4,12):a[y][x]=5
 for y in range(8,12):
  for x in range(4,12):a[y][x]=6+idx
 for y in range(5):
  for x in range(3):
   if digits[idx][y*3+x]=='1':a[14+y][6+x]=1
 for x in range(5,11):a[21][x]=12
 raw=bytearray()
 for ty in range(4):
  for tx in range(2):
   for y in range(8):
    for x in range(0,8,2):raw.append(a[ty*8+y][tx*8+x] | a[ty*8+y][tx*8+x+1]<<4)
 frames.append(raw)
out=['// Original native panel: six colored cards with distinct numerals.','const u16 gHelixExhibitionPalette[16] = {'+','.join(hex((r>>3)|((g>>3)<<5)|((b>>3)<<10)) for r,g,b in colors)+'};','const u32 gHelixExhibitionPixels[6][64] = {']
for raw in frames:out.append('{'+','.join(hex(n) for n in struct.unpack('<64I',raw))+'},')
out+=['};',''];Path('science/native/helix_exhibition_pixels.h').write_text('\n'.join(out))
out=[]
for idx in range(6):out.append('static const struct SpriteFrameImage sExhibitPic%d[] = {{(const u8 *)gHelixExhibitionPixels[%d],256}};'%(idx,idx))
out.append('const struct ObjectEventGraphicsInfo gObjectEventGraphicsInfo_HelixExhibition[6] = {')
for idx in range(6):out.append('{.tileTag=TAG_NONE,.paletteTag=OBJ_EVENT_PAL_TAG_HELIX_EXHIBITION,.reflectionPaletteTag=OBJ_EVENT_PAL_TAG_NONE,.size=256,.width=16,.height=32,.paletteSlot=PALSLOT_NPC_SPECIAL,.shadowSize=SHADOW_SIZE_S,.inanimate=TRUE,.compressed=FALSE,.tracks=TRACKS_NONE,.oam=&gObjectEventBaseOam_16x32,.subspriteTables=sOamTables_16x32,.anims=sAnimTable_Inanimate,.images=sExhibitPic%d},'%idx)
out+=['};',''];Path('science/native/helix_exhibition_graphics.h').write_text('\n'.join(out))
