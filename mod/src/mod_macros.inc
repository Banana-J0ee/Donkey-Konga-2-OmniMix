# Macros for patched game code (included into every patched asm file).

# reg = number of regular songs + add.  reg must not be r0.
.macro LOAD_SONGS reg, add=0
    .if \reg == 0
    .error "LOAD_SONGS cannot target r0"
    .endif
    lis \reg, gNumSongs@ha
    lwz \reg, gNumSongs@l(\reg)
    .if \add
    addi \reg, \reg, \add
    .endif
.endm

# r0 = number of regular songs + add, via a scratch register.
.macro LOAD_SONGS_R0 add=0, tmp=r12
    lis \tmp, gNumSongs@ha
    lwz \tmp, gNumSongs@l(\tmp)
    addi r0, \tmp, \add
.endm

# Signed / unsigned compare of reg with (number of regular songs + add).
# Replaces `cmpwi reg, 0x20 + add`.  Clobbers tmp.
.macro CMPW_SONGS reg, add=0, tmp=r12
    LOAD_SONGS \tmp, \add
    cmpw \reg, \tmp
.endm
.macro CMPLW_SONGS reg, add=0, tmp=r12
    LOAD_SONGS \tmp, \add
    cmplw \reg, \tmp
.endm

# reg = number of panels on the song wheel + add (songs, "return" panels,
# Random and the final command panel; N + 2 when no extra panels are asked for).
.macro LOAD_WHEEL reg, add=0
    .if \reg == 0
    .error "LOAD_WHEEL cannot target r0"
    .endif
    lis \reg, gWheelCount@ha
    lwz \reg, gWheelCount@l(\reg)
    .if \add
    addi \reg, \reg, \add
    .endif
.endm
.macro CMPW_WHEEL reg, add=0, tmp=r12
    LOAD_WHEEL \tmp, \add
    cmpw \reg, \tmp
.endm
