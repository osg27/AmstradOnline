; Atari ST Link Play serial test boot sector (original test program).
; Receives through the MFP receive-buffer-full INTERRUPT (proves Hatari raises
; it), then for each received byte r: background colour = r, transmit (r+1).
; If nothing arrives for a while, transmit $00 to start (or restart) the chain.
; USART: /16 clock, 8 data bits, 1 stop bit, no parity; Timer D = 9600 baud.
        org     0
        bra.s   start
        dcb.b   $1e-2,0           ; BPB area, filled in by the build script
start:
        move.w  #$2700,sr
        lea     $fffffa01.w,a5    ; MFP base (odd addresses)
        bclr    #4,$fffffa07-$fffffa01(a5)      ; IERA: RBF off while configuring
        andi.b  #$f0,$fffffa1d-$fffffa01(a5)    ; Timer D stop
        move.b  #2,$fffffa25-$fffffa01(a5)      ; TDDR = 2
        ori.b   #1,$fffffa1d-$fffffa01(a5)      ; Timer D /4 -> 9600 baud
        move.b  #$88,$fffffa29-$fffffa01(a5)    ; UCR: /16, 8 bits, 1 stop, no parity
        move.b  #1,$fffffa2b-$fffffa01(a5)      ; RSR: receiver enable
        move.b  #1,$fffffa2d-$fffffa01(a5)      ; TSR: transmitter enable
        lea     rxint(pc),a0
        move.l  a0,$130.w                       ; MFP vector $4C (RBF, VR base $40)
        lea     head(pc),a0
        clr.w   (a0)+                           ; head
        clr.w   (a0)                            ; tail
        bset    #4,$fffffa07-$fffffa01(a5)      ; IERA: RBF
        bset    #4,$fffffa13-$fffffa01(a5)      ; IMRA: RBF
        move.w  #$2300,sr                       ; allow MFP (level 6)
        moveq   #0,d1                           ; idle counter
loop:
        lea     head(pc),a0
        move.w  (a0),d2
        cmp.w   2(a0),d2
        beq.s   idle
        lea     rxbuf(pc),a1
        moveq   #0,d0
        move.b  0(a1,d2.w),d0                   ; next received byte
        addq.w  #1,d2
        andi.w  #255,d2
        move.w  d2,(a0)
        move.w  d0,d3
        lsl.w   #4,d3
        or.w    d0,d3
        move.w  d3,$ffff8240.w                  ; show it as the background colour
        addq.b  #1,d0
        bsr.s   send
        moveq   #0,d1
        bra.s   loop
idle:
        addq.l  #1,d1
        cmp.l   #$00060000,d1
        bne.s   loop
        moveq   #0,d1
        moveq   #0,d0
        bsr.s   send                            ; kick-off byte
        bra.s   loop
send:
        btst    #7,$fffffa2d-$fffffa01(a5)      ; TSR: buffer empty?
        beq.s   send
        move.b  d0,$fffffa2f-$fffffa01(a5)      ; UDR
        rts
rxint:
        movem.l d0-d1/a0-a1,-(sp)
        move.b  $fffffa2f.w,d0                  ; UDR read (Hatari re-raises if more)
        lea     head(pc),a0
        lea     rxbuf(pc),a1
        move.w  2(a0),d1
        move.b  d0,0(a1,d1.w)
        addq.w  #1,d1
        andi.w  #255,d1
        move.w  d1,2(a0)
        bclr    #4,$fffffa0f.w                  ; ISRA: end of interrupt
        movem.l (sp)+,d0-d1/a0-a1
        rte
head:   dc.w    0
tail:   dc.w    0
rxbuf:  dcb.b   256,0
