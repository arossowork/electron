* Path from _60_/Q ^ to count__lb4__rb ^
.include "/work/spice/models.sp"
.include "p3.real.subckt"
.tran 1.817e-11 9.086e-09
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
+9.451700e-09 5.000000e+00
+)

*****************
* Stage instances
*****************

xstage1 clk clkbuf_0_clk/I stage1
xstage2 clkbuf_0_clk/I clkbuf_0_clk/Z clkbuf_1_1__f_clk/I stage2
xstage3 clkbuf_1_1__f_clk/I clkbuf_1_1__f_clk/Z _60_/CLK stage3
xstage4 _60_/CLK _60_/Q output6/I stage4
xstage5 output6/I output6/Z count__lb4__rb stage5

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

.subckt stage2 clkbuf_0_clk/I clkbuf_0_clk/Z clkbuf_1_1__f_clk/I
* Gate clkbuf_0_clk I -> Z
xclkbuf_0_clk clkbuf_0_clk/I clkbuf_0_clk/Z clkbuf_0_clk/VDD clkbuf_0_clk/VNW clkbuf_0_clk/VPW clkbuf_0_clk/VSS gf180mcu_fd_sc_mcu7t5v0__clkbuf_16
v1 clkbuf_0_clk/VDD 0 5.000
v2 clkbuf_0_clk/VNW 0 5.000
v3 clkbuf_0_clk/VPW 0 0.000
v4 clkbuf_0_clk/VSS 0 0.000

* Load pins
xclkbuf_1_0__f_clk clkbuf_1_0__f_clk/I clkbuf_1_0__f_clk/Z clkbuf_1_0__f_clk/VDD clkbuf_1_0__f_clk/VNW clkbuf_1_0__f_clk/VPW clkbuf_1_0__f_clk/VSS gf180mcu_fd_sc_mcu7t5v0__clkbuf_16
v5 clkbuf_1_0__f_clk/VDD 0 5.000
v6 clkbuf_1_0__f_clk/VNW 0 5.000
v7 clkbuf_1_0__f_clk/VPW 0 0.000
v8 clkbuf_1_0__f_clk/VSS 0 0.000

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

.subckt stage3 clkbuf_1_1__f_clk/I clkbuf_1_1__f_clk/Z _60_/CLK
* Gate clkbuf_1_1__f_clk I -> Z
xclkbuf_1_1__f_clk clkbuf_1_1__f_clk/I clkbuf_1_1__f_clk/Z clkbuf_1_1__f_clk/VDD clkbuf_1_1__f_clk/VNW clkbuf_1_1__f_clk/VPW clkbuf_1_1__f_clk/VSS gf180mcu_fd_sc_mcu7t5v0__clkbuf_16
v1 clkbuf_1_1__f_clk/VDD 0 5.000
v2 clkbuf_1_1__f_clk/VNW 0 5.000
v3 clkbuf_1_1__f_clk/VPW 0 0.000
v4 clkbuf_1_1__f_clk/VSS 0 0.000

* Load pins
x_61_ _61_/D _61_/CLK _61_/Q _61_/VDD _61_/VNW _61_/VPW _61_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v5 _61_/D 0 0.000
v6 _61_/VDD 0 5.000
v7 _61_/VNW 0 5.000
v8 _61_/VPW 0 0.000
v9 _61_/VSS 0 0.000

x_62_ _62_/D _62_/CLK _62_/Q _62_/VDD _62_/VNW _62_/VPW _62_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v10 _62_/D 0 0.000
v11 _62_/VDD 0 5.000
v12 _62_/VNW 0 5.000
v13 _62_/VPW 0 0.000
v14 _62_/VSS 0 0.000

x_63_ _63_/D _63_/CLK _63_/Q _63_/VDD _63_/VNW _63_/VPW _63_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v15 _63_/D 0 0.000
v16 _63_/VDD 0 5.000
v17 _63_/VNW 0 5.000
v18 _63_/VPW 0 0.000
v19 _63_/VSS 0 0.000

* Net clknet_1_1__leaf_clk
R1 clkbuf_1_1__f_clk/Z clknet_1_1__leaf_clk:6 5.850e+00
R2 clknet_1_1__leaf_clk:6 clknet_1_1__leaf_clk:12 1.287e+01
R3 clknet_1_1__leaf_clk:12 _61_/CLK 4.770e+00
R4 clknet_1_1__leaf_clk:12 _60_/CLK 1.584e+01
R5 clknet_1_1__leaf_clk:6 clknet_1_1__leaf_clk:34 1.170e+00
R6 clknet_1_1__leaf_clk:34 _63_/CLK 4.950e+00
R7 clknet_1_1__leaf_clk:34 _62_/CLK 1.710e+01
C1 _60_/CLK 0 8.656e-16
C2 _61_/CLK 0 1.741e-16
C3 _62_/CLK 0 6.908e-16
C4 _63_/CLK 0 6.083e-17
C5 clkbuf_1_1__f_clk/Z 0 1.060e-16
C6 clknet_1_1__leaf_clk:12 0 2.000e-15
C7 clknet_1_1__leaf_clk:34 0 8.651e-16
C8 clknet_1_1__leaf_clk:6 0 1.203e-15
.ends

.subckt stage4 _60_/CLK _60_/Q output6/I
* Gate _60_ CLK -> Q
x_60_ _60_/D _60_/CLK _60_/Q _60_/VDD _60_/VNW _60_/VPW _60_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v1 _60_/D 0 pwl(
+0.000000e+00 0.000000e+00
+1.100000e-09 0.000000e+00
+1.282800e-09 5.000000e+00
+)
v2 _60_/VDD 0 5.000
v3 _60_/VNW 0 5.000
v4 _60_/VPW 0 0.000
v5 _60_/VSS 0 0.000

* Load pins
x_31_ _31_/A1 _31_/A2 _31_/ZN _31_/VDD _31_/VNW _31_/VPW _31_/VSS gf180mcu_fd_sc_mcu7t5v0__nand2_1
v6 _31_/A1 0 0.000
v7 _31_/VDD 0 5.000
v8 _31_/VNW 0 5.000
v9 _31_/VPW 0 0.000
v10 _31_/VSS 0 0.000

x_35_ _35_/A1 _35_/A2 _35_/A3 _35_/ZN _35_/VDD _35_/VNW _35_/VPW _35_/VSS gf180mcu_fd_sc_mcu7t5v0__nand3_1
v11 _35_/A1 0 0.000
v12 _35_/A3 0 0.000
v13 _35_/VDD 0 5.000
v14 _35_/VNW 0 5.000
v15 _35_/VPW 0 0.000
v16 _35_/VSS 0 0.000

x_43_ _43_/A1 _43_/A2 _43_/B _43_/ZN _43_/VDD _43_/VNW _43_/VPW _43_/VSS gf180mcu_fd_sc_mcu7t5v0__oai21_1
v17 _43_/A1 0 0.000
v18 _43_/A2 0 0.000
v19 _43_/VDD 0 5.000
v20 _43_/VNW 0 5.000
v21 _43_/VPW 0 0.000
v22 _43_/VSS 0 0.000

x_44_ _44_/A1 _44_/A2 _44_/A3 _44_/Z _44_/VDD _44_/VNW _44_/VPW _44_/VSS gf180mcu_fd_sc_mcu7t5v0__or3_2
v23 _44_/A1 0 0.000
v24 _44_/A3 0 0.000
v25 _44_/VDD 0 5.000
v26 _44_/VNW 0 5.000
v27 _44_/VPW 0 0.000
v28 _44_/VSS 0 0.000

x_50_ _50_/A1 _50_/A2 _50_/A3 _50_/A4 _50_/ZN _50_/VDD _50_/VNW _50_/VPW _50_/VSS gf180mcu_fd_sc_mcu7t5v0__nand4_1
v29 _50_/A1 0 0.000
v30 _50_/A3 0 0.000
v31 _50_/A4 0 0.000
v32 _50_/VDD 0 5.000
v33 _50_/VNW 0 5.000
v34 _50_/VPW 0 0.000
v35 _50_/VSS 0 0.000

* Net net6
R1 _60_/Q net6:4 4.500e+00
R2 net6:4 output6/I 5.940e+00
R3 net6:4 net6:21 1.035e+01
R4 net6:21 net6:29 2.880e+00
R5 net6:29 _31_/A2 9.270e+00
R6 net6:29 net6:40 1.170e+00
R7 net6:40 _35_/A2 1.026e+01
R8 net6:40 _50_/A2 1.395e+01
R9 net6:21 net6:66 4.500e+00
R10 net6:66 _43_/B 6.750e+00
R11 net6:66 _44_/A2 4.950e+00
C1 _31_/A2 0 6.239e-17
C2 _35_/A2 0 6.079e-16
C3 _43_/B 0 1.155e-15
C4 _44_/A2 0 2.914e-16
C5 _50_/A2 0 2.804e-15
C6 net6:21 0 3.147e-15
C7 net6:29 0 1.039e-15
C8 net6:4 0 6.756e-16
C9 net6:40 0 8.508e-16
C10 net6:66 0 1.681e-16
C11 output6/I 0 2.664e-16
.ends

.subckt stage5 output6/I output6/Z count__lb4__rb
* Gate output6 I -> Z
xoutput6 output6/I output6/Z output6/VDD output6/VNW output6/VPW output6/VSS gf180mcu_fd_sc_mcu7t5v0__buf_1
v1 output6/VDD 0 5.000
v2 output6/VNW 0 5.000
v3 output6/VPW 0 0.000
v4 output6/VSS 0 0.000

* Load pins
* Net count__lb4__rb
R1 output6/Z count__lb4__rb 1.561e+01
C1 count__lb4__rb 0 1.693e-15
C2 output6/Z 0 6.771e-16
.ends

.control
set filetype=ascii
run
wrdata /work/spice/p3.wave v(clk) v(clkbuf_0_clk/Z) v(clkbuf_1_1__f_clk/Z) v(_60_/CLK) v(_60_/Q) v(output6/Z) v(count__lb4__rb)
.endc
.end
