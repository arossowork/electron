* Path from _368_/Q v to _368_/D v
.include "/work/spice/models.sp"
.include "p4.real.subckt"
.tran 1.248e-11 6.242e-09
.temp 25


**************
* Input source
**************

v1 clk 0 pwl(
+0.000000e+00 0.000000e+00
+3.000000e-10 0.000000e+00
+5.198000e-10 5.000000e+00
+8.000000e-10 5.000000e+00
+1.019800e-09 0.000000e+00
+1.500000e-09 0.000000e+00
+1.719800e-09 5.000000e+00
+6.682000e-09 5.000000e+00
+)

*****************
* Stage instances
*****************

xstage1 clk clkbuf_0_clk/I stage1
xstage2 clkbuf_0_clk/I clkbuf_0_clk/Z clkbuf_2_0__f_clk/I stage2
xstage3 clkbuf_2_0__f_clk/I clkbuf_2_0__f_clk/Z _368_/CLK stage3
xstage4 _368_/CLK _368_/Q _269_/A2 stage4
xstage5 _269_/A2 _269_/ZN _271_/A2 stage5
xstage6 _271_/A2 _271_/ZN _368_/D stage6

***************
* Stage subckts
***************

.subckt stage1 clk clkbuf_0_clk/I
* Net clk
R1 clk clk:24 4.640e+01
R2 clk:24 clk:32 2.034e+01
R3 clk:32 clkbuf_0_clk/I 9.000e+00
C1 clk 0 3.598e-15
C2 clk:24 0 6.298e-15
C3 clk:32 0 2.855e-15
.ends

.subckt stage2 clkbuf_0_clk/I clkbuf_0_clk/Z clkbuf_2_0__f_clk/I
* Gate clkbuf_0_clk I -> Z
xclkbuf_0_clk clkbuf_0_clk/I clkbuf_0_clk/Z clkbuf_0_clk/VDD clkbuf_0_clk/VNW clkbuf_0_clk/VPW clkbuf_0_clk/VSS gf180mcu_fd_sc_mcu7t5v0__clkbuf_16
v1 clkbuf_0_clk/VDD 0 5.000
v2 clkbuf_0_clk/VNW 0 5.000
v3 clkbuf_0_clk/VPW 0 0.000
v4 clkbuf_0_clk/VSS 0 0.000

* Load pins
xclkbuf_2_1__f_clk clkbuf_2_1__f_clk/I clkbuf_2_1__f_clk/Z clkbuf_2_1__f_clk/VDD clkbuf_2_1__f_clk/VNW clkbuf_2_1__f_clk/VPW clkbuf_2_1__f_clk/VSS gf180mcu_fd_sc_mcu7t5v0__clkbuf_16
v5 clkbuf_2_1__f_clk/VDD 0 5.000
v6 clkbuf_2_1__f_clk/VNW 0 5.000
v7 clkbuf_2_1__f_clk/VPW 0 0.000
v8 clkbuf_2_1__f_clk/VSS 0 0.000

xclkbuf_2_2__f_clk clkbuf_2_2__f_clk/I clkbuf_2_2__f_clk/Z clkbuf_2_2__f_clk/VDD clkbuf_2_2__f_clk/VNW clkbuf_2_2__f_clk/VPW clkbuf_2_2__f_clk/VSS gf180mcu_fd_sc_mcu7t5v0__clkbuf_16
v9 clkbuf_2_2__f_clk/VDD 0 5.000
v10 clkbuf_2_2__f_clk/VNW 0 5.000
v11 clkbuf_2_2__f_clk/VPW 0 0.000
v12 clkbuf_2_2__f_clk/VSS 0 0.000

xclkbuf_2_3__f_clk clkbuf_2_3__f_clk/I clkbuf_2_3__f_clk/Z clkbuf_2_3__f_clk/VDD clkbuf_2_3__f_clk/VNW clkbuf_2_3__f_clk/VPW clkbuf_2_3__f_clk/VSS gf180mcu_fd_sc_mcu7t5v0__clkbuf_16
v13 clkbuf_2_3__f_clk/VDD 0 5.000
v14 clkbuf_2_3__f_clk/VNW 0 5.000
v15 clkbuf_2_3__f_clk/VPW 0 0.000
v16 clkbuf_2_3__f_clk/VSS 0 0.000

* Net clknet_0_clk
R1 clkbuf_0_clk/Z clknet_0_clk:4 4.500e+00
R2 clknet_0_clk:4 clknet_0_clk:6 2.700e-01
R3 clknet_0_clk:6 clknet_0_clk:8 6.204e-01
R4 clknet_0_clk:8 clknet_0_clk:15 8.650e+00
R5 clknet_0_clk:15 clkbuf_2_2__f_clk/I 6.300e+00
R6 clknet_0_clk:6 clknet_0_clk:32 4.500e+00
R7 clknet_0_clk:32 clknet_0_clk:37 6.390e+00
R8 clknet_0_clk:37 clknet_0_clk:43 4.950e+00
R9 clknet_0_clk:43 clkbuf_2_0__f_clk/I 4.500e+00
R10 clknet_0_clk:43 clknet_0_clk:50 6.461e-01
R11 clknet_0_clk:50 clknet_0_clk:59 1.694e+00
R12 clknet_0_clk:59 clkbuf_2_1__f_clk/I 5.310e+00
R13 clknet_0_clk:4 clknet_0_clk:70 1.115e+00
R14 clknet_0_clk:70 clknet_0_clk:79 1.103e+01
R15 clknet_0_clk:79 clkbuf_2_3__f_clk/I 9.000e+00
C1 clkbuf_2_1__f_clk/I 0 2.570e-16
C2 clkbuf_2_2__f_clk/I 0 2.658e-16
C3 clknet_0_clk:15 0 2.563e-15
C4 clknet_0_clk:32 0 7.939e-16
C5 clknet_0_clk:37 0 1.279e-15
C6 clknet_0_clk:4 0 1.678e-16
C7 clknet_0_clk:43 0 1.748e-16
C8 clknet_0_clk:50 0 3.195e-16
C9 clknet_0_clk:59 0 5.401e-16
C10 clknet_0_clk:6 0 1.542e-16
C11 clknet_0_clk:70 0 7.732e-16
C12 clknet_0_clk:79 0 1.741e-15
C13 clknet_0_clk:8 0 8.711e-16
.ends

.subckt stage3 clkbuf_2_0__f_clk/I clkbuf_2_0__f_clk/Z _368_/CLK
* Gate clkbuf_2_0__f_clk I -> Z
xclkbuf_2_0__f_clk clkbuf_2_0__f_clk/I clkbuf_2_0__f_clk/Z clkbuf_2_0__f_clk/VDD clkbuf_2_0__f_clk/VNW clkbuf_2_0__f_clk/VPW clkbuf_2_0__f_clk/VSS gf180mcu_fd_sc_mcu7t5v0__clkbuf_16
v1 clkbuf_2_0__f_clk/VDD 0 5.000
v2 clkbuf_2_0__f_clk/VNW 0 5.000
v3 clkbuf_2_0__f_clk/VPW 0 0.000
v4 clkbuf_2_0__f_clk/VSS 0 0.000

* Load pins
x_369_ _369_/D _369_/CLK _369_/Q _369_/VDD _369_/VNW _369_/VPW _369_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v5 _369_/D 0 0.000
v6 _369_/VDD 0 5.000
v7 _369_/VNW 0 5.000
v8 _369_/VPW 0 0.000
v9 _369_/VSS 0 0.000

x_370_ _370_/D _370_/CLK _370_/Q _370_/VDD _370_/VNW _370_/VPW _370_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v10 _370_/D 0 0.000
v11 _370_/VDD 0 5.000
v12 _370_/VNW 0 5.000
v13 _370_/VPW 0 0.000
v14 _370_/VSS 0 0.000

x_371_ _371_/D _371_/CLK _371_/Q _371_/VDD _371_/VNW _371_/VPW _371_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v15 _371_/D 0 0.000
v16 _371_/VDD 0 5.000
v17 _371_/VNW 0 5.000
v18 _371_/VPW 0 0.000
v19 _371_/VSS 0 0.000

x_372_ _372_/D _372_/CLK _372_/Q _372_/VDD _372_/VNW _372_/VPW _372_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v20 _372_/D 0 0.000
v21 _372_/VDD 0 5.000
v22 _372_/VNW 0 5.000
v23 _372_/VPW 0 0.000
v24 _372_/VSS 0 0.000

x_388_ _388_/D _388_/CLK _388_/Q _388_/VDD _388_/VNW _388_/VPW _388_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v25 _388_/D 0 0.000
v26 _388_/VDD 0 5.000
v27 _388_/VNW 0 5.000
v28 _388_/VPW 0 0.000
v29 _388_/VSS 0 0.000

x_389_ _389_/D _389_/CLK _389_/Q _389_/VDD _389_/VNW _389_/VPW _389_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v30 _389_/D 0 0.000
v31 _389_/VDD 0 5.000
v32 _389_/VNW 0 5.000
v33 _389_/VPW 0 0.000
v34 _389_/VSS 0 0.000

x_390_ _390_/D _390_/CLK _390_/Q _390_/VDD _390_/VNW _390_/VPW _390_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v35 _390_/D 0 0.000
v36 _390_/VDD 0 5.000
v37 _390_/VNW 0 5.000
v38 _390_/VPW 0 0.000
v39 _390_/VSS 0 0.000

* Net clknet_2_0__leaf_clk
R1 clkbuf_2_0__f_clk/Z clknet_2_0__leaf_clk:8 1.413e+01
R2 clknet_2_0__leaf_clk:8 clknet_2_0__leaf_clk:20 2.295e+01
R3 clknet_2_0__leaf_clk:20 clknet_2_0__leaf_clk:24 5.580e+00
R4 clknet_2_0__leaf_clk:24 _371_/CLK 9.540e+00
R5 clknet_2_0__leaf_clk:24 _369_/CLK 4.500e+00
R6 clknet_2_0__leaf_clk:20 _389_/CLK 4.500e+00
R7 clknet_2_0__leaf_clk:8 _390_/CLK 9.270e+00
R8 clkbuf_2_0__f_clk/Z clknet_2_0__leaf_clk:57 4.500e+00
R9 clknet_2_0__leaf_clk:57 clknet_2_0__leaf_clk:61 9.000e+00
R10 clknet_2_0__leaf_clk:61 clknet_2_0__leaf_clk:69 7.740e+00
R11 clknet_2_0__leaf_clk:69 _370_/CLK 5.850e+00
R12 clknet_2_0__leaf_clk:69 _388_/CLK 4.500e+00
R13 clknet_2_0__leaf_clk:61 _368_/CLK 4.500e+00
R14 clknet_2_0__leaf_clk:57 _372_/CLK 8.550e+00
C1 _370_/CLK 0 2.865e-16
C2 _371_/CLK 0 8.005e-16
C3 _372_/CLK 0 1.349e-15
C4 _390_/CLK 0 1.290e-16
C5 clkbuf_2_0__f_clk/Z 0 7.063e-16
C6 clknet_2_0__leaf_clk:20 0 3.606e-15
C7 clknet_2_0__leaf_clk:24 0 1.679e-15
C8 clknet_2_0__leaf_clk:57 0 1.406e-15
C9 clknet_2_0__leaf_clk:61 0 3.018e-15
C10 clknet_2_0__leaf_clk:69 0 2.363e-15
C11 clknet_2_0__leaf_clk:8 0 1.959e-15
.ends

.subckt stage4 _368_/CLK _368_/Q _269_/A2
* Gate _368_ CLK -> Q
x_368_ _368_/D _368_/CLK _368_/Q _368_/VDD _368_/VNW _368_/VPW _368_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v1 _368_/D 0 pwl(
+0.000000e+00 5.000000e+00
+1.100000e-09 5.000000e+00
+1.319800e-09 0.000000e+00
+)
v2 _368_/VDD 0 5.000
v3 _368_/VNW 0 5.000
v4 _368_/VPW 0 0.000
v5 _368_/VSS 0 0.000

* Load pins
x_261_ _261_/A1 _261_/A2 _261_/Z _261_/VDD _261_/VNW _261_/VPW _261_/VSS gf180mcu_fd_sc_mcu7t5v0__and2_1
v6 _261_/A1 0 0.000
v7 _261_/VDD 0 5.000
v8 _261_/VNW 0 5.000
v9 _261_/VPW 0 0.000
v10 _261_/VSS 0 0.000

x_266_ _266_/A1 _266_/A2 _266_/ZN _266_/VDD _266_/VNW _266_/VPW _266_/VSS gf180mcu_fd_sc_mcu7t5v0__nand2_1
v11 _266_/A1 0 0.000
v12 _266_/VDD 0 5.000
v13 _266_/VNW 0 5.000
v14 _266_/VPW 0 0.000
v15 _266_/VSS 0 0.000

* Net shreg\__lb7\__rb
R1 _368_/Q shreg\__lb7\__rb:10 1.629e+01
R2 shreg\__lb7\__rb:10 shreg\__lb7\__rb:14 1.440e+00
R3 shreg\__lb7\__rb:14 _266_/A2 4.770e+00
R4 shreg\__lb7\__rb:14 _269_/A2 1.566e+01
R5 shreg\__lb7\__rb:10 _261_/A2 6.930e+00
C1 _261_/A2 0 5.684e-16
C2 _266_/A2 0 4.949e-17
C3 _269_/A2 0 1.213e-15
C4 _368_/Q 0 3.118e-16
C5 shreg\__lb7\__rb:10 0 9.640e-16
C6 shreg\__lb7\__rb:14 0 3.848e-16
.ends

.subckt stage5 _269_/A2 _269_/ZN _271_/A2
* Gate _269_ A2 -> ZN
x_269_ _269_/A1 _269_/A2 _269_/B1 _269_/B2 _269_/ZN _269_/VDD _269_/VNW _269_/VPW _269_/VSS gf180mcu_fd_sc_mcu7t5v0__aoi22_1
v1 _269_/A1 0 5.000
v2 _269_/B1 0 0.000
v3 _269_/B2 0 0.000
v4 _269_/VDD 0 5.000
v5 _269_/VNW 0 5.000
v6 _269_/VPW 0 0.000
v7 _269_/VSS 0 0.000

* Load pins
* Net _152_
R1 _269_/ZN _271_/A2 2.205e+01
C1 _269_/ZN 0 2.772e-16
C2 _271_/A2 0 1.987e-15
.ends

.subckt stage6 _271_/A2 _271_/ZN _368_/D
* Gate _271_ A2 -> ZN
x_271_ _271_/A1 _271_/A2 _271_/B _271_/ZN _271_/VDD _271_/VNW _271_/VPW _271_/VSS gf180mcu_fd_sc_mcu7t5v0__aoi21_2
v1 _271_/A1 0 5.000
v2 _271_/B 0 0.000
v3 _271_/VDD 0 5.000
v4 _271_/VNW 0 5.000
v5 _271_/VPW 0 0.000
v6 _271_/VSS 0 0.000

* Load pins
* Net _000_
R1 _271_/ZN _368_/D 1.062e+01
C1 _271_/ZN 0 1.396e-16
C2 _368_/D 0 4.610e-16
.ends

.control
set filetype=ascii
run
wrdata /work/spice/p4.wave v(clk) v(clkbuf_0_clk/Z) v(clkbuf_2_0__f_clk/Z) v(_368_/CLK) v(_368_/Q) v(_269_/ZN) v(_271_/ZN) v(_368_/D)
.endc
.end
