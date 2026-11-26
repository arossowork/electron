* Path from _56_/Q ^ to count__lb0__rb ^
.include "/work/spice/models.sp"
.include "p1.real.subckt"
.tran 1.849e-11 9.247e-09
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
+9.612200e-09 5.000000e+00
+)

*****************
* Stage instances
*****************

xstage1 clk clkbuf_0_clk/I stage1
xstage2 clkbuf_0_clk/I clkbuf_0_clk/Z clkbuf_1_0__f_clk/I stage2
xstage3 clkbuf_1_0__f_clk/I clkbuf_1_0__f_clk/Z _56_/CLK stage3
xstage4 _56_/CLK _56_/Q output2/I stage4
xstage5 output2/I output2/Z count__lb0__rb stage5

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

.subckt stage3 clkbuf_1_0__f_clk/I clkbuf_1_0__f_clk/Z _56_/CLK
* Gate clkbuf_1_0__f_clk I -> Z
xclkbuf_1_0__f_clk clkbuf_1_0__f_clk/I clkbuf_1_0__f_clk/Z clkbuf_1_0__f_clk/VDD clkbuf_1_0__f_clk/VNW clkbuf_1_0__f_clk/VPW clkbuf_1_0__f_clk/VSS gf180mcu_fd_sc_mcu7t5v0__clkbuf_16
v1 clkbuf_1_0__f_clk/VDD 0 5.000
v2 clkbuf_1_0__f_clk/VNW 0 5.000
v3 clkbuf_1_0__f_clk/VPW 0 0.000
v4 clkbuf_1_0__f_clk/VSS 0 0.000

* Load pins
x_57_ _57_/D _57_/CLK _57_/Q _57_/VDD _57_/VNW _57_/VPW _57_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v5 _57_/D 0 0.000
v6 _57_/VDD 0 5.000
v7 _57_/VNW 0 5.000
v8 _57_/VPW 0 0.000
v9 _57_/VSS 0 0.000

x_58_ _58_/D _58_/CLK _58_/Q _58_/VDD _58_/VNW _58_/VPW _58_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v10 _58_/D 0 0.000
v11 _58_/VDD 0 5.000
v12 _58_/VNW 0 5.000
v13 _58_/VPW 0 0.000
v14 _58_/VSS 0 0.000

x_59_ _59_/D _59_/CLK _59_/Q _59_/VDD _59_/VNW _59_/VPW _59_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v15 _59_/D 0 0.000
v16 _59_/VDD 0 5.000
v17 _59_/VNW 0 5.000
v18 _59_/VPW 0 0.000
v19 _59_/VSS 0 0.000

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

.subckt stage4 _56_/CLK _56_/Q output2/I
* Gate _56_ CLK -> Q
x_56_ _56_/D _56_/CLK _56_/Q _56_/VDD _56_/VNW _56_/VPW _56_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v1 _56_/D 0 pwl(
+0.000000e+00 0.000000e+00
+1.100000e-09 0.000000e+00
+1.282800e-09 5.000000e+00
+)
v2 _56_/VDD 0 5.000
v3 _56_/VNW 0 5.000
v4 _56_/VPW 0 0.000
v5 _56_/VSS 0 0.000

* Load pins
x_29_ _29_/A1 _29_/A2 _29_/ZN _29_/VDD _29_/VNW _29_/VPW _29_/VSS gf180mcu_fd_sc_mcu7t5v0__xnor2_4
v6 _29_/A2 0 0.000
v7 _29_/VDD 0 5.000
v8 _29_/VNW 0 5.000
v9 _29_/VPW 0 0.000
v10 _29_/VSS 0 0.000

x_46_ _46_/A1 _46_/A2 _46_/ZN _46_/VDD _46_/VNW _46_/VPW _46_/VSS gf180mcu_fd_sc_mcu7t5v0__nand2_1
v11 _46_/A2 0 0.000
v12 _46_/VDD 0 5.000
v13 _46_/VNW 0 5.000
v14 _46_/VPW 0 0.000
v15 _46_/VSS 0 0.000

x_49_ _49_/A1 _49_/A2 _49_/A3 _49_/A4 _49_/ZN _49_/VDD _49_/VNW _49_/VPW _49_/VSS gf180mcu_fd_sc_mcu7t5v0__nand4_4
v16 _49_/A1 0 0.000
v17 _49_/A3 0 0.000
v18 _49_/A4 0 0.000
v19 _49_/VDD 0 5.000
v20 _49_/VNW 0 5.000
v21 _49_/VPW 0 0.000
v22 _49_/VSS 0 0.000

x_54_ _54_/A1 _54_/A2 _54_/A3 _54_/ZN _54_/VDD _54_/VNW _54_/VPW _54_/VSS gf180mcu_fd_sc_mcu7t5v0__nand3_1
v23 _54_/A1 0 0.000
v24 _54_/A3 0 0.000
v25 _54_/VDD 0 5.000
v26 _54_/VNW 0 5.000
v27 _54_/VPW 0 0.000
v28 _54_/VSS 0 0.000

* Net net2
R1 _56_/Q net2:8 7.200e+00
R2 net2:8 _49_/A2 4.500e+00
R3 net2:8 _46_/A1 9.000e+00
R4 net2:8 output2/I 1.701e+01
R5 _49_/A2 net2:38 4.500e+00
R6 net2:38 _29_/A1 7.110e+00
R7 net2:38 _54_/A2 1.494e+01
C1 _29_/A1 0 1.217e-15
C2 _46_/A1 0 8.851e-16
C3 _54_/A2 0 7.188e-16
C4 _56_/Q 0 3.606e-16
C5 net2:38 0 3.528e-16
C6 net2:8 0 1.484e-15
C7 output2/I 0 9.754e-16
.ends

.subckt stage5 output2/I output2/Z count__lb0__rb
* Gate output2 I -> Z
xoutput2 output2/I output2/Z output2/VDD output2/VNW output2/VPW output2/VSS gf180mcu_fd_sc_mcu7t5v0__buf_1
v1 output2/VDD 0 5.000
v2 output2/VNW 0 5.000
v3 output2/VPW 0 0.000
v4 output2/VSS 0 0.000

* Load pins
* Net count__lb0__rb
R1 output2/Z count__lb0__rb 1.238e+01
C1 count__lb0__rb 0 8.773e-16
C2 output2/Z 0 2.601e-16
.ends

.control
set filetype=ascii
run
wrdata /work/spice/p1.wave v(clk) v(clkbuf_0_clk/Z) v(clkbuf_1_0__f_clk/Z) v(_56_/CLK) v(_56_/Q) v(output2/Z) v(count__lb0__rb)
.endc
.end
