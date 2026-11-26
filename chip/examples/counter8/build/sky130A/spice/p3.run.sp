* Path from _58_/Q ^ to count__lb4__rb ^
.include "/work/spice/models.sp"
.include "p3.real.subckt"
.tran 8.558e-12 4.279e-09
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
+4.348560e-09 1.800000e+00
+)

*****************
* Stage instances
*****************

xstage1 clk clkbuf_0_clk/A stage1
xstage2 clkbuf_0_clk/A clkbuf_0_clk/X clkbuf_1_0__f_clk/A stage2
xstage3 clkbuf_1_0__f_clk/A clkbuf_1_0__f_clk/X _58_/CLK stage3
xstage4 _58_/CLK _58_/Q output7/A stage4
xstage5 output7/A output7/X count__lb4__rb stage5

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

.subckt stage2 clkbuf_0_clk/A clkbuf_0_clk/X clkbuf_1_0__f_clk/A
* Gate clkbuf_0_clk A -> X
xclkbuf_0_clk clkbuf_0_clk/A clkbuf_0_clk/VGND clkbuf_0_clk/VNB clkbuf_0_clk/VPB clkbuf_0_clk/VPWR clkbuf_0_clk/X sky130_fd_sc_hd__clkbuf_16
v1 clkbuf_0_clk/VGND 0 0.000
v2 clkbuf_0_clk/VNB 0 0.000
v3 clkbuf_0_clk/VPB 0 1.800
v4 clkbuf_0_clk/VPWR 0 1.800

* Load pins
xclkbuf_1_1__f_clk clkbuf_1_1__f_clk/A clkbuf_1_1__f_clk/VGND clkbuf_1_1__f_clk/VNB clkbuf_1_1__f_clk/VPB clkbuf_1_1__f_clk/VPWR clkbuf_1_1__f_clk/X sky130_fd_sc_hd__clkbuf_16
v5 clkbuf_1_1__f_clk/VGND 0 0.000
v6 clkbuf_1_1__f_clk/VNB 0 0.000
v7 clkbuf_1_1__f_clk/VPB 0 1.800
v8 clkbuf_1_1__f_clk/VPWR 0 1.800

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

.subckt stage3 clkbuf_1_0__f_clk/A clkbuf_1_0__f_clk/X _58_/CLK
* Gate clkbuf_1_0__f_clk A -> X
xclkbuf_1_0__f_clk clkbuf_1_0__f_clk/A clkbuf_1_0__f_clk/VGND clkbuf_1_0__f_clk/VNB clkbuf_1_0__f_clk/VPB clkbuf_1_0__f_clk/VPWR clkbuf_1_0__f_clk/X sky130_fd_sc_hd__clkbuf_16
v1 clkbuf_1_0__f_clk/VGND 0 0.000
v2 clkbuf_1_0__f_clk/VNB 0 0.000
v3 clkbuf_1_0__f_clk/VPB 0 1.800
v4 clkbuf_1_0__f_clk/VPWR 0 1.800

* Load pins
x_57_ _57_/CLK _57_/D _57_/VGND _57_/VNB _57_/VPB _57_/VPWR _57_/Q sky130_fd_sc_hd__dfxtp_1
v5 _57_/D 0 0.000
v6 _57_/VGND 0 0.000
v7 _57_/VNB 0 0.000
v8 _57_/VPB 0 1.800
v9 _57_/VPWR 0 1.800

x_59_ _59_/CLK _59_/D _59_/VGND _59_/VNB _59_/VPB _59_/VPWR _59_/Q sky130_fd_sc_hd__dfxtp_1
v10 _59_/D 0 0.000
v11 _59_/VGND 0 0.000
v12 _59_/VNB 0 0.000
v13 _59_/VPB 0 1.800
v14 _59_/VPWR 0 1.800

x_60_ _60_/CLK _60_/D _60_/VGND _60_/VNB _60_/VPB _60_/VPWR _60_/Q sky130_fd_sc_hd__dfxtp_1
v15 _60_/D 0 0.000
v16 _60_/VGND 0 0.000
v17 _60_/VNB 0 0.000
v18 _60_/VPB 0 1.800
v19 _60_/VPWR 0 1.800

* Net clknet_1_0__leaf_clk
R1 clkbuf_1_0__f_clk/X clknet_1_0__leaf_clk:12 2.273e+01
R2 clknet_1_0__leaf_clk:12 _59_/CLK 1.068e+01
R3 clknet_1_0__leaf_clk:12 clknet_1_0__leaf_clk:31 1.752e+01
R4 clknet_1_0__leaf_clk:31 _60_/CLK 1.031e+01
R5 clknet_1_0__leaf_clk:31 clknet_1_0__leaf_clk:52 1.403e+01
R6 clknet_1_0__leaf_clk:52 _58_/CLK 2.107e+01
R7 clknet_1_0__leaf_clk:52 _57_/CLK 1.380e+01
C1 _58_/CLK 0 6.888e-16
C2 _59_/CLK 0 9.716e-17
C3 _60_/CLK 0 8.409e-17
C4 clkbuf_1_0__f_clk/X 0 2.494e-16
C5 clknet_1_0__leaf_clk:12 0 1.213e-15
C6 clknet_1_0__leaf_clk:31 0 1.956e-15
C7 clknet_1_0__leaf_clk:52 0 1.517e-15
.ends

.subckt stage4 _58_/CLK _58_/Q output7/A
* Gate _58_ CLK -> Q
x_58_ _58_/CLK _58_/D _58_/VGND _58_/VNB _58_/VPB _58_/VPWR _58_/Q sky130_fd_sc_hd__dfxtp_1
v1 _58_/D 0 pwl(
+0.000000e+00 0.000000e+00
+1.100000e-09 0.000000e+00
+1.134680e-09 1.800000e+00
+)
v2 _58_/VGND 0 0.000
v3 _58_/VNB 0 0.000
v4 _58_/VPB 0 1.800
v5 _58_/VPWR 0 1.800

* Load pins
x_29_ _29_/A _29_/B _29_/VGND _29_/VNB _29_/VPB _29_/VPWR _29_/Y sky130_fd_sc_hd__nand2_1
v6 _29_/A 0 0.000
v7 _29_/VGND 0 0.000
v8 _29_/VNB 0 0.000
v9 _29_/VPB 0 1.800
v10 _29_/VPWR 0 1.800

x_33_ _33_/A _33_/B _33_/C _33_/VGND _33_/VNB _33_/VPB _33_/VPWR _33_/Y sky130_fd_sc_hd__nand3_1
v11 _33_/A 0 0.000
v12 _33_/C 0 0.000
v13 _33_/VGND 0 0.000
v14 _33_/VNB 0 0.000
v15 _33_/VPB 0 1.800
v16 _33_/VPWR 0 1.800

x_42_ _42_/A _42_/B _42_/C _42_/VGND _42_/VNB _42_/VPB _42_/VPWR _42_/X sky130_fd_sc_hd__or3_1
v17 _42_/A 0 0.000
v18 _42_/C 0 0.000
v19 _42_/VGND 0 0.000
v20 _42_/VNB 0 0.000
v21 _42_/VPB 0 1.800
v22 _42_/VPWR 0 1.800

x_47_ _47_/A _47_/B _47_/C _47_/D _47_/VGND _47_/VNB _47_/VPB _47_/VPWR _47_/Y sky130_fd_sc_hd__nand4_1
v23 _47_/A 0 0.000
v24 _47_/C 0 0.000
v25 _47_/D 0 0.000
v26 _47_/VGND 0 0.000
v27 _47_/VNB 0 0.000
v28 _47_/VPB 0 1.800
v29 _47_/VPWR 0 1.800

xhold14 hold14/A hold14/VGND hold14/VNB hold14/VPB hold14/VPWR hold14/X sky130_fd_sc_hd__dlygate4sd3_1
v30 hold14/VGND 0 0.000
v31 hold14/VNB 0 0.000
v32 hold14/VPB 0 1.800
v33 hold14/VPWR 0 1.800

* Net net7
R1 _58_/Q net7:4 9.300e+00
R2 net7:4 net7:10 8.304e+00
R3 net7:10 hold14/A 1.380e+01
R4 net7:10 net7:19 1.036e+00
R5 net7:19 net7:21 4.500e+00
R6 net7:21 net7:23 1.768e+00
R7 net7:23 output7/A 2.284e+01
R8 net7:23 _42_/B 9.300e+00
R9 net7:21 _29_/B 1.700e+01
R10 net7:19 _33_/B 2.028e+01
R11 net7:4 _47_/B 2.428e+01
C1 _29_/B 0 9.658e-16
C2 _33_/B 0 5.841e-16
C3 _47_/B 0 7.751e-16
C4 net7:10 0 5.248e-16
C5 net7:19 0 4.880e-16
C6 net7:21 0 6.605e-16
C7 net7:23 0 4.803e-16
C8 net7:4 0 5.154e-16
C9 output7/A 0 4.704e-16
.ends

.subckt stage5 output7/A output7/X count__lb4__rb
* Gate output7 A -> X
xoutput7 output7/A output7/VGND output7/VNB output7/VPB output7/VPWR output7/X sky130_fd_sc_hd__buf_2
v1 output7/VGND 0 0.000
v2 output7/VNB 0 0.000
v3 output7/VPB 0 1.800
v4 output7/VPWR 0 1.800

* Load pins
* Net count__lb4__rb
R1 output7/X count__lb4__rb 2.507e+01
C1 count__lb4__rb 0 5.130e-16
C2 output7/X 0 5.130e-16
.ends

.control
set filetype=ascii
run
wrdata /work/spice/p3.wave v(clk) v(clkbuf_0_clk/X) v(clkbuf_1_0__f_clk/X) v(_58_/CLK) v(_58_/Q) v(output7/X) v(count__lb4__rb)
.endc
.end
