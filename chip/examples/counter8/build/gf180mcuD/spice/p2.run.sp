* Path from _59_/Q ^ to count__lb3__rb ^
.include "/work/spice/models.sp"
.include "p2.real.subckt"
.tran 1.827e-11 9.136e-09
.temp 25


**************
* Input source
**************

v1 clk 0 pwl(
+0.000000e+00 0.000000e+00
+3.000000e-10 0.000000e+00
+4.828000e-10 5.000000e+00
+8.000000e-10 5.000000e+00
+9.828000e-10 0.000000e+00
+1.500000e-09 0.000000e+00
+1.682800e-09 5.000000e+00
+9.501500e-09 5.000000e+00
+)

*****************
* Stage instances
*****************

xstage1 clk clkbuf_0_clk/I stage1
xstage2 clkbuf_0_clk/I clkbuf_0_clk/Z clkbuf_1_0__f_clk/I stage2
xstage3 clkbuf_1_0__f_clk/I clkbuf_1_0__f_clk/Z _59_/CLK stage3
xstage4 _59_/CLK _59_/Q output5/I stage4
xstage5 output5/I output5/Z count__lb3__rb stage5

***************
* Stage subckts
***************

.subckt stage1 clk clkbuf_0_clk/I
* Net clk
R1 clk clk:14 1.841e+01
R2 clk:14 clkbuf_0_clk/I 4.860e+00
C1 clk 0 1.885e-15
C2 clk:14 0 3.284e-15
C3 clkbuf_0_clk/I 0 7.514e-17
.ends

.subckt stage2 clkbuf_0_clk/I clkbuf_0_clk/Z clkbuf_1_0__f_clk/I
* Gate clkbuf_0_clk I -> Z
xclkbuf_0_clk clkbuf_0_clk/I clkbuf_0_clk/Z clkbuf_0_clk/VDD clkbuf_0_clk/VNW clkbuf_0_clk/VPW clkbuf_0_clk/VSS gf180mcu_fd_sc_mcu7t5v0__clkbuf_16
v1 clkbuf_0_clk/VDD 0 5.000
v2 clkbuf_0_clk/VNW 0 5.000
v3 clkbuf_0_clk/VPW 0 0.000
v4 clkbuf_0_clk/VSS 0 0.000

* Load pins
xclkbuf_1_1__f_clk clkbuf_1_1__f_clk/I clkbuf_1_1__f_clk/Z clkbuf_1_1__f_clk/VDD clkbuf_1_1__f_clk/VNW clkbuf_1_1__f_clk/VPW clkbuf_1_1__f_clk/VSS gf180mcu_fd_sc_mcu7t5v0__clkbuf_16
v5 clkbuf_1_1__f_clk/VDD 0 5.000
v6 clkbuf_1_1__f_clk/VNW 0 5.000
v7 clkbuf_1_1__f_clk/VPW 0 0.000
v8 clkbuf_1_1__f_clk/VSS 0 0.000

* Net clknet_0_clk
R1 clkbuf_0_clk/Z clknet_0_clk:6 4.680e+00
R2 clknet_0_clk:6 clknet_0_clk:13 2.227e+00
R3 clknet_0_clk:13 clkbuf_1_1__f_clk/I 5.153e+00
R4 clkbuf_0_clk/Z clknet_0_clk:29 5.310e+00
R5 clknet_0_clk:29 clknet_0_clk:34 3.597e+00
R6 clknet_0_clk:34 clkbuf_1_0__f_clk/I 5.223e+00
C1 clkbuf_0_clk/Z 0 1.297e-16
C2 clkbuf_1_0__f_clk/I 0 2.689e-16
C3 clkbuf_1_1__f_clk/I 0 1.560e-16
C4 clknet_0_clk:13 0 5.276e-16
C5 clknet_0_clk:29 0 5.486e-16
C6 clknet_0_clk:34 0 9.096e-16
C7 clknet_0_clk:6 0 2.853e-16
.ends

.subckt stage3 clkbuf_1_0__f_clk/I clkbuf_1_0__f_clk/Z _59_/CLK
* Gate clkbuf_1_0__f_clk I -> Z
xclkbuf_1_0__f_clk clkbuf_1_0__f_clk/I clkbuf_1_0__f_clk/Z clkbuf_1_0__f_clk/VDD clkbuf_1_0__f_clk/VNW clkbuf_1_0__f_clk/VPW clkbuf_1_0__f_clk/VSS gf180mcu_fd_sc_mcu7t5v0__clkbuf_16
v1 clkbuf_1_0__f_clk/VDD 0 5.000
v2 clkbuf_1_0__f_clk/VNW 0 5.000
v3 clkbuf_1_0__f_clk/VPW 0 0.000
v4 clkbuf_1_0__f_clk/VSS 0 0.000

* Load pins
x_56_ _56_/D _56_/CLK _56_/Q _56_/VDD _56_/VNW _56_/VPW _56_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v5 _56_/D 0 0.000
v6 _56_/VDD 0 5.000
v7 _56_/VNW 0 5.000
v8 _56_/VPW 0 0.000
v9 _56_/VSS 0 0.000

x_57_ _57_/D _57_/CLK _57_/Q _57_/VDD _57_/VNW _57_/VPW _57_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v10 _57_/D 0 0.000
v11 _57_/VDD 0 5.000
v12 _57_/VNW 0 5.000
v13 _57_/VPW 0 0.000
v14 _57_/VSS 0 0.000

x_58_ _58_/D _58_/CLK _58_/Q _58_/VDD _58_/VNW _58_/VPW _58_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v15 _58_/D 0 0.000
v16 _58_/VDD 0 5.000
v17 _58_/VNW 0 5.000
v18 _58_/VPW 0 0.000
v19 _58_/VSS 0 0.000

* Net clknet_1_0__leaf_clk
R1 clkbuf_1_0__f_clk/Z clknet_1_0__leaf_clk:6 5.310e+00
R2 clknet_1_0__leaf_clk:6 _58_/CLK 1.782e+01
R3 clknet_1_0__leaf_clk:6 _59_/CLK 5.670e+00
R4 clkbuf_1_0__f_clk/Z _56_/CLK 1.269e+01
R5 clkbuf_1_0__f_clk/Z _57_/CLK 1.143e+01
C1 _56_/CLK 0 1.418e-15
C2 _57_/CLK 0 5.848e-16
C3 _58_/CLK 0 9.956e-16
C4 _59_/CLK 0 2.282e-16
C5 clkbuf_1_0__f_clk/Z 0 7.310e-16
C6 clknet_1_0__leaf_clk:6 0 9.873e-16
.ends

.subckt stage4 _59_/CLK _59_/Q output5/I
* Gate _59_ CLK -> Q
x_59_ _59_/D _59_/CLK _59_/Q _59_/VDD _59_/VNW _59_/VPW _59_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v1 _59_/D 0 pwl(
+0.000000e+00 0.000000e+00
+1.100000e-09 0.000000e+00
+1.282800e-09 5.000000e+00
+)
v2 _59_/VDD 0 5.000
v3 _59_/VNW 0 5.000
v4 _59_/VPW 0 0.000
v5 _59_/VSS 0 0.000

* Load pins
x_31_ _31_/A1 _31_/A2 _31_/ZN _31_/VDD _31_/VNW _31_/VPW _31_/VSS gf180mcu_fd_sc_mcu7t5v0__nand2_1
v6 _31_/A2 0 0.000
v7 _31_/VDD 0 5.000
v8 _31_/VNW 0 5.000
v9 _31_/VPW 0 0.000
v10 _31_/VSS 0 0.000

x_35_ _35_/A1 _35_/A2 _35_/A3 _35_/ZN _35_/VDD _35_/VNW _35_/VPW _35_/VSS gf180mcu_fd_sc_mcu7t5v0__nand3_1
v11 _35_/A2 0 0.000
v12 _35_/A3 0 0.000
v13 _35_/VDD 0 5.000
v14 _35_/VNW 0 5.000
v15 _35_/VPW 0 0.000
v16 _35_/VSS 0 0.000

x_39_ _39_/A1 _39_/A2 _39_/Z _39_/VDD _39_/VNW _39_/VPW _39_/VSS gf180mcu_fd_sc_mcu7t5v0__xor2_2
v17 _39_/A2 0 0.000
v18 _39_/VDD 0 5.000
v19 _39_/VNW 0 5.000
v20 _39_/VPW 0 0.000
v21 _39_/VSS 0 0.000

x_42_ _42_/I _42_/ZN _42_/VDD _42_/VNW _42_/VPW _42_/VSS gf180mcu_fd_sc_mcu7t5v0__clkinv_1
v22 _42_/VDD 0 5.000
v23 _42_/VNW 0 5.000
v24 _42_/VPW 0 0.000
v25 _42_/VSS 0 0.000

x_50_ _50_/A1 _50_/A2 _50_/A3 _50_/A4 _50_/ZN _50_/VDD _50_/VNW _50_/VPW _50_/VSS gf180mcu_fd_sc_mcu7t5v0__nand4_1
v26 _50_/A2 0 0.000
v27 _50_/A3 0 0.000
v28 _50_/A4 0 0.000
v29 _50_/VDD 0 5.000
v30 _50_/VNW 0 5.000
v31 _50_/VPW 0 0.000
v32 _50_/VSS 0 0.000

* Net net5
R1 _59_/Q net5:6 8.910e+00
R2 net5:6 _39_/A1 1.674e+01
R3 net5:6 net5:21 2.070e+00
R4 net5:21 net5:25 5.490e+00
R5 net5:25 _42_/I 9.000e+00
R6 net5:25 net5:34 3.150e+00
R7 net5:34 _31_/A1 9.000e+00
R8 net5:34 net5:45 5.670e+00
R9 net5:45 _35_/A1 5.310e+00
R10 net5:45 _50_/A1 8.550e+00
R11 net5:21 output5/I 6.030e+00
C1 _35_/A1 0 5.638e-16
C2 _39_/A1 0 8.298e-16
C3 _50_/A1 0 1.638e-15
C4 _59_/Q 0 6.659e-16
C5 net5:21 0 7.483e-16
C6 net5:25 0 9.270e-16
C7 net5:34 0 2.141e-15
C8 net5:45 0 9.293e-16
C9 net5:6 0 1.202e-15
C10 output5/I 0 7.740e-16
.ends

.subckt stage5 output5/I output5/Z count__lb3__rb
* Gate output5 I -> Z
xoutput5 output5/I output5/Z output5/VDD output5/VNW output5/VPW output5/VSS gf180mcu_fd_sc_mcu7t5v0__buf_1
v1 output5/VDD 0 5.000
v2 output5/VNW 0 5.000
v3 output5/VPW 0 0.000
v4 output5/VSS 0 0.000

* Load pins
* Net count__lb3__rb
R1 output5/Z count__lb3__rb 1.345e+01
C1 count__lb3__rb 0 1.710e-15
C2 output5/Z 0 2.473e-16
.ends

.control
set filetype=ascii
run
wrdata /work/spice/p2.wave v(clk) v(clkbuf_0_clk/Z) v(clkbuf_1_0__f_clk/Z) v(_59_/CLK) v(_59_/Q) v(output5/Z) v(count__lb3__rb)
.endc
.end
