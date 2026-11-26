* Path from _63_/Q v to _63_/D v
.include "/work/spice/models.sp"
.include "p4.real.subckt"
.tran 1.266e-11 6.329e-09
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
+6.695000e-09 5.000000e+00
+)

*****************
* Stage instances
*****************

xstage1 clk clkbuf_0_clk/I stage1
xstage2 clkbuf_0_clk/I clkbuf_0_clk/Z clkbuf_1_1__f_clk/I stage2
xstage3 clkbuf_1_1__f_clk/I clkbuf_1_1__f_clk/Z _63_/CLK stage3
xstage4 _63_/CLK _63_/Q _51_/B stage4
xstage5 _51_/B _51_/ZN _53_/A1 stage5
xstage6 _53_/A1 _53_/ZN _63_/D stage6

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

.subckt stage3 clkbuf_1_1__f_clk/I clkbuf_1_1__f_clk/Z _63_/CLK
* Gate clkbuf_1_1__f_clk I -> Z
xclkbuf_1_1__f_clk clkbuf_1_1__f_clk/I clkbuf_1_1__f_clk/Z clkbuf_1_1__f_clk/VDD clkbuf_1_1__f_clk/VNW clkbuf_1_1__f_clk/VPW clkbuf_1_1__f_clk/VSS gf180mcu_fd_sc_mcu7t5v0__clkbuf_16
v1 clkbuf_1_1__f_clk/VDD 0 5.000
v2 clkbuf_1_1__f_clk/VNW 0 5.000
v3 clkbuf_1_1__f_clk/VPW 0 0.000
v4 clkbuf_1_1__f_clk/VSS 0 0.000

* Load pins
x_60_ _60_/D _60_/CLK _60_/Q _60_/VDD _60_/VNW _60_/VPW _60_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v5 _60_/D 0 0.000
v6 _60_/VDD 0 5.000
v7 _60_/VNW 0 5.000
v8 _60_/VPW 0 0.000
v9 _60_/VSS 0 0.000

x_61_ _61_/D _61_/CLK _61_/Q _61_/VDD _61_/VNW _61_/VPW _61_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v10 _61_/D 0 0.000
v11 _61_/VDD 0 5.000
v12 _61_/VNW 0 5.000
v13 _61_/VPW 0 0.000
v14 _61_/VSS 0 0.000

x_62_ _62_/D _62_/CLK _62_/Q _62_/VDD _62_/VNW _62_/VPW _62_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v15 _62_/D 0 0.000
v16 _62_/VDD 0 5.000
v17 _62_/VNW 0 5.000
v18 _62_/VPW 0 0.000
v19 _62_/VSS 0 0.000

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

.subckt stage4 _63_/CLK _63_/Q _51_/B
* Gate _63_ CLK -> Q
x_63_ _63_/D _63_/CLK _63_/Q _63_/VDD _63_/VNW _63_/VPW _63_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v1 _63_/D 0 pwl(
+0.000000e+00 5.000000e+00
+1.100000e-09 5.000000e+00
+1.282800e-09 0.000000e+00
+)
v2 _63_/VDD 0 5.000
v3 _63_/VNW 0 5.000
v4 _63_/VPW 0 0.000
v5 _63_/VSS 0 0.000

* Load pins
x_52_ _52_/A1 _52_/A2 _52_/A3 _52_/Z _52_/VDD _52_/VNW _52_/VPW _52_/VSS gf180mcu_fd_sc_mcu7t5v0__or3_2
v6 _52_/A2 0 0.000
v7 _52_/A3 0 0.000
v8 _52_/VDD 0 5.000
v9 _52_/VNW 0 5.000
v10 _52_/VPW 0 0.000
v11 _52_/VSS 0 0.000

xoutput9 output9/I output9/Z output9/VDD output9/VNW output9/VPW output9/VSS gf180mcu_fd_sc_mcu7t5v0__buf_1
v12 output9/VDD 0 5.000
v13 output9/VNW 0 5.000
v14 output9/VPW 0 0.000
v15 output9/VSS 0 0.000

* Net net9
R1 _63_/Q net9:8 1.053e+01
R2 net9:8 net9:12 8.550e+00
R3 net9:12 _52_/A1 2.349e+01
R4 net9:12 _51_/B 4.500e+00
R5 net9:8 output9/I 9.630e+00
C1 _52_/A1 0 3.842e-15
C2 _63_/Q 0 1.938e-16
C3 net9:12 0 2.976e-15
C4 net9:8 0 6.016e-16
C5 output9/I 0 2.717e-16
.ends

.subckt stage5 _51_/B _51_/ZN _53_/A1
* Gate _51_ B -> ZN
x_51_ _51_/A1 _51_/A2 _51_/B _51_/ZN _51_/VDD _51_/VNW _51_/VPW _51_/VSS gf180mcu_fd_sc_mcu7t5v0__oai21_1
v1 _51_/A1 0 0.000
v2 _51_/A2 0 5.000
v3 _51_/VDD 0 5.000
v4 _51_/VNW 0 5.000
v5 _51_/VPW 0 0.000
v6 _51_/VSS 0 0.000

* Load pins
* Net _12_
R1 _51_/ZN _53_/A1 1.170e+01
C1 _51_/ZN 0 3.156e-16
C2 _53_/A1 0 6.572e-16
.ends

.subckt stage6 _53_/A1 _53_/ZN _63_/D
* Gate _53_ A1 -> ZN
x_53_ _53_/A1 _53_/A2 _53_/B _53_/ZN _53_/VDD _53_/VNW _53_/VPW _53_/VSS gf180mcu_fd_sc_mcu7t5v0__aoi21_4
v1 _53_/A2 0 5.000
v2 _53_/B 0 0.000
v3 _53_/VDD 0 5.000
v4 _53_/VNW 0 5.000
v5 _53_/VPW 0 0.000
v6 _53_/VSS 0 0.000

* Load pins
* Net _06_
R1 _53_/ZN _63_/D 1.296e+01
C1 _53_/ZN 0 3.696e-16
C2 _63_/D 0 1.528e-15
.ends

.control
set filetype=ascii
run
wrdata /work/spice/p4.wave v(clk) v(clkbuf_0_clk/Z) v(clkbuf_1_1__f_clk/Z) v(_63_/CLK) v(_63_/Q) v(_51_/ZN) v(_53_/ZN) v(_63_/D)
.endc
.end
