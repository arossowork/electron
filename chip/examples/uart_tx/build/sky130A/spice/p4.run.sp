* Path from _322_/Q v to _323_/D v
.include "/work/spice/models.sp"
.include "p4.real.subckt"
.tran 7.796e-12 3.898e-09
.temp 25


**************
* Input source
**************

v1 clk 0 pwl(
+0.000000e+00 0.000000e+00
+3.000000e-10 0.000000e+00
+3.523100e-10 1.800000e+00
+8.000000e-10 1.800000e+00
+8.523100e-10 0.000000e+00
+1.500000e-09 0.000000e+00
+1.552310e-09 1.800000e+00
+4.002520e-09 1.800000e+00
+)

*****************
* Stage instances
*****************

xstage1 clk clkbuf_0_clk/A stage1
xstage2 clkbuf_0_clk/A clkbuf_0_clk/X clkbuf_2_0__f_clk/A stage2
xstage3 clkbuf_2_0__f_clk/A clkbuf_2_0__f_clk/X _322_/CLK stage3
xstage4 _322_/CLK _322_/Q _156_/D stage4
xstage5 _156_/D _156_/Y _157_/A2 stage5
xstage6 _157_/A2 _157_/Y _323_/D stage6

***************
* Stage subckts
***************

.subckt stage1 clk clkbuf_0_clk/A
* Net clk
R1 clk clk:36 4.012e+01
R2 clk:36 clk:38 1.045e+01
R3 clk:38 clkbuf_0_clk/A 1.516e+01
C1 clk 0 3.108e-15
C2 clk:36 0 4.318e-15
C3 clk:38 0 9.674e-16
C4 clkbuf_0_clk/A 0 8.864e-17
.ends

.subckt stage2 clkbuf_0_clk/A clkbuf_0_clk/X clkbuf_2_0__f_clk/A
* Gate clkbuf_0_clk A -> X
xclkbuf_0_clk clkbuf_0_clk/A clkbuf_0_clk/VGND clkbuf_0_clk/VNB clkbuf_0_clk/VPB clkbuf_0_clk/VPWR clkbuf_0_clk/X sky130_fd_sc_hd__clkbuf_16
v1 clkbuf_0_clk/VGND 0 0.000
v2 clkbuf_0_clk/VNB 0 0.000
v3 clkbuf_0_clk/VPB 0 1.800
v4 clkbuf_0_clk/VPWR 0 1.800

* Load pins
xclkbuf_2_1__f_clk clkbuf_2_1__f_clk/A clkbuf_2_1__f_clk/VGND clkbuf_2_1__f_clk/VNB clkbuf_2_1__f_clk/VPB clkbuf_2_1__f_clk/VPWR clkbuf_2_1__f_clk/X sky130_fd_sc_hd__clkbuf_16
v5 clkbuf_2_1__f_clk/VGND 0 0.000
v6 clkbuf_2_1__f_clk/VNB 0 0.000
v7 clkbuf_2_1__f_clk/VPB 0 1.800
v8 clkbuf_2_1__f_clk/VPWR 0 1.800

xclkbuf_2_2__f_clk clkbuf_2_2__f_clk/A clkbuf_2_2__f_clk/VGND clkbuf_2_2__f_clk/VNB clkbuf_2_2__f_clk/VPB clkbuf_2_2__f_clk/VPWR clkbuf_2_2__f_clk/X sky130_fd_sc_hd__clkbuf_16
v9 clkbuf_2_2__f_clk/VGND 0 0.000
v10 clkbuf_2_2__f_clk/VNB 0 0.000
v11 clkbuf_2_2__f_clk/VPB 0 1.800
v12 clkbuf_2_2__f_clk/VPWR 0 1.800

xclkbuf_2_3__f_clk clkbuf_2_3__f_clk/A clkbuf_2_3__f_clk/VGND clkbuf_2_3__f_clk/VNB clkbuf_2_3__f_clk/VPB clkbuf_2_3__f_clk/VPWR clkbuf_2_3__f_clk/X sky130_fd_sc_hd__clkbuf_16
v13 clkbuf_2_3__f_clk/VGND 0 0.000
v14 clkbuf_2_3__f_clk/VNB 0 0.000
v15 clkbuf_2_3__f_clk/VPB 0 1.800
v16 clkbuf_2_3__f_clk/VPWR 0 1.800

* Net clknet_0_clk
R1 clkbuf_0_clk/X clknet_0_clk:6 1.190e+01
R2 clknet_0_clk:6 clknet_0_clk:13 8.723e+00
R3 clknet_0_clk:13 clknet_0_clk:15 1.303e+01
R4 clknet_0_clk:15 clknet_0_clk:17 6.652e+00
R5 clknet_0_clk:17 clkbuf_2_1__f_clk/A 1.548e+01
R6 clknet_0_clk:15 clknet_0_clk:39 1.031e+01
R7 clknet_0_clk:39 clknet_0_clk:47 6.179e+00
R8 clknet_0_clk:47 clknet_0_clk:51 5.857e+00
R9 clknet_0_clk:51 clknet_0_clk:97 3.921e+01
R10 clknet_0_clk:97 clkbuf_2_2__f_clk/A 1.105e+01
R11 clknet_0_clk:47 clkbuf_2_0__f_clk/A 9.300e+00
R12 clknet_0_clk:13 clknet_0_clk:114 1.379e+01
R13 clknet_0_clk:114 clkbuf_2_3__f_clk/A 1.475e+01
C1 clkbuf_0_clk/X 0 1.624e-16
C2 clkbuf_2_1__f_clk/A 0 1.239e-16
C3 clkbuf_2_2__f_clk/A 0 1.791e-16
C4 clkbuf_2_3__f_clk/A 0 1.034e-16
C5 clknet_0_clk:114 0 9.050e-16
C6 clknet_0_clk:13 0 1.632e-15
C7 clknet_0_clk:15 0 3.107e-15
C8 clknet_0_clk:17 0 5.432e-16
C9 clknet_0_clk:39 0 1.767e-15
C10 clknet_0_clk:47 0 1.917e-16
C11 clknet_0_clk:51 0 2.106e-15
C12 clknet_0_clk:6 0 4.842e-16
C13 clknet_0_clk:97 0 2.490e-15
.ends

.subckt stage3 clkbuf_2_0__f_clk/A clkbuf_2_0__f_clk/X _322_/CLK
* Gate clkbuf_2_0__f_clk A -> X
xclkbuf_2_0__f_clk clkbuf_2_0__f_clk/A clkbuf_2_0__f_clk/VGND clkbuf_2_0__f_clk/VNB clkbuf_2_0__f_clk/VPB clkbuf_2_0__f_clk/VPWR clkbuf_2_0__f_clk/X sky130_fd_sc_hd__clkbuf_16
v1 clkbuf_2_0__f_clk/VGND 0 0.000
v2 clkbuf_2_0__f_clk/VNB 0 0.000
v3 clkbuf_2_0__f_clk/VPB 0 1.800
v4 clkbuf_2_0__f_clk/VPWR 0 1.800

* Load pins
x_316_ _316_/CLK _316_/D _316_/VGND _316_/VNB _316_/VPB _316_/VPWR _316_/Q sky130_fd_sc_hd__dfxtp_1
v5 _316_/D 0 0.000
v6 _316_/VGND 0 0.000
v7 _316_/VNB 0 0.000
v8 _316_/VPB 0 1.800
v9 _316_/VPWR 0 1.800

x_318_ _318_/CLK _318_/D _318_/VGND _318_/VNB _318_/VPB _318_/VPWR _318_/Q sky130_fd_sc_hd__dfxtp_1
v10 _318_/D 0 0.000
v11 _318_/VGND 0 0.000
v12 _318_/VNB 0 0.000
v13 _318_/VPB 0 1.800
v14 _318_/VPWR 0 1.800

x_320_ _320_/CLK _320_/D _320_/VGND _320_/VNB _320_/VPB _320_/VPWR _320_/Q sky130_fd_sc_hd__dfxtp_1
v15 _320_/D 0 0.000
v16 _320_/VGND 0 0.000
v17 _320_/VNB 0 0.000
v18 _320_/VPB 0 1.800
v19 _320_/VPWR 0 1.800

x_321_ _321_/CLK _321_/D _321_/VGND _321_/VNB _321_/VPB _321_/VPWR _321_/Q sky130_fd_sc_hd__dfxtp_1
v20 _321_/D 0 0.000
v21 _321_/VGND 0 0.000
v22 _321_/VNB 0 0.000
v23 _321_/VPB 0 1.800
v24 _321_/VPWR 0 1.800

x_323_ _323_/CLK _323_/D _323_/VGND _323_/VNB _323_/VPB _323_/VPWR _323_/Q sky130_fd_sc_hd__dfxtp_1
v25 _323_/D 0 0.000
v26 _323_/VGND 0 0.000
v27 _323_/VNB 0 0.000
v28 _323_/VPB 0 1.800
v29 _323_/VPWR 0 1.800

x_324_ _324_/CLK _324_/D _324_/VGND _324_/VNB _324_/VPB _324_/VPWR _324_/Q sky130_fd_sc_hd__dfxtp_1
v30 _324_/D 0 0.000
v31 _324_/VGND 0 0.000
v32 _324_/VNB 0 0.000
v33 _324_/VPB 0 1.800
v34 _324_/VPWR 0 1.800

x_333_ _333_/CLK _333_/D _333_/VGND _333_/VNB _333_/VPB _333_/VPWR _333_/Q sky130_fd_sc_hd__dfxtp_1
v35 _333_/D 0 0.000
v36 _333_/VGND 0 0.000
v37 _333_/VNB 0 0.000
v38 _333_/VPB 0 1.800
v39 _333_/VPWR 0 1.800

* Net clknet_2_0__leaf_clk
R1 clkbuf_2_0__f_clk/X clknet_2_0__leaf_clk:10 1.912e+01
R2 clknet_2_0__leaf_clk:10 clknet_2_0__leaf_clk:16 1.573e+01
R3 clknet_2_0__leaf_clk:16 clknet_2_0__leaf_clk:20 1.404e+01
R4 clknet_2_0__leaf_clk:20 clknet_2_0__leaf_clk:26 1.043e+01
R5 clknet_2_0__leaf_clk:26 _320_/CLK 9.300e+00
R6 clknet_2_0__leaf_clk:26 clknet_2_0__leaf_clk:35 8.250e+00
R7 clknet_2_0__leaf_clk:35 _318_/CLK 2.366e+01
R8 clknet_2_0__leaf_clk:35 clknet_2_0__leaf_clk:52 7.839e+00
R9 clknet_2_0__leaf_clk:52 _316_/CLK 9.300e+00
R10 clknet_2_0__leaf_clk:52 _322_/CLK 2.894e+01
R11 clknet_2_0__leaf_clk:20 _321_/CLK 1.516e+01
R12 clknet_2_0__leaf_clk:16 _323_/CLK 9.300e+00
R13 clknet_2_0__leaf_clk:10 clknet_2_0__leaf_clk:88 7.411e+00
R14 clknet_2_0__leaf_clk:88 _324_/CLK 1.380e+01
R15 clknet_2_0__leaf_clk:88 _333_/CLK 2.082e+01
C1 _318_/CLK 0 5.772e-16
C2 _321_/CLK 0 8.615e-17
C3 _322_/CLK 0 1.265e-15
C4 _333_/CLK 0 7.493e-16
C5 clkbuf_2_0__f_clk/X 0 2.701e-16
C6 clknet_2_0__leaf_clk:10 0 1.453e-15
C7 clknet_2_0__leaf_clk:16 0 2.053e-15
C8 clknet_2_0__leaf_clk:20 0 9.432e-16
C9 clknet_2_0__leaf_clk:26 0 6.795e-16
C10 clknet_2_0__leaf_clk:35 0 1.721e-15
C11 clknet_2_0__leaf_clk:52 0 1.069e-15
C12 clknet_2_0__leaf_clk:88 0 1.220e-15
.ends

.subckt stage4 _322_/CLK _322_/Q _156_/D
* Gate _322_ CLK -> Q
x_322_ _322_/CLK _322_/D _322_/VGND _322_/VNB _322_/VPB _322_/VPWR _322_/Q sky130_fd_sc_hd__dfxtp_1
v1 _322_/D 0 pwl(
+0.000000e+00 1.800000e+00
+1.100000e-09 1.800000e+00
+1.152310e-09 0.000000e+00
+)
v2 _322_/VGND 0 0.000
v3 _322_/VNB 0 0.000
v4 _322_/VPB 0 1.800
v5 _322_/VPWR 0 1.800

* Load pins
x_204_ _204_/A _204_/B _204_/VGND _204_/VNB _204_/VPB _204_/VPWR _204_/Y sky130_fd_sc_hd__xnor2_1
v6 _204_/B 0 0.000
v7 _204_/VGND 0 0.000
v8 _204_/VNB 0 0.000
v9 _204_/VPB 0 1.800
v10 _204_/VPWR 0 1.800

x_252_ _252_/A _252_/B _252_/C _252_/VGND _252_/VNB _252_/VPB _252_/VPWR _252_/Y sky130_fd_sc_hd__nand3_1
v11 _252_/A 0 0.000
v12 _252_/C 0 0.000
v13 _252_/VGND 0 0.000
v14 _252_/VNB 0 0.000
v15 _252_/VPB 0 1.800
v16 _252_/VPWR 0 1.800

x_272_ _272_/A _272_/B _272_/C _272_/D _272_/VGND _272_/VNB _272_/VPB _272_/VPWR _272_/X sky130_fd_sc_hd__or4_1
v17 _272_/A 0 0.000
v18 _272_/B 0 0.000
v19 _272_/D 0 0.000
v20 _272_/VGND 0 0.000
v21 _272_/VNB 0 0.000
v22 _272_/VPB 0 1.800
v23 _272_/VPWR 0 1.800

x_279_ _279_/A _279_/B _279_/VGND _279_/VNB _279_/VPB _279_/VPWR _279_/Y sky130_fd_sc_hd__nand2_1
v24 _279_/B 0 0.000
v25 _279_/VGND 0 0.000
v26 _279_/VNB 0 0.000
v27 _279_/VPB 0 1.800
v28 _279_/VPWR 0 1.800

x_304_ _304_/A1 _304_/A2 _304_/B1 _304_/C1 _304_/VGND _304_/VNB _304_/VPB _304_/VPWR _304_/Y sky130_fd_sc_hd__a211oi_1
v29 _304_/A2 0 0.000
v30 _304_/B1 0 0.000
v31 _304_/C1 0 0.000
v32 _304_/VGND 0 0.000
v33 _304_/VNB 0 0.000
v34 _304_/VPB 0 1.800
v35 _304_/VPWR 0 1.800

* Net cnt\__lb6\__rb
R1 _322_/Q cnt\__lb6\__rb:4 9.300e+00
R2 cnt\__lb6\__rb:4 cnt\__lb6\__rb:10 1.223e+01
R3 cnt\__lb6\__rb:10 cnt\__lb6\__rb:16 1.675e+01
R4 cnt\__lb6\__rb:16 _156_/D 2.232e+01
R5 cnt\__lb6\__rb:16 _304_/A1 9.300e+00
R6 cnt\__lb6\__rb:10 cnt\__lb6\__rb:36 1.036e+00
R7 cnt\__lb6\__rb:36 _204_/A 1.380e+01
R8 cnt\__lb6\__rb:36 cnt\__lb6\__rb:47 1.130e+01
R9 cnt\__lb6\__rb:47 _279_/A 2.526e+01
R10 cnt\__lb6\__rb:47 _252_/B 9.836e+00
R11 cnt\__lb6\__rb:4 _272_/C 2.389e+01
C1 _156_/D 0 3.522e-16
C2 _252_/B 0 4.995e-17
C3 _272_/C 0 6.282e-16
C4 _279_/A 0 8.347e-16
C5 cnt\__lb6\__rb:10 0 1.772e-15
C6 cnt\__lb6\__rb:16 0 1.314e-15
C7 cnt\__lb6\__rb:36 0 4.434e-16
C8 cnt\__lb6\__rb:4 0 1.052e-15
C9 cnt\__lb6\__rb:47 0 1.322e-15
.ends

.subckt stage5 _156_/D _156_/Y _157_/A2
* Gate _156_ D -> Y
x_156_ _156_/A_N _156_/B _156_/C _156_/D _156_/VGND _156_/VNB _156_/VPB _156_/VPWR _156_/Y sky130_fd_sc_hd__nand4b_1
v1 _156_/A_N 0 0.000
v2 _156_/B 0 1.800
v3 _156_/C 0 1.800
v4 _156_/VGND 0 0.000
v5 _156_/VNB 0 0.000
v6 _156_/VPB 0 1.800
v7 _156_/VPWR 0 1.800

* Load pins
* Net _089_
R1 _156_/Y _157_/A2 3.322e+01
C1 _156_/Y 0 2.701e-16
C2 _157_/A2 0 4.454e-16
.ends

.subckt stage6 _157_/A2 _157_/Y _323_/D
* Gate _157_ A2 -> Y
x_157_ _157_/A1 _157_/A2 _157_/B1 _157_/VGND _157_/VNB _157_/VPB _157_/VPWR _157_/Y sky130_fd_sc_hd__a21oi_1
v1 _157_/A1 0 1.800
v2 _157_/B1 0 0.000
v3 _157_/VGND 0 0.000
v4 _157_/VNB 0 0.000
v5 _157_/VPB 0 1.800
v6 _157_/VPWR 0 1.800

* Load pins
* Net _015_
R1 _157_/Y _323_/D 3.402e+01
C1 _157_/Y 0 2.934e-16
C2 _323_/D 0 8.220e-16
.ends

.control
set filetype=ascii
run
wrdata /work/spice/p4.wave v(clk) v(clkbuf_0_clk/X) v(clkbuf_2_0__f_clk/X) v(_322_/CLK) v(_322_/Q) v(_156_/Y) v(_157_/Y) v(_323_/D)
.endc
.end
