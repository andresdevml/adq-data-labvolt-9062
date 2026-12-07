; ---------------------------------------------------------------------------
; Parche de streaming continuo para el DAI LabVolt 9062-12 (8051 EZ-USB).
;
; Se ensambla y enlaza en 0x0C50 (zona libre de la imagen de fabrica, que
; termina en 0x0C44) y se aplican cinco "hooks" sobre la imagen original:
;
;   0x0745  -> nstart   (arranque de adquisicion: sin cabecera de 2 bytes y
;                        sin esperar el fin de bloque cuando se pide streaming
;                        con blk[5] == 0xFF)
;   0x0871  -> isr      (Timer2 ISR: escribe 2 B por muestra en el anillo de
;                        16 KiB en RAM externa 0x8000..0xBFFF, con vuelta en
;                        0xC000)
;   0x0517  -> service  (bucle principal: detecta flancos de ENTRADA SINC.
;                        [TTL] y vacia el anillo hacia EP 0x82; luego ejecuta
;                        el codigo original 0x0B08)
;   0x0B1F  -> ntail    (evita el volcado por bloques 0x09A9 en streaming)
;   0x0AB6  -> stopclr  (ISR de parada EP 0x06: apaga Timer2 y streaming)
;
; Nota importante: en este EZ-USB la instruccion MOVX @Ri NO usa P2 como byte
; alto (direcciona 0x00xx y pisa la tabla de vectores). Por eso todo el acceso
; a memoria se hace con DPTR o con el AUTOPTR (0x7FE3/0x7FE4/0x7FE5).
;
; Reparto de punteros:
;   - ISR: puntero de escritura en 0x12/0x13, accede con DPTR.
;   - Drain: puntero de lectura en 0x17/0x18, accede con el AUTOPTR y escribe
;     en IN2BUF con DPTR. La ISR nunca toca el AUTOPTR, asi que no hay carreras.
;
; Formato de paquete EP 0x82 (64 B):
;   [n_flancos_SINC, nivel_SINC, wrL, wrH] + 60 B de datos (30 muestras de 2 B)
;
; Variables en RAM interna directa (banco 2/3, no usados por el firmware):
;   0x12/0x13  puntero de escritura del anillo (ISR)
;   0x14       ultimo nivel de ENTRADA SINC. [TTL]
;   0x15       contador de flancos de subida de ENTRADA SINC. [TTL]
;   0x16       bandera de inicializacion del detector SINC
;   0x17/0x18  puntero de lectura del anillo (drain)
;   0x19/0x1A  temporales del drain (calculo de disponibilidad)
;   0x1B       bandera de streaming activo (1 = streaming)
; ---------------------------------------------------------------------------

	.module fw9062_stream

	.area CODE (REL)

; ---------------------------------------------------------------------------
; ISR de Timer2 (sustituye a 0x0871)
; ---------------------------------------------------------------------------
isr:
	push	acc
	push	dph
	push	dpl
	push	psw
	mov	psw,#0x08		; banco 1 (R0..R7 = 0x08..0x0F)

	clr	0xCF			; CLR TF2

	; --- seleccion de canal MUX -------------------------------------------
	mov	a,0x22			; indice de canal actual
	clr	c
	subb	a,0x31			; 0x31 = n_ch (blk[7])
	jc	isr_mux
	mov	0x22,#0x00
isr_mux:
	mov	a,#0x32			; tabla de codigos MUX
	add	a,0x22
	mov	r0,a
	mov	a,@r0
	mov	dptr,#0x7845
	movx	@dptr,a
	inc	0x22

	; --- espera de asentamiento del MUX/ADC (24 NOP) ----------------------
	nop
	nop
	nop
	nop
	nop
	nop
	nop
	nop
	nop
	nop
	nop
	nop
	nop
	nop
	nop
	nop
	nop
	nop
	nop
	nop
	nop
	nop
	nop
	nop

	; --- lectura del par ADC (0x7842 = [ADC11..8 | eco], 0x7846 = ADC7..0)
	mov	dptr,#0x7842
	movx	a,@dptr
	mov	r2,a
	mov	dptr,#0x7846
	movx	a,@dptr
	mov	r3,a

	mov	a,0x1B			; 1 = modo streaming continuo
	jz	isr_block

	; --- modo streaming: guardar 2 B en el anillo 0x8000..0xBFFF ---------
	mov	a,0x13
	mov	dph,a
	mov	a,0x12
	mov	dpl,a
	mov	a,r2
	movx	@dptr,a
	inc	dptr
	mov	a,r3
	movx	@dptr,a
	inc	dptr
	mov	a,dpl
	mov	0x12,a
	mov	a,dph
	mov	0x13,a

	; --- contador de muestras dentro del paquete (32 muestras = 64 B)
	inc	r5
	cjne	r5,#0x20,isr_ret
	mov	r5,#0x00

	; --- vuelta del anillo: si el puntero llego a 0xC000 -> 0x8000
	cjne	a,#0xC0,isr_ret		; A = DPH del puntero nuevo
	mov	0x13,#0x80
	mov	0x12,#0x00
	sjmp	isr_ret

isr_block:
	mov	dptr,#0x7FE5		; comportamiento clasico por bloques
	mov	a,r2
	movx	@dptr,a
	mov	a,r3
	movx	@dptr,a
	djnz	0x24,isr_ret
	dec	0x23

isr_ret:
	pop	psw
	pop	dpl
	pop	dph
	pop	acc
	reti

; ---------------------------------------------------------------------------
; Arranque de adquisicion (sustituye a 0x0745)
; ---------------------------------------------------------------------------
nstart:
	mov	0x1B,#0x00		; por defecto, modo bloques
	mov	dptr,#0x7FE3		; AUTOPTRH = 0x80
	mov	a,#0x80
	movx	@dptr,a
	clr	a
	mov	dptr,#0x7FE4		; AUTOPTRL = 0x00
	movx	@dptr,a

	mov	a,0x2F			; 0xFF = streaming continuo
	cjne	a,#0xFF,ns_header
	sjmp	ns_setup

ns_header:
	; cabecera clasica de 2 bytes con el estado de trigger (modo bloques)
	mov	dptr,#0x7F9A
	movx	a,@dptr
	anl	a,#0x20
	mov	dptr,#0x7FE5
	movx	@dptr,a
	mov	dptr,#0x7F9A
	movx	a,@dptr
	anl	a,#0x20
	mov	dptr,#0x7FE5
	movx	@dptr,a

ns_setup:
	; contador de flancos SINC limpio en cada arranque
	mov	0x15,#0x00
	mov	0x14,#0x00
	mov	0x16,#0x00
	mov	a,0x2F
	cjne	a,#0xFF,ns_orig
	; --- modo streaming: configurar Timer2 y volver sin esperar bloques ---
	mov	0x0D,#0x00		; R5 (banco 1) = muestras dentro del paquete
	mov	0x12,#0x00		; puntero escritura del anillo
	mov	0x13,#0x80
	mov	0x17,#0x00		; puntero lectura del anillo
	mov	0x18,#0x80
	mov	0x1B,#0x01		; streaming activo
	mov	0x8D,0x2B		; TH1    = blk[1]
	mov	0xCB,0x2C		; RCAP2H = blk[2]
	mov	0xCA,0x2D		; RCAP2L = blk[3]
	mov	a,0x2E			; blk[4] -> T2CON.1
	jz	ns_t2_0
	orl	0xC8,#0x02
	sjmp	ns_t2_1
ns_t2_0:
	anl	0xC8,#0xFD
ns_t2_1:
	mov	0x23,0x2F		; contador de bloques = 0xFF
	clr	a
	mov	0x24,a
	mov	0x22,0x31		; indice MUX = n_ch
	clr	0xCF			; CLR TF2
	setb	0xAD			; SETB ET2
	ret

ns_orig:
	ljmp	0x0764			; comportamiento original (modo bloques)

; ---------------------------------------------------------------------------
; Servicio llamado desde el bucle principal (sustituye a "LCALL 0x0B08")
; ---------------------------------------------------------------------------
service:
	lcall	sincsrv
	lcall	drain
	ljmp	0x0B08

; ---------------------------------------------------------------------------
; Deteccion de flancos de ENTRADA SINC. [TTL] (0x7F9A.4)
; ---------------------------------------------------------------------------
sincsrv:
	mov	a,0x16			; inicializacion del detector
	jnz	ss_sample
	mov	dptr,#0x7F9A
	movx	a,@dptr
	anl	a,#0x10
	jz	ss_init_low
	mov	0x14,#0x01
	sjmp	ss_init_done
ss_init_low:
	mov	0x14,#0x00
ss_init_done:
	mov	0x16,#0x01

ss_sample:
	mov	dptr,#0x7F9A
	movx	a,@dptr
	anl	a,#0x10
	jz	ss_low
	mov	a,0x14
	jnz	ss_ret			; ya estaba en alto
	mov	0x14,#0x01
	inc	0x15			; nuevo flanco de subida
ss_ret:
	ret
ss_low:
	mov	0x14,#0x00
	ret

; ---------------------------------------------------------------------------
; Recepcion de EP 0x04 OUT (sustituye a 0x051D)
;   - en modo bloques: comportamiento original (copia 29 B a 0x2A..0x46)
;   - en streaming: copia SOLO blk[24..27] a 0x42..0x45 y, si blk[28].7 == 1,
;     llama al bit-banging SPI de los DAC (0x059B). Nunca toca 0x2A..0x41
;     (Timer2 y tabla MUX siguen intactos).
; ---------------------------------------------------------------------------
outblk:
	mov	a,0x1B
	jnz	ob_stream
	; modo bloques: continuar el cuerpo original de 0x051D (ya parcheado)
	mov	dptr,#0x7CC0
	ljmp	0x0520
ob_stream:
	mov	dptr,#0x7CD8		; OUT4BUF + 24 = blk[24]
	movx	a,@dptr
	mov	0x42,a
	inc	dptr
	movx	a,@dptr
	mov	0x43,a
	inc	dptr
	movx	a,@dptr
	mov	0x44,a
	inc	dptr
	movx	a,@dptr
	mov	0x45,a
	inc	dptr
	movx	a,@dptr		; blk[28]: bit 7 = actualizar DAC
	jb	acc.7,ob_spi
	ret
ob_spi:
	lcall	0x059B
	ret

; ---------------------------------------------------------------------------
; Vaciado del anillo 0x8000..0xBFFF hacia EP 0x82
;   - lectura del anillo con el AUTOPTR (no lo toca la ISR)
;   - escritura en IN2BUF (0x7E00) con DPTR
;   - paquete: [0x15 = n_flancos, 0x14 = nivel, 62 B de muestras]
; ---------------------------------------------------------------------------
drain:
	mov	a,0x1B
	jnz	drain_go
	ret
drain_go:
	mov	r4,#0x01		; un paquete por llamada (prueba)

drain_loop:
	; disponibles = (wr - rd) & 0x3FFF  (leer HIGH antes que LOW: si hay
	; interrupcion a mitad, el resultado queda subestimado, nunca sobreestimado)
drain_rdwr:
	mov	a,0x13		; byte alto del puntero de escritura
	mov	0x1A,a
	mov	a,0x12		; byte bajo
	mov	0x19,a
	mov	a,0x13		; releer el alto: si cambio (vuelta del anillo)
	cjne	a,0x1A,rdwr_bad	; durante la lectura, reintentar
	sjmp	rdwr_ok
rdwr_bad:
	sjmp	drain_rdwr
rdwr_ok:
	clr	c
	mov	a,0x19		; wrL
	subb	a,0x17		; - rdL
	mov	0x1C,a
	mov	a,0x1A		; wrH
	subb	a,0x18		; - rdH
	anl	a,#0x3F
	mov	0x1A,a
	jnz	drain_have
	mov	a,0x1C
	cjne	a,#0x3E,drain_chk	; exigir 62 B: evita leer la muestra en curso
drain_chk:
	jnc	drain_have
	ret

drain_have:
	; AUTOPTR = puntero de lectura del anillo
	mov	dptr,#0x7FE3
	mov	a,0x18
	movx	@dptr,a
	inc	dptr			; 0x7FE4 = AUTOPTRL
	mov	a,0x17
	movx	@dptr,a

	; cabecera: flancos SINC y nivel
	mov	dptr,#0x7E00
	mov	a,0x15
	movx	@dptr,a
	inc	dptr
	mov	a,0x14
	movx	@dptr,a
	inc	dptr
	mov	a,0x12
	movx	@dptr,a
	inc	dptr
	mov	a,0x13
	movx	@dptr,a

	; 60 bytes de datos (30 muestras): AUTODATA -> IN2BUF.
	; Si la ventana cruza el final del anillo (0xC000), se copia en dos
	; tramos reiniciando el AUTOPTR en 0x8000.
	mov	r2,#0x04
	mov	a,0x18		; rdH
	cjne	a,#0xBF,drain_copy60
	mov	a,0x17		; rdL
	add	a,#0x3C		; si no desborda, la ventana no cruza
	jnc	drain_copy60
	; primer tramo: hasta 0xBFFF
	clr	c
	clr	a
	subb	a,0x17		; 0x100 - rdL
	mov	r6,a
	lcall	drain_copy_n
	; AUTOPTR = 0x8000
	mov	dptr,#0x7FE3
	mov	a,#0x80
	movx	@dptr,a
	inc	dptr
	clr	a
	movx	@dptr,a
	; segundo tramo: rdL + 0x3C (mod 256) bytes
	mov	a,0x17
	add	a,#0x3C
	mov	r6,a
	lcall	drain_copy_n
	sjmp	drain_copy_done
drain_copy60:
	mov	r6,#0x3C
	lcall	drain_copy_n
drain_copy_done:

	; avanzar el puntero de lectura 60 B (mod 0x4000, base 0x8000)
	mov	a,0x17
	add	a,#0x3C
	mov	0x17,a
	mov	a,0x18
	addc	a,#0x00
	anl	a,#0x3F
	orl	a,#0x80
	mov	0x18,a

	; disparar el paquete por EP 0x82
	mov	dptr,#0x7FB9		; IN2BC
	mov	a,#0x40
	movx	@dptr,a
drain_wait:
	mov	dptr,#0x7FB8		; IN2CS
	movx	a,@dptr
	jb	acc.1,drain_wait
	djnz	r4,drain_more
	ret
drain_more:
	ljmp	drain_loop

; ---------------------------------------------------------------------------
; Evita el volcado por bloques 0x09A9 cuando se pide streaming
; ---------------------------------------------------------------------------
ntail:
	mov	a,0x1B
	jnz	nt_ret
	ljmp	0x09A9
nt_ret:
	ret

; ---------------------------------------------------------------------------
; ISR de parada EP 0x06 (sustituye a "MOV 23h,#0" en 0x0AB0)
; ---------------------------------------------------------------------------
stopclr:
	clr	0xAD			; CLR ET2
	mov	0x1B,#0x00		; streaming inactivo
	mov	0x23,#0x00		; aborta la espera del modo bloques
	ret

; Copia R6 bytes desde AUTODATA (0x7FE5, autoincrementa AUTOPTR) a IN2BUF
; empezando en el offset R2. Usada por drain (banco 0 de registros).
drain_copy_n:
dcn_loop:
	mov	dptr,#0x7FE5		; AUTODATA (autoincrementa AUTOPTR)
	movx	a,@dptr
	mov	r3,a
	mov	a,r2
	mov	dpl,a
	mov	dph,#0x7E
	mov	a,r3
	movx	@dptr,a
	inc	r2
	djnz	r6,dcn_loop
	ret

; variantes minimas para depuracion incremental
svcplain:
	ljmp	0x0B08
svcdrain:
	lcall	drain
	ljmp	0x0B08
svcsinc:
	lcall	sincsrv
	ljmp	0x0B08
