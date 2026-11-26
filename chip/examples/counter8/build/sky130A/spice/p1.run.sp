* Path from _54_/Q ^ to count__lb0__rb ^
.include "/work/spice/models.sp"
.include "p1.real.subckt"
.tran 8.928e-12 4.464e-09
.temp 25


**************
* Input source
**************

v1 clk 0 pwl(
+0.000000e+00 0.000000e+00
+3.000000e-10 0.000000e+00
+3.346800e-10 1.800000e+00
+8.000000e-10 1.800000e+00
+8.346800e-10 0.000000e+00
+1.500000e-09 0.000000e+00
+1.534680e-09 1.800000e+00
+4.533360e-09 1.800000e+00
+)

*****************
* Stage instances
*****************

xstage1 clk clkbuf_0_clk/A stage1
xstage2 clkbuf_0_clk/A clkbuf_0_clk/X clkbuf_1_1__f_clk/A stage2
xstage3 clkbuf_1_1__f_clk/A clkbuf_1_1__f_clk/X _54_/CLK stage3
xstage4 _54_/CLK _54_/Q output3/A stage4
xstage5 output3/A output3/X count__lb0__rb stage5

***************
* Stage subckts
***************

.subckt stage1 clk clkbuf_0_clk/A
* Net clk
R1 clk clk:14 1.205e+01
R2 clk:14 clkbuf_0_clk/A 1.086e+01
C1 clk 0 7.580e-16
C2 clk:14 0 1.311e-15
C3 clkbuf_0_clk/A 0 1.310e-16
.ends

.subckt stage2 clkbuf_0_clk/A clkbuf_0_clk/X clkbuf_1_1__f_clk/A
* Gate clkbuf_0_clk A -> X
xclkbuf_0_clk clkbuf_0_clk/A clkbuf_0_clk/VGND clkbuf_0_clk/VNB clkbuf_0_clk/VPB clkbuf_0_clk/VPWR clkbuf_0_clk/X sky130_fd_sc_hd__clkbuf_16
v1 clkbuf_0_clk/VGND 0 0.000
v2 clkbuf_0_clk/VNB 0 0.000
v3 clkbuf_0_clk/VPB 0 1.800
v4 clkbuf_0_clk/VPWR 0 1.800

* Load pins
xclkbuf_1_0__f_clk clkbuf_1_0__f_clk/A clkbuf_1_0__f_clk/VGND clkbuf_1_0__f_clk/VNB clkbuf_1_0__f_clk/VPB clkbuf_1_0__f_clk/VPWR clkbuf_1_0__f_clk/X sky130_fd_sc_hd__clkbuf_16
v5 clkbuf_1_0__f_clk/VGND 0 0.000
v6 clkbuf_1_0__f_clk/VNB 0 0.000
v7 clkbuf_1_0__f_clk/VPB 0 1.800
v8 clkbuf_1_0__f_clk/VPWR 0 1.800

* Net clknet_0_clk
R1 clkbuf_0_clk/X clknet_0_clk:6 1.194e+01
R2 clknet_0_clk:6 clknet_0_clk:11 2.951e+00
R3 clknet_0_clk:11 clknet_0_clk:29 2.211e+01
R4 clknet_0_clk:29 clkbuf_1_1__f_clk/A 1.146e+01
R5 clknet_0_clk:11 clknet_0_clk:53 1.880e+01
R6 clknet_0_clk:53 clkbuf_1_0__f_clk/A 1.380e+01
C1 clkbuf_0_clk/X 0 1.509e-16
C2 clkbuf_1_1__f_clk/A 0 1.612e-16
C3 clknet_0_clk:11 0 1.635e-15
C4 clknet_0_clk:29 0 1.130e-15
C5 clknet_0_clk:53 0 1.402e-15
C6 clknet_0_clk:6 0 4.576e-16
.ends

.subckt stage3 clkbuf_1_1__f_clk/A clkbuf_1_1__f_clk/X _54_/CLK
* Gate clkbuf_1_1__f_clk A -> X
xclkbuf_1_1__f_clk clkbuf_1_1__f_clk/A clkbuf_1_1__f_clk/VGND clkbuf_1_1__f_clk/VNB clkbuf_1_1__f_clk/VPB clkbuf_1_1__f_clk/VPWR clkbuf_1_1__f_clk/X sky130_fd_sc_hd__clkbuf_16
v1 clkbuf_1_1__f_clk/VGND 0 0.000
v2 clkbuf_1_1__f_clk/VNB 0 0.000
v3 clkbuf_1_1__f_clk/VPB 0 1.800
v4 clkbuf_1_1__f_clk/VPWR 0 1.800

* Load pins
x_55_ _55_/CLK _55_/D _55_/VGND _55_/VNB _55_/VPB _55_/VPWR _55_/Q sky130_fd_sc_hd__dfxtp_1
v5 _55_/D 0 0.000
v6 _55_/VGND 0 0.000
v7 _55_/VNB 0 0.000
v8 _55_/VPB 0 1.800
v9 _55_/VPWR 0 1.800

x_56_ _56_/CLK _56_/D _56_/VGND _56_/VNB _56_/VPB _56_/VPWR _56_/Q sky130_fd_sc_hd__dfxtp_1
v10 _56_/D 0 0.000
v11 _56_/VGND 0 0.000
v12 _56_/VNB 0 0.000
v13 _56_/VPB 0 1.800
v14 _56_/VPWR 0 1.800

x_61_ _61_/CLK _61_/D _61_/VGND _61_/VNB _61_/VPB _61_/VPWR _61_/Q sky130_fd_sc_hd__dfxtp_1
v15 _61_/D 0 0.000
v16 _61_/VGND 0 0.000
v17 _61_/VNB 0 0.000
v18 _61_/VPB 0 1.800
v19 _61_/VPWR 0 1.800

* Net clknet_1_1__leaf_clk
R1 clkbuf_1_1__f_clk/X clknet_1_1__leaf_clk:6 1.148e+01
R2 clknet_1_1__leaf_clk:6 clknet_1_1__leaf_clk:16 1.346e+01
R3 clknet_1_1__leaf_clk:16 clknet_1_1__leaf_clk:20 1.041e+01
R4 clknet_1_1__leaf_clk:20 _56_/CLK 2.425e+01
R5 clknet_1_1__leaf_clk:20 _54_/CLK 9.300e+00
R6 clknet_1_1__leaf_clk:16 _55_/CLK 9.729e+00
R7 clknet_1_1__leaf_clk:6 _61_/CLK 2.807e+01
C1 _55_/CLK 0 2.131e-17
C2 _56_/CLK 0 4.522e-16
C3 _61_/CLK 0 8.861e-16
C4 clkbuf_1_1__f_clk/X 0 1.934e-16
C5 clknet_1_1__leaf_clk:16 0 8.904e-16
C6 clknet_1_1__leaf_clk:20 0 1.667e-15
C7 clknet_1_1__leaf_clk:6 0 9.455e-16
.ends

.subckt stage4 _54_/CLK _54_/Q output3/A
* Gate _54_ CLK -> Q
x_54_ _54_/CLK _54_/D _54_/VGND _54_/VNB _54_/VPB _54_/VPWR _54_/Q sky130_fd_sc_hd__dfxtp_1
v1 _54_/D 0 pwl(
+0.000000e+00 0.000000e+00
+1.100000e-09 0.000000e+00
+1.134680e-09 1.800000e+00
+)
v2 _54_/VGND 0 0.000
v3 _54_/VNB 0 0.000
v4 _54_/VPB 0 1.800
v5 _54_/VPWR 0 1.800

* Load pins
x_27_ _27_/A _27_/B _27_/VGND _27_/VNB _27_/VPB _27_/VPWR _27_/Y sky130_fd_sc_hd__xnor2_1
v6 _27_/B 0 0.000
v7 _27_/VGND 0 0.000
v8 _27_/VNB 0 0.000
v9 _27_/VPB 0 1.800
v10 _27_/VPWR 0 1.800

x_39_ _39_/A _39_/B _39_/C _39_/D _39_/VGND _39_/VNB _39_/VPB _39_/VPWR _39_/Y sky130_fd_sc_hd__nand4_4
v11 _39_/A 0 0.000
v12 _39_/C 0 0.000
v13 _39_/D 0 0.000
v14 _39_/VGND 0 0.000
v15 _39_/VNB 0 0.000
v16 _39_/VPB 0 1.800
v17 _39_/VPWR 0 1.800

x_44_ _44_/A _44_/B _44_/VGND _44_/VNB _44_/VPB _44_/VPWR _44_/Y sky130_fd_sc_hd__nand2_1
v18 _44_/B 0 0.000
v19 _44_/VGND 0 0.000
v20 _44_/VNB 0 0.000
v21 _44_/VPB 0 1.800
v22 _44_/VPWR 0 1.800

x_51_ _51_/A _51_/B _51_/C _51_/VGND _51_/VNB _51_/VPB _51_/VPWR _51_/Y sky130_fd_sc_hd__nand3_1
v23 _51_/A 0 0.000
v24 _51_/C 0 0.000
v25 _51_/VGND 0 0.000
v26 _51_/VNB 0 0.000
v27 _51_/VPB 0 1.800
v28 _51_/VPWR 0 1.800

* Net net3
R1 _54_/Q net3:6 9.836e+00
R2 net3:6 net3:14 1.196e+01
R3 net3:14 net3:22 1.225e+01
R4 net3:22 output3/A 2.476e+01
R5 net3:22 _27_/A 9.300e+00
R6 net3:14 _51_/B 1.516e+01
R7 net3:6 _44_/A 1.141e+01
R8 _54_/Q _39_/B 3.060e+01
C1 _39_/B 0 4.116e-16
C2 _44_/A 0 1.579e-16
C3 _51_/B 0 1.635e-16
C4 _54_/Q 0 1.928e-16
C5 net3:14 0 1.283e-15
C6 net3:22 0 1.437e-15
C7 net3:6 0 5.043e-16
C8 output3/A 0 6.466e-16
.ends

.subckt stage5 output3/A output3/X count__lb0__rb
* Gate output3 A -> X
xoutput3 output3/A output3/VGND output3/VNB output3/VPB output3/VPWR output3/X sky130_fd_sc_hd__buf_2
v1 output3/VGND 0 0.000
v2 output3/VNB 0 0.000
v3 output3/VPB 0 1.800
v4 output3/VPWR 0 1.800

* Load pins
* Net count__lb0__rb
R1 output3/X count__lb0__rb 1.865e+01
C1 count__lb0__rb 0 7.845e-16
C2 output3/X 0 2.656e-16
.ends

.control
set filetype=ascii
run
wrdata /work/spice/p1.wave v(clk) v(clkbuf_0_clk/X) v(clkbuf_1_1__f_clk/X) v(_54_/CLK) v(_54_/Q) v(output3/X) v(count__lb0__rb)
.endc
.end
