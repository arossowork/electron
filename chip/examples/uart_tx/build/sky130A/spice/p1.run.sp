* Path from _333_/Q v to busy v
.include "/work/spice/models.sp"
.include "p1.real.subckt"
.tran 1.385e-11 6.927e-09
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
+7.031320e-09 1.800000e+00
+)

*****************
* Stage instances
*****************

xstage1 clk clkbuf_0_clk/A stage1
xstage2 clkbuf_0_clk/A clkbuf_0_clk/X clkbuf_2_0__f_clk/A stage2
xstage3 clkbuf_2_0__f_clk/A clkbuf_2_0__f_clk/X _333_/CLK stage3
xstage4 _333_/CLK _333_/Q _152_/A stage4
xstage5 _152_/A _152_/X _257_/B stage5
xstage6 _257_/B _257_/Y max_cap15/A stage6
xstage7 max_cap15/A max_cap15/X _284_/A stage7
xstage8 _284_/A _284_/Y output11/A stage8
xstage9 output11/A output11/X busy stage9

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

.subckt stage3 clkbuf_2_0__f_clk/A clkbuf_2_0__f_clk/X _333_/CLK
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

x_322_ _322_/CLK _322_/D _322_/VGND _322_/VNB _322_/VPB _322_/VPWR _322_/Q sky130_fd_sc_hd__dfxtp_1
v25 _322_/D 0 0.000
v26 _322_/VGND 0 0.000
v27 _322_/VNB 0 0.000
v28 _322_/VPB 0 1.800
v29 _322_/VPWR 0 1.800

x_323_ _323_/CLK _323_/D _323_/VGND _323_/VNB _323_/VPB _323_/VPWR _323_/Q sky130_fd_sc_hd__dfxtp_1
v30 _323_/D 0 0.000
v31 _323_/VGND 0 0.000
v32 _323_/VNB 0 0.000
v33 _323_/VPB 0 1.800
v34 _323_/VPWR 0 1.800

x_324_ _324_/CLK _324_/D _324_/VGND _324_/VNB _324_/VPB _324_/VPWR _324_/Q sky130_fd_sc_hd__dfxtp_1
v35 _324_/D 0 0.000
v36 _324_/VGND 0 0.000
v37 _324_/VNB 0 0.000
v38 _324_/VPB 0 1.800
v39 _324_/VPWR 0 1.800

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

.subckt stage4 _333_/CLK _333_/Q _152_/A
* Gate _333_ CLK -> Q
x_333_ _333_/CLK _333_/D _333_/VGND _333_/VNB _333_/VPB _333_/VPWR _333_/Q sky130_fd_sc_hd__dfxtp_1
v1 _333_/D 0 pwl(
+0.000000e+00 1.800000e+00
+1.100000e-09 1.800000e+00
+1.152310e-09 0.000000e+00
+)
v2 _333_/VGND 0 0.000
v3 _333_/VNB 0 0.000
v4 _333_/VPB 0 1.800
v5 _333_/VPWR 0 1.800

* Load pins
x_251_ _251_/A1 _251_/A2 _251_/B1 _251_/VGND _251_/VNB _251_/VPB _251_/VPWR _251_/Y sky130_fd_sc_hd__o21ai_0
v6 _251_/A1 0 0.000
v7 _251_/B1 0 0.000
v8 _251_/VGND 0 0.000
v9 _251_/VNB 0 0.000
v10 _251_/VPB 0 1.800
v11 _251_/VPWR 0 1.800

* Net state\__lb1\__rb
R1 _333_/Q state\__lb1\__rb:6 1.380e+01
R2 state\__lb1\__rb:6 _251_/A2 1.734e+01
R3 state\__lb1\__rb:6 _152_/A 1.832e+01
C1 _152_/A 0 4.882e-16
C2 _251_/A2 0 2.711e-16
C3 state\__lb1\__rb:6 0 3.954e-16
.ends

.subckt stage5 _152_/A _152_/X _257_/B
* Gate _152_ A -> X
x_152_ _152_/A _152_/VGND _152_/VNB _152_/VPB _152_/VPWR _152_/X sky130_fd_sc_hd__buf_1
v1 _152_/VGND 0 0.000
v2 _152_/VNB 0 0.000
v3 _152_/VPB 0 1.800
v4 _152_/VPWR 0 1.800

* Load pins
x_154_ _154_/A1 _154_/A2 _154_/B1 _154_/VGND _154_/VNB _154_/VPB _154_/VPWR _154_/X sky130_fd_sc_hd__a21o_4
v5 _154_/A2 0 0.000
v6 _154_/B1 0 0.000
v7 _154_/VGND 0 0.000
v8 _154_/VNB 0 0.000
v9 _154_/VPB 0 1.800
v10 _154_/VPWR 0 1.800

x_176_ _176_/A_N _176_/B _176_/VGND _176_/VNB _176_/VPB _176_/VPWR _176_/Y sky130_fd_sc_hd__nand2b_1
v11 _176_/A_N 0 0.000
v12 _176_/VGND 0 0.000
v13 _176_/VNB 0 0.000
v14 _176_/VPB 0 1.800
v15 _176_/VPWR 0 1.800

x_215_ _215_/A _215_/VGND _215_/VNB _215_/VPB _215_/VPWR _215_/Y sky130_fd_sc_hd__inv_1
v16 _215_/VGND 0 0.000
v17 _215_/VNB 0 0.000
v18 _215_/VPB 0 1.800
v19 _215_/VPWR 0 1.800

x_217_ _217_/A1 _217_/A2 _217_/A3 _217_/A4 _217_/B1 _217_/VGND _217_/VNB _217_/VPB _217_/VPWR _217_/Y sky130_fd_sc_hd__a41oi_2
v20 _217_/A1 0 0.000
v21 _217_/A2 0 0.000
v22 _217_/A4 0 0.000
v23 _217_/B1 0 0.000
v24 _217_/VGND 0 0.000
v25 _217_/VNB 0 0.000
v26 _217_/VPB 0 1.800
v27 _217_/VPWR 0 1.800

x_218_ _218_/A _218_/B _218_/VGND _218_/VNB _218_/VPB _218_/VPWR _218_/Y sky130_fd_sc_hd__nand2_1
v28 _218_/B 0 0.000
v29 _218_/VGND 0 0.000
v30 _218_/VNB 0 0.000
v31 _218_/VPB 0 1.800
v32 _218_/VPWR 0 1.800

x_219_ _219_/A1 _219_/A2 _219_/B1 _219_/C1 _219_/VGND _219_/VNB _219_/VPB _219_/VPWR _219_/Y sky130_fd_sc_hd__o211ai_1
v33 _219_/A2 0 0.000
v34 _219_/B1 0 0.000
v35 _219_/C1 0 0.000
v36 _219_/VGND 0 0.000
v37 _219_/VNB 0 0.000
v38 _219_/VPB 0 1.800
v39 _219_/VPWR 0 1.800

x_232_ _232_/A _232_/B _232_/VGND _232_/VNB _232_/VPB _232_/VPWR _232_/Y sky130_fd_sc_hd__nand2_1
v40 _232_/A 0 0.000
v41 _232_/VGND 0 0.000
v42 _232_/VNB 0 0.000
v43 _232_/VPB 0 1.800
v44 _232_/VPWR 0 1.800

x_243_ _243_/A _243_/B_N _243_/VGND _243_/VNB _243_/VPB _243_/VPWR _243_/Y sky130_fd_sc_hd__nor2b_1
v45 _243_/B_N 0 0.000
v46 _243_/VGND 0 0.000
v47 _243_/VNB 0 0.000
v48 _243_/VPB 0 1.800
v49 _243_/VPWR 0 1.800

x_294_ _294_/A _294_/B_N _294_/VGND _294_/VNB _294_/VPB _294_/VPWR _294_/Y sky130_fd_sc_hd__nor2b_1
v50 _294_/B_N 0 0.000
v51 _294_/VGND 0 0.000
v52 _294_/VNB 0 0.000
v53 _294_/VPB 0 1.800
v54 _294_/VPWR 0 1.800

* Net _125_
R1 _152_/X _125_:8 1.639e+01
R2 _125_:8 _125_:10 1.036e+00
R3 _125_:10 _257_/B 1.659e+01
R4 _125_:10 _218_/A 1.380e+01
R5 _125_:8 _125_:30 2.250e+00
R6 _125_:30 _125_:32 4.500e+00
R7 _125_:32 _176_/B 1.080e+01
R8 _125_:32 _125_:45 1.768e+00
R9 _125_:45 _294_/A 9.729e+00
R10 _125_:45 _125_:54 6.286e+00
R11 _125_:54 _215_/A 1.001e+01
R12 _125_:54 _125_:71 9.982e+00
R13 _125_:71 _232_/B 1.380e+01
R14 _125_:71 _125_:80 7.321e-01
R15 _125_:80 _243_/A 1.671e+01
R16 _125_:80 _125_:95 6.143e+00
R17 _125_:95 _154_/A1 1.837e+01
R18 _125_:95 _217_/A3 1.098e+01
R19 _125_:30 _219_/A1 1.575e+01
C1 _125_:10 0 2.100e-16
C2 _125_:30 0 3.285e-16
C3 _125_:32 0 1.811e-16
C4 _125_:45 0 5.215e-16
C5 _125_:54 0 1.124e-15
C6 _125_:71 0 5.477e-16
C7 _125_:8 0 5.069e-16
C8 _125_:80 0 3.397e-16
C9 _125_:95 0 4.113e-16
C10 _152_/X 0 2.013e-16
C11 _154_/A1 0 1.662e-15
C12 _176_/B 0 1.392e-16
C13 _215_/A 0 3.191e-17
C14 _217_/A3 0 2.318e-16
C15 _219_/A1 0 2.509e-16
C16 _243_/A 0 2.685e-16
C17 _257_/B 0 4.263e-16
C18 _294_/A 0 1.818e-17
.ends

.subckt stage6 _257_/B _257_/Y max_cap15/A
* Gate _257_ B -> Y
x_257_ _257_/A _257_/B _257_/VGND _257_/VNB _257_/VPB _257_/VPWR _257_/Y sky130_fd_sc_hd__nor2_1
v1 _257_/A 0 0.000
v2 _257_/VGND 0 0.000
v3 _257_/VNB 0 0.000
v4 _257_/VPB 0 1.800
v5 _257_/VPWR 0 1.800

* Load pins
x_210_ _210_/A _210_/B _210_/C _210_/VGND _210_/VNB _210_/VPB _210_/VPWR _210_/Y sky130_fd_sc_hd__nand3_1
v6 _210_/A 0 0.000
v7 _210_/B 0 0.000
v8 _210_/VGND 0 0.000
v9 _210_/VNB 0 0.000
v10 _210_/VPB 0 1.800
v11 _210_/VPWR 0 1.800

x_258_ _258_/A _258_/B _258_/VGND _258_/VNB _258_/VPB _258_/VPWR _258_/Y sky130_fd_sc_hd__nand2_1
v12 _258_/A 0 0.000
v13 _258_/VGND 0 0.000
v14 _258_/VNB 0 0.000
v15 _258_/VPB 0 1.800
v16 _258_/VPWR 0 1.800

x_281_ _281_/A _281_/B _281_/VGND _281_/VNB _281_/VPB _281_/VPWR _281_/Y sky130_fd_sc_hd__nor2_1
v17 _281_/A 0 0.000
v18 _281_/VGND 0 0.000
v19 _281_/VNB 0 0.000
v20 _281_/VPB 0 1.800
v21 _281_/VPWR 0 1.800

x_286_ _286_/A _286_/B _286_/C _286_/VGND _286_/VNB _286_/VPB _286_/VPWR _286_/Y sky130_fd_sc_hd__nor3_1
v22 _286_/A 0 0.000
v23 _286_/C 0 0.000
v24 _286_/VGND 0 0.000
v25 _286_/VNB 0 0.000
v26 _286_/VPB 0 1.800
v27 _286_/VPWR 0 1.800

x_304_ _304_/A1 _304_/A2 _304_/B1 _304_/C1 _304_/VGND _304_/VNB _304_/VPB _304_/VPWR _304_/Y sky130_fd_sc_hd__a211oi_1
v28 _304_/A1 0 0.000
v29 _304_/A2 0 0.000
v30 _304_/C1 0 0.000
v31 _304_/VGND 0 0.000
v32 _304_/VNB 0 0.000
v33 _304_/VPB 0 1.800
v34 _304_/VPWR 0 1.800

* Net _054_
R1 _257_/Y _054_:8 1.757e+01
R2 _054_:8 _258_/B 1.726e+01
R3 _054_:8 _054_:23 1.245e+01
R4 _054_:23 _054_:31 1.702e+01
R5 _054_:31 _054_:41 1.272e+01
R6 _054_:41 _054_:43 5.804e-01
R7 _054_:43 _304_/B1 2.091e+01
R8 _054_:43 _281_/B 1.380e+01
R9 _054_:41 _210_/C 2.406e+01
R10 _054_:31 _286_/B 9.300e+00
R11 _054_:23 max_cap15/A 9.300e+00
C1 _054_:23 0 1.336e-15
C2 _054_:31 0 1.747e-15
C3 _054_:41 0 9.235e-16
C4 _054_:43 0 2.721e-16
C5 _054_:8 0 1.347e-15
C6 _210_/C 0 1.541e-15
C7 _257_/Y 0 7.912e-17
C8 _258_/B 0 6.154e-16
C9 _304_/B1 0 1.078e-15
.ends

.subckt stage7 max_cap15/A max_cap15/X _284_/A
* Gate max_cap15 A -> X
xmax_cap15 max_cap15/A max_cap15/VGND max_cap15/VNB max_cap15/VPB max_cap15/VPWR max_cap15/X sky130_fd_sc_hd__clkbuf_2
v1 max_cap15/VGND 0 0.000
v2 max_cap15/VNB 0 0.000
v3 max_cap15/VPB 0 1.800
v4 max_cap15/VPWR 0 1.800

* Load pins
x_166_ _166_/A1 _166_/A2 _166_/A3 _166_/B1 _166_/B2 _166_/VGND _166_/VNB _166_/VPB _166_/VPWR _166_/Y sky130_fd_sc_hd__a32oi_1
v5 _166_/A1 0 0.000
v6 _166_/A2 0 0.000
v7 _166_/B1 0 0.000
v8 _166_/B2 0 0.000
v9 _166_/VGND 0 0.000
v10 _166_/VNB 0 0.000
v11 _166_/VPB 0 1.800
v12 _166_/VPWR 0 1.800

x_189_ _189_/A _189_/B _189_/C _189_/VGND _189_/VNB _189_/VPB _189_/VPWR _189_/Y sky130_fd_sc_hd__nand3_1
v13 _189_/A 0 0.000
v14 _189_/B 0 0.000
v15 _189_/VGND 0 0.000
v16 _189_/VNB 0 0.000
v17 _189_/VPB 0 1.800
v18 _189_/VPWR 0 1.800

x_197_ _197_/A1 _197_/A2 _197_/A3 _197_/B1 _197_/B2 _197_/VGND _197_/VNB _197_/VPB _197_/VPWR _197_/Y sky130_fd_sc_hd__a32oi_1
v19 _197_/A1 0 0.000
v20 _197_/A2 0 0.000
v21 _197_/B1 0 0.000
v22 _197_/B2 0 0.000
v23 _197_/VGND 0 0.000
v24 _197_/VNB 0 0.000
v25 _197_/VPB 0 1.800
v26 _197_/VPWR 0 1.800

x_203_ _203_/A _203_/B _203_/C _203_/VGND _203_/VNB _203_/VPB _203_/VPWR _203_/Y sky130_fd_sc_hd__nor3_1
v27 _203_/A 0 0.000
v28 _203_/B 0 0.000
v29 _203_/VGND 0 0.000
v30 _203_/VNB 0 0.000
v31 _203_/VPB 0 1.800
v32 _203_/VPWR 0 1.800

* Net net15
R1 max_cap15/X net15:26 4.121e+01
R2 net15:26 net15:40 2.057e+01
R3 net15:40 net15:44 2.607e+00
R4 net15:44 net15:56 1.055e+01
R5 net15:56 _197_/A3 1.528e+01
R6 net15:56 _166_/A3 2.014e+01
R7 net15:44 _189_/C 9.300e+00
R8 net15:40 _284_/A 1.025e+01
R9 net15:26 _203_/C 9.300e+00
C1 _166_/A3 0 6.727e-16
C2 _197_/A3 0 1.687e-16
C3 _284_/A 0 7.676e-17
C4 max_cap15/X 0 7.571e-16
C5 net15:26 0 2.325e-15
C6 net15:40 0 1.074e-15
C7 net15:44 0 6.407e-16
C8 net15:56 0 1.167e-15
.ends

.subckt stage8 _284_/A _284_/Y output11/A
* Gate _284_ A -> Y
x_284_ _284_/A _284_/VGND _284_/VNB _284_/VPB _284_/VPWR _284_/Y sky130_fd_sc_hd__inv_2
v1 _284_/VGND 0 0.000
v2 _284_/VNB 0 0.000
v3 _284_/VPB 0 1.800
v4 _284_/VPWR 0 1.800

* Load pins
x_181_ _181_/A _181_/B _181_/VGND _181_/VNB _181_/VPB _181_/VPWR _181_/Y sky130_fd_sc_hd__nor2_1
v5 _181_/A 0 0.000
v6 _181_/VGND 0 0.000
v7 _181_/VNB 0 0.000
v8 _181_/VPB 0 1.800
v9 _181_/VPWR 0 1.800

x_182_ _182_/A _182_/B _182_/VGND _182_/VNB _182_/VPB _182_/VPWR _182_/Y sky130_fd_sc_hd__nand2_1
v10 _182_/A 0 0.000
v11 _182_/VGND 0 0.000
v12 _182_/VNB 0 0.000
v13 _182_/VPB 0 1.800
v14 _182_/VPWR 0 1.800

x_192_ _192_/A _192_/B _192_/VGND _192_/VNB _192_/VPB _192_/VPWR _192_/Y sky130_fd_sc_hd__nand2_1
v15 _192_/B 0 0.000
v16 _192_/VGND 0 0.000
v17 _192_/VNB 0 0.000
v18 _192_/VPB 0 1.800
v19 _192_/VPWR 0 1.800

x_200_ _200_/A _200_/B _200_/C _200_/D _200_/VGND _200_/VNB _200_/VPB _200_/VPWR _200_/Y sky130_fd_sc_hd__nand4_1
v20 _200_/A 0 0.000
v21 _200_/B 0 0.000
v22 _200_/C 0 0.000
v23 _200_/VGND 0 0.000
v24 _200_/VNB 0 0.000
v25 _200_/VPB 0 1.800
v26 _200_/VPWR 0 1.800

x_285_ _285_/A _285_/B _285_/VGND _285_/VNB _285_/VPB _285_/VPWR _285_/Y sky130_fd_sc_hd__nor2_1
v27 _285_/A 0 0.000
v28 _285_/VGND 0 0.000
v29 _285_/VNB 0 0.000
v30 _285_/VPB 0 1.800
v31 _285_/VPWR 0 1.800

* Net net11
R1 _284_/Y net11:10 2.055e+01
R2 net11:10 net11:12 5.357e-01
R3 net11:12 _285_/B 1.230e+01
R4 net11:12 _192_/A 9.300e+00
R5 net11:10 net11:28 5.893e+00
R6 net11:28 net11:36 7.714e+00
R7 net11:36 net11:38 2.554e+00
R8 net11:38 output11/A 1.976e+01
R9 net11:38 _182_/B 1.641e+01
R10 net11:36 _181_/B 1.434e+01
R11 net11:28 _200_/D 1.305e+01
C1 _181_/B 0 9.818e-17
C2 _182_/B 0 3.066e-16
C3 _200_/D 0 4.003e-16
C4 _284_/Y 0 1.196e-16
C5 _285_/B 0 2.295e-16
C6 net11:10 0 5.529e-16
C7 net11:12 0 2.116e-16
C8 net11:28 0 1.117e-15
C9 net11:36 0 3.798e-16
C10 net11:38 0 7.397e-16
C11 output11/A 0 3.527e-16
.ends

.subckt stage9 output11/A output11/X busy
* Gate output11 A -> X
xoutput11 output11/A output11/VGND output11/VNB output11/VPB output11/VPWR output11/X sky130_fd_sc_hd__buf_2
v1 output11/VGND 0 0.000
v2 output11/VNB 0 0.000
v3 output11/VPB 0 1.800
v4 output11/VPWR 0 1.800

* Load pins
* Net busy
R1 output11/X busy 2.510e+01
C1 busy 0 5.900e-16
C2 output11/X 0 5.891e-16
.ends

.control
set filetype=ascii
run
wrdata /work/spice/p1.wave v(clk) v(clkbuf_0_clk/X) v(clkbuf_2_0__f_clk/X) v(_333_/CLK) v(_333_/Q) v(_152_/X) v(_257_/Y) v(max_cap15/X) v(_284_/Y) v(output11/X) v(busy)
.endc
.end
