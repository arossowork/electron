* Path from _55_/Q v to _55_/D v
.include "/work/spice/models.sp"
.include "p4.real.subckt"
.tran 7.629e-12 3.815e-09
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
+3.883860e-09 1.800000e+00
+)

*****************
* Stage instances
*****************

xstage1 clk clkbuf_0_clk/A stage1
xstage2 clkbuf_0_clk/A clkbuf_0_clk/X clkbuf_1_1__f_clk/A stage2
xstage3 clkbuf_1_1__f_clk/A clkbuf_1_1__f_clk/X _55_/CLK stage3
xstage4 _55_/CLK _55_/Q _45_/A stage4
xstage5 _45_/A _45_/X _46_/B stage5
xstage6 _46_/B _46_/Y _55_/D stage6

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

.subckt stage3 clkbuf_1_1__f_clk/A clkbuf_1_1__f_clk/X _55_/CLK
* Gate clkbuf_1_1__f_clk A -> X
xclkbuf_1_1__f_clk clkbuf_1_1__f_clk/A clkbuf_1_1__f_clk/VGND clkbuf_1_1__f_clk/VNB clkbuf_1_1__f_clk/VPB clkbuf_1_1__f_clk/VPWR clkbuf_1_1__f_clk/X sky130_fd_sc_hd__clkbuf_16
v1 clkbuf_1_1__f_clk/VGND 0 0.000
v2 clkbuf_1_1__f_clk/VNB 0 0.000
v3 clkbuf_1_1__f_clk/VPB 0 1.800
v4 clkbuf_1_1__f_clk/VPWR 0 1.800

* Load pins
x_54_ _54_/CLK _54_/D _54_/VGND _54_/VNB _54_/VPB _54_/VPWR _54_/Q sky130_fd_sc_hd__dfxtp_1
v5 _54_/D 0 0.000
v6 _54_/VGND 0 0.000
v7 _54_/VNB 0 0.000
v8 _54_/VPB 0 1.800
v9 _54_/VPWR 0 1.800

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

.subckt stage4 _55_/CLK _55_/Q _45_/A
* Gate _55_ CLK -> Q
x_55_ _55_/CLK _55_/D _55_/VGND _55_/VNB _55_/VPB _55_/VPWR _55_/Q sky130_fd_sc_hd__dfxtp_1
v1 _55_/D 0 pwl(
+0.000000e+00 1.800000e+00
+1.100000e-09 1.800000e+00
+1.134680e-09 0.000000e+00
+)
v2 _55_/VGND 0 0.000
v3 _55_/VNB 0 0.000
v4 _55_/VPB 0 1.800
v5 _55_/VPWR 0 1.800

* Load pins
x_39_ _39_/A _39_/B _39_/C _39_/D _39_/VGND _39_/VNB _39_/VPB _39_/VPWR _39_/Y sky130_fd_sc_hd__nand4_4
v6 _39_/B 0 0.000
v7 _39_/C 0 0.000
v8 _39_/D 0 0.000
v9 _39_/VGND 0 0.000
v10 _39_/VNB 0 0.000
v11 _39_/VPB 0 1.800
v12 _39_/VPWR 0 1.800

x_51_ _51_/A _51_/B _51_/C _51_/VGND _51_/VNB _51_/VPB _51_/VPWR _51_/Y sky130_fd_sc_hd__nand3_1
v13 _51_/B 0 0.000
v14 _51_/C 0 0.000
v15 _51_/VGND 0 0.000
v16 _51_/VNB 0 0.000
v17 _51_/VPB 0 1.800
v18 _51_/VPWR 0 1.800

xoutput4 output4/A output4/VGND output4/VNB output4/VPB output4/VPWR output4/X sky130_fd_sc_hd__buf_2
v19 output4/VGND 0 0.000
v20 output4/VNB 0 0.000
v21 output4/VPB 0 1.800
v22 output4/VPWR 0 1.800

* Net net4
R1 _55_/Q net4:10 2.285e+01
R2 net4:10 _51_/A 2.014e+01
R3 net4:10 net4:25 6.268e+00
R4 net4:25 _45_/A 1.025e+01
R5 net4:25 _39_/A 2.448e+01
R6 _55_/Q output4/A 3.060e+01
C1 _39_/A 0 6.433e-16
C2 _45_/A 0 1.387e-16
C3 _51_/A 0 9.820e-16
C4 _55_/Q 0 8.556e-16
C5 net4:10 0 1.379e-15
C6 net4:25 0 6.413e-16
C7 output4/A 0 1.826e-16
.ends

.subckt stage5 _45_/A _45_/X _46_/B
* Gate _45_ A -> X
x_45_ _45_/A _45_/B _45_/VGND _45_/VNB _45_/VPB _45_/VPWR _45_/X sky130_fd_sc_hd__xor2_1
v1 _45_/B 0 1.800
v2 _45_/VGND 0 0.000
v3 _45_/VNB 0 0.000
v4 _45_/VPB 0 1.800
v5 _45_/VPWR 0 1.800

* Load pins
* Net _26_
R1 _45_/X _46_/B 2.039e+01
C1 _45_/X 0 7.014e-17
C2 _46_/B 0 2.855e-16
.ends

.subckt stage6 _46_/B _46_/Y _55_/D
* Gate _46_ B -> Y
x_46_ _46_/A _46_/B _46_/VGND _46_/VNB _46_/VPB _46_/VPWR _46_/Y sky130_fd_sc_hd__nor2_1
v1 _46_/A 0 0.000
v2 _46_/VGND 0 0.000
v3 _46_/VNB 0 0.000
v4 _46_/VPB 0 1.800
v5 _46_/VPWR 0 1.800

* Load pins
* Net _00_
R1 _46_/Y _55_/D 3.135e+01
C1 _46_/Y 0 1.942e-16
C2 _55_/D 0 5.330e-16
.ends

.control
set filetype=ascii
run
wrdata /work/spice/p4.wave v(clk) v(clkbuf_0_clk/X) v(clkbuf_1_1__f_clk/X) v(_55_/CLK) v(_55_/Q) v(_45_/X) v(_46_/Y) v(_55_/D)
.endc
.end
