* Path from _389_/Q ^ to busy ^
.include "/work/spice/models.sp"
.include "p1.real.subckt"
.tran 2.650e-11 1.325e-08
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
+1.369030e-08 5.000000e+00
+)

*****************
* Stage instances
*****************

xstage1 clk clkbuf_0_clk/I stage1
xstage2 clkbuf_0_clk/I clkbuf_0_clk/Z clkbuf_2_0__f_clk/I stage2
xstage3 clkbuf_2_0__f_clk/I clkbuf_2_0__f_clk/Z _389_/CLK stage3
xstage4 _389_/CLK _389_/Q _204_/I stage4
xstage5 _204_/I _204_/Z _307_/A2 stage5
xstage6 _307_/A2 _307_/ZN _310_/I stage6
xstage7 _310_/I _310_/ZN _311_/I stage7
xstage8 _311_/I _311_/Z output10/I stage8
xstage9 output10/I output10/Z busy stage9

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

.subckt stage3 clkbuf_2_0__f_clk/I clkbuf_2_0__f_clk/Z _389_/CLK
* Gate clkbuf_2_0__f_clk I -> Z
xclkbuf_2_0__f_clk clkbuf_2_0__f_clk/I clkbuf_2_0__f_clk/Z clkbuf_2_0__f_clk/VDD clkbuf_2_0__f_clk/VNW clkbuf_2_0__f_clk/VPW clkbuf_2_0__f_clk/VSS gf180mcu_fd_sc_mcu7t5v0__clkbuf_16
v1 clkbuf_2_0__f_clk/VDD 0 5.000
v2 clkbuf_2_0__f_clk/VNW 0 5.000
v3 clkbuf_2_0__f_clk/VPW 0 0.000
v4 clkbuf_2_0__f_clk/VSS 0 0.000

* Load pins
x_368_ _368_/D _368_/CLK _368_/Q _368_/VDD _368_/VNW _368_/VPW _368_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v5 _368_/D 0 0.000
v6 _368_/VDD 0 5.000
v7 _368_/VNW 0 5.000
v8 _368_/VPW 0 0.000
v9 _368_/VSS 0 0.000

x_369_ _369_/D _369_/CLK _369_/Q _369_/VDD _369_/VNW _369_/VPW _369_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v10 _369_/D 0 0.000
v11 _369_/VDD 0 5.000
v12 _369_/VNW 0 5.000
v13 _369_/VPW 0 0.000
v14 _369_/VSS 0 0.000

x_370_ _370_/D _370_/CLK _370_/Q _370_/VDD _370_/VNW _370_/VPW _370_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v15 _370_/D 0 0.000
v16 _370_/VDD 0 5.000
v17 _370_/VNW 0 5.000
v18 _370_/VPW 0 0.000
v19 _370_/VSS 0 0.000

x_371_ _371_/D _371_/CLK _371_/Q _371_/VDD _371_/VNW _371_/VPW _371_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v20 _371_/D 0 0.000
v21 _371_/VDD 0 5.000
v22 _371_/VNW 0 5.000
v23 _371_/VPW 0 0.000
v24 _371_/VSS 0 0.000

x_372_ _372_/D _372_/CLK _372_/Q _372_/VDD _372_/VNW _372_/VPW _372_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v25 _372_/D 0 0.000
v26 _372_/VDD 0 5.000
v27 _372_/VNW 0 5.000
v28 _372_/VPW 0 0.000
v29 _372_/VSS 0 0.000

x_388_ _388_/D _388_/CLK _388_/Q _388_/VDD _388_/VNW _388_/VPW _388_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v30 _388_/D 0 0.000
v31 _388_/VDD 0 5.000
v32 _388_/VNW 0 5.000
v33 _388_/VPW 0 0.000
v34 _388_/VSS 0 0.000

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

.subckt stage4 _389_/CLK _389_/Q _204_/I
* Gate _389_ CLK -> Q
x_389_ _389_/D _389_/CLK _389_/Q _389_/VDD _389_/VNW _389_/VPW _389_/VSS gf180mcu_fd_sc_mcu7t5v0__dffq_1
v1 _389_/D 0 pwl(
+0.000000e+00 0.000000e+00
+1.100000e-09 0.000000e+00
+1.319800e-09 5.000000e+00
+)
v2 _389_/VDD 0 5.000
v3 _389_/VNW 0 5.000
v4 _389_/VPW 0 0.000
v5 _389_/VSS 0 0.000

* Load pins
x_182_ _182_/A1 _182_/A2 _182_/ZN _182_/VDD _182_/VNW _182_/VPW _182_/VSS gf180mcu_fd_sc_mcu7t5v0__nand2_1
v6 _182_/A2 0 0.000
v7 _182_/VDD 0 5.000
v8 _182_/VNW 0 5.000
v9 _182_/VPW 0 0.000
v10 _182_/VSS 0 0.000

* Net state\__lb1\__rb
R1 _389_/Q state\__lb1\__rb:8 1.179e+01
R2 state\__lb1\__rb:8 _204_/I 9.270e+00
R3 state\__lb1\__rb:8 _182_/A1 1.233e+01
C1 _182_/A1 0 1.816e-15
C2 _204_/I 0 1.339e-16
C3 _389_/Q 0 6.111e-17
C4 state\__lb1\__rb:8 0 2.396e-15
.ends

.subckt stage5 _204_/I _204_/Z _307_/A2
* Gate _204_ I -> Z
x_204_ _204_/I _204_/Z _204_/VDD _204_/VNW _204_/VPW _204_/VSS gf180mcu_fd_sc_mcu7t5v0__buf_2
v1 _204_/VDD 0 5.000
v2 _204_/VNW 0 5.000
v3 _204_/VPW 0 0.000
v4 _204_/VSS 0 0.000

* Load pins
x_215_ _215_/A1 _215_/A2 _215_/A3 _215_/B1 _215_/B2 _215_/ZN _215_/VDD _215_/VNW _215_/VPW _215_/VSS gf180mcu_fd_sc_mcu7t5v0__oai32_1
v5 _215_/A1 0 0.000
v6 _215_/A2 0 0.000
v7 _215_/A3 0 0.000
v8 _215_/B1 0 0.000
v9 _215_/VDD 0 5.000
v10 _215_/VNW 0 5.000
v11 _215_/VPW 0 0.000
v12 _215_/VSS 0 0.000

x_220_ _220_/A1 _220_/A2 _220_/Z _220_/VDD _220_/VNW _220_/VPW _220_/VSS gf180mcu_fd_sc_mcu7t5v0__or2_1
v13 _220_/A2 0 0.000
v14 _220_/VDD 0 5.000
v15 _220_/VNW 0 5.000
v16 _220_/VPW 0 0.000
v17 _220_/VSS 0 0.000

x_224_ _224_/A1 _224_/A2 _224_/Z _224_/VDD _224_/VNW _224_/VPW _224_/VSS gf180mcu_fd_sc_mcu7t5v0__or2_1
v18 _224_/A2 0 0.000
v19 _224_/VDD 0 5.000
v20 _224_/VNW 0 5.000
v21 _224_/VPW 0 0.000
v22 _224_/VSS 0 0.000

x_248_ _248_/I _248_/ZN _248_/VDD _248_/VNW _248_/VPW _248_/VSS gf180mcu_fd_sc_mcu7t5v0__clkinv_1
v23 _248_/VDD 0 5.000
v24 _248_/VNW 0 5.000
v25 _248_/VPW 0 0.000
v26 _248_/VSS 0 0.000

x_261_ _261_/A1 _261_/A2 _261_/Z _261_/VDD _261_/VNW _261_/VPW _261_/VSS gf180mcu_fd_sc_mcu7t5v0__and2_1
v27 _261_/A2 0 0.000
v28 _261_/VDD 0 5.000
v29 _261_/VNW 0 5.000
v30 _261_/VPW 0 0.000
v31 _261_/VSS 0 0.000

x_270_ _270_/I _270_/Z _270_/VDD _270_/VNW _270_/VPW _270_/VSS gf180mcu_fd_sc_mcu7t5v0__buf_1
v32 _270_/VDD 0 5.000
v33 _270_/VNW 0 5.000
v34 _270_/VPW 0 0.000
v35 _270_/VSS 0 0.000

x_280_ _280_/A1 _280_/A2 _280_/A3 _280_/ZN _280_/VDD _280_/VNW _280_/VPW _280_/VSS gf180mcu_fd_sc_mcu7t5v0__nor3_1
v36 _280_/A2 0 0.000
v37 _280_/A3 0 0.000
v38 _280_/VDD 0 5.000
v39 _280_/VNW 0 5.000
v40 _280_/VPW 0 0.000
v41 _280_/VSS 0 0.000

x_288_ _288_/A1 _288_/A2 _288_/ZN _288_/VDD _288_/VNW _288_/VPW _288_/VSS gf180mcu_fd_sc_mcu7t5v0__nor2_1
v42 _288_/A2 0 0.000
v43 _288_/VDD 0 5.000
v44 _288_/VNW 0 5.000
v45 _288_/VPW 0 0.000
v46 _288_/VSS 0 0.000

x_325_ _325_/A1 _325_/A2 _325_/Z _325_/VDD _325_/VNW _325_/VPW _325_/VSS gf180mcu_fd_sc_mcu7t5v0__xor2_1
v47 _325_/A1 0 0.000
v48 _325_/VDD 0 5.000
v49 _325_/VNW 0 5.000
v50 _325_/VPW 0 0.000
v51 _325_/VSS 0 0.000

* Net _165_
R1 _204_/Z _165_:4 4.500e+00
R2 _165_:4 _325_/A2 9.540e+00
R3 _165_:4 _165_:17 5.310e+00
R4 _165_:17 _280_/A1 1.044e+01
R5 _165_:17 _165_:30 8.100e-01
R6 _165_:30 _165_:34 7.830e+00
R7 _165_:34 _215_/B2 4.500e+00
R8 _165_:34 _165_:49 1.197e+01
R9 _165_:49 _270_/I 1.611e+01
R10 _165_:49 _165_:62 5.310e+00
R11 _165_:62 _224_/A1 1.503e+01
R12 _165_:62 _220_/A1 4.500e+00
R13 _165_:30 _165_:80 1.890e+00
R14 _165_:80 _248_/I 9.630e+00
R15 _165_:80 _165_:91 1.710e+00
R16 _165_:91 _288_/A1 1.053e+01
R17 _165_:91 _165_:102 9.900e-01
R18 _165_:102 _307_/A2 9.630e+00
R19 _165_:102 _261_/A1 1.188e+01
C1 _165_:102 0 5.703e-16
C2 _165_:17 0 6.588e-16
C3 _165_:30 0 7.621e-16
C4 _165_:34 0 2.089e-15
C5 _165_:4 0 5.190e-16
C6 _165_:49 0 6.071e-15
C7 _165_:62 0 2.140e-15
C8 _165_:80 0 1.280e-15
C9 _165_:91 0 7.832e-16
C10 _224_/A1 0 5.197e-16
C11 _248_/I 0 1.735e-16
C12 _261_/A1 0 1.236e-15
C13 _270_/I 0 3.787e-16
C14 _280_/A1 0 7.667e-16
C15 _288_/A1 0 8.604e-16
C16 _307_/A2 0 3.123e-16
C17 _325_/A2 0 1.441e-15
.ends

.subckt stage6 _307_/A2 _307_/ZN _310_/I
* Gate _307_ A2 -> ZN
x_307_ _307_/A1 _307_/A2 _307_/ZN _307_/VDD _307_/VNW _307_/VPW _307_/VSS gf180mcu_fd_sc_mcu7t5v0__nor2_4
v1 _307_/A1 0 0.000
v2 _307_/VDD 0 5.000
v3 _307_/VNW 0 5.000
v4 _307_/VPW 0 0.000
v5 _307_/VSS 0 0.000

* Load pins
x_185_ _185_/A1 _185_/A2 _185_/Z _185_/VDD _185_/VNW _185_/VPW _185_/VSS gf180mcu_fd_sc_mcu7t5v0__or2_1
v6 _185_/A1 0 0.000
v7 _185_/VDD 0 5.000
v8 _185_/VNW 0 5.000
v9 _185_/VPW 0 0.000
v10 _185_/VSS 0 0.000

x_194_ _194_/A1 _194_/A2 _194_/A3 _194_/Z _194_/VDD _194_/VNW _194_/VPW _194_/VSS gf180mcu_fd_sc_mcu7t5v0__or3_1
v11 _194_/A1 0 0.000
v12 _194_/A2 0 0.000
v13 _194_/VDD 0 5.000
v14 _194_/VNW 0 5.000
v15 _194_/VPW 0 0.000
v16 _194_/VSS 0 0.000

x_308_ _308_/I _308_/Z _308_/VDD _308_/VNW _308_/VPW _308_/VSS gf180mcu_fd_sc_mcu7t5v0__buf_2
v17 _308_/VDD 0 5.000
v18 _308_/VNW 0 5.000
v19 _308_/VPW 0 0.000
v20 _308_/VSS 0 0.000

x_341_ _341_/A1 _341_/A2 _341_/B _341_/ZN _341_/VDD _341_/VNW _341_/VPW _341_/VSS gf180mcu_fd_sc_mcu7t5v0__aoi21_2
v21 _341_/A1 0 0.000
v22 _341_/A2 0 0.000
v23 _341_/VDD 0 5.000
v24 _341_/VNW 0 5.000
v25 _341_/VPW 0 0.000
v26 _341_/VSS 0 0.000

x_351_ _351_/A1 _351_/A2 _351_/ZN _351_/VDD _351_/VNW _351_/VPW _351_/VSS gf180mcu_fd_sc_mcu7t5v0__nand2_1
v27 _351_/A1 0 0.000
v28 _351_/VDD 0 5.000
v29 _351_/VNW 0 5.000
v30 _351_/VPW 0 0.000
v31 _351_/VSS 0 0.000

* Net _051_
R1 _307_/ZN _051_:6 5.130e+00
R2 _051_:6 _051_:14 1.368e+01
R3 _051_:14 _341_/B 1.611e+01
R4 _051_:14 _310_/I 4.500e+00
R5 _051_:6 _051_:32 7.650e+00
R6 _051_:32 _351_/A2 1.935e+01
R7 _051_:32 _051_:49 5.490e+00
R8 _051_:49 _308_/I 4.770e+00
R9 _051_:49 _051_:60 5.400e+00
R10 _051_:60 _185_/A2 2.079e+01
R11 _051_:60 _194_/A3 4.500e+00
C1 _051_:14 0 1.525e-15
C2 _051_:32 0 3.490e-15
C3 _051_:49 0 2.473e-15
C4 _051_:6 0 1.383e-15
C5 _051_:60 0 1.453e-15
C6 _185_/A2 0 2.801e-15
C7 _307_/ZN 0 8.048e-17
C8 _308_/I 0 3.449e-17
C9 _341_/B 0 5.023e-16
C10 _351_/A2 0 3.659e-15
.ends

.subckt stage7 _310_/I _310_/ZN _311_/I
* Gate _310_ I -> ZN
x_310_ _310_/I _310_/ZN _310_/VDD _310_/VNW _310_/VPW _310_/VSS gf180mcu_fd_sc_mcu7t5v0__inv_2
v1 _310_/VDD 0 5.000
v2 _310_/VNW 0 5.000
v3 _310_/VPW 0 0.000
v4 _310_/VSS 0 0.000

* Load pins
x_313_ _313_/A1 _313_/A2 _313_/ZN _313_/VDD _313_/VNW _313_/VPW _313_/VSS gf180mcu_fd_sc_mcu7t5v0__nor2_2
v5 _313_/A1 0 0.000
v6 _313_/VDD 0 5.000
v7 _313_/VNW 0 5.000
v8 _313_/VPW 0 0.000
v9 _313_/VSS 0 0.000

x_359_ _359_/A1 _359_/A2 _359_/A3 _359_/ZN _359_/VDD _359_/VNW _359_/VPW _359_/VSS gf180mcu_fd_sc_mcu7t5v0__nand3_2
v10 _359_/A1 0 0.000
v11 _359_/A3 0 0.000
v12 _359_/VDD 0 5.000
v13 _359_/VNW 0 5.000
v14 _359_/VPW 0 0.000
v15 _359_/VSS 0 0.000

* Net _054_
R1 _310_/ZN _054_:6 6.750e+00
R2 _054_:6 _054_:10 1.800e+00
R3 _054_:10 _313_/A2 4.770e+00
R4 _054_:10 _359_/A2 1.557e+01
R5 _054_:6 _311_/I 4.500e+00
C1 _054_:10 0 8.721e-16
C2 _054_:6 0 6.675e-16
C3 _310_/ZN 0 2.897e-16
C4 _313_/A2 0 1.298e-16
C5 _359_/A2 0 4.441e-16
.ends

.subckt stage8 _311_/I _311_/Z output10/I
* Gate _311_ I -> Z
x_311_ _311_/I _311_/Z _311_/VDD _311_/VNW _311_/VPW _311_/VSS gf180mcu_fd_sc_mcu7t5v0__buf_3
v1 _311_/VDD 0 5.000
v2 _311_/VNW 0 5.000
v3 _311_/VPW 0 0.000
v4 _311_/VSS 0 0.000

* Load pins
x_184_ _184_/A1 _184_/A2 _184_/ZN _184_/VDD _184_/VNW _184_/VPW _184_/VSS gf180mcu_fd_sc_mcu7t5v0__nand2_1
v5 _184_/A1 0 0.000
v6 _184_/VDD 0 5.000
v7 _184_/VNW 0 5.000
v8 _184_/VPW 0 0.000
v9 _184_/VSS 0 0.000

x_196_ _196_/A1 _196_/A2 _196_/A3 _196_/A4 _196_/ZN _196_/VDD _196_/VNW _196_/VPW _196_/VSS gf180mcu_fd_sc_mcu7t5v0__nand4_1
v10 _196_/A1 0 0.000
v11 _196_/A2 0 0.000
v12 _196_/A4 0 0.000
v13 _196_/VDD 0 5.000
v14 _196_/VNW 0 5.000
v15 _196_/VPW 0 0.000
v16 _196_/VSS 0 0.000

x_198_ _198_/A1 _198_/A2 _198_/B _198_/C _198_/ZN _198_/VDD _198_/VNW _198_/VPW _198_/VSS gf180mcu_fd_sc_mcu7t5v0__aoi211_1
v17 _198_/A2 0 0.000
v18 _198_/B 0 0.000
v19 _198_/C 0 0.000
v20 _198_/VDD 0 5.000
v21 _198_/VNW 0 5.000
v22 _198_/VPW 0 0.000
v23 _198_/VSS 0 0.000

x_244_ _244_/A1 _244_/A2 _244_/ZN _244_/VDD _244_/VNW _244_/VPW _244_/VSS gf180mcu_fd_sc_mcu7t5v0__nand2_1
v24 _244_/A2 0 0.000
v25 _244_/VDD 0 5.000
v26 _244_/VNW 0 5.000
v27 _244_/VPW 0 0.000
v28 _244_/VSS 0 0.000

x_312_ _312_/A1 _312_/A2 _312_/A3 _312_/A4 _312_/ZN _312_/VDD _312_/VNW _312_/VPW _312_/VSS gf180mcu_fd_sc_mcu7t5v0__nand4_1
v29 _312_/A1 0 0.000
v30 _312_/A2 0 0.000
v31 _312_/A4 0 0.000
v32 _312_/VDD 0 5.000
v33 _312_/VNW 0 5.000
v34 _312_/VPW 0 0.000
v35 _312_/VSS 0 0.000

x_335_ _335_/A1 _335_/A2 _335_/A3 _335_/ZN _335_/VDD _335_/VNW _335_/VPW _335_/VSS gf180mcu_fd_sc_mcu7t5v0__nand3_1
v36 _335_/A1 0 0.000
v37 _335_/A2 0 0.000
v38 _335_/VDD 0 5.000
v39 _335_/VNW 0 5.000
v40 _335_/VPW 0 0.000
v41 _335_/VSS 0 0.000

x_336_ _336_/A1 _336_/A2 _336_/A3 _336_/A4 _336_/ZN _336_/VDD _336_/VNW _336_/VPW _336_/VSS gf180mcu_fd_sc_mcu7t5v0__nand4_1
v42 _336_/A1 0 0.000
v43 _336_/A2 0 0.000
v44 _336_/A4 0 0.000
v45 _336_/VDD 0 5.000
v46 _336_/VNW 0 5.000
v47 _336_/VPW 0 0.000
v48 _336_/VSS 0 0.000

x_356_ _356_/A1 _356_/A2 _356_/ZN _356_/VDD _356_/VNW _356_/VPW _356_/VSS gf180mcu_fd_sc_mcu7t5v0__nand2_1
v49 _356_/A1 0 0.000
v50 _356_/VDD 0 5.000
v51 _356_/VNW 0 5.000
v52 _356_/VPW 0 0.000
v53 _356_/VSS 0 0.000

x_357_ _357_/A1 _357_/A2 _357_/B1 _357_/B2 _357_/C _357_/ZN _357_/VDD _357_/VNW _357_/VPW _357_/VSS gf180mcu_fd_sc_mcu7t5v0__oai221_1
v54 _357_/A1 0 0.000
v55 _357_/B1 0 0.000
v56 _357_/B2 0 0.000
v57 _357_/C 0 0.000
v58 _357_/VDD 0 5.000
v59 _357_/VNW 0 5.000
v60 _357_/VPW 0 0.000
v61 _357_/VSS 0 0.000

* Net net10
R1 _311_/Z net10:6 6.570e+00
R2 net10:6 _357_/A2 5.220e+00
R3 net10:6 net10:17 4.500e+00
R4 net10:17 _356_/A2 1.062e+01
R5 net10:17 net10:32 2.340e+00
R6 net10:32 net10:34 4.500e+00
R7 net10:34 _198_/A1 4.950e+00
R8 net10:34 net10:63 2.583e+01
R9 net10:63 _244_/A1 4.500e+00
R10 net10:63 net10:76 9.810e+00
R11 net10:76 _312_/A3 1.062e+01
R12 net10:76 net10:93 8.640e+00
R13 net10:93 _196_/A3 4.500e+00
R14 net10:93 net10:102 6.390e+00
R15 net10:102 _335_/A3 1.224e+01
R16 net10:102 net10:119 6.300e-01
R17 net10:119 _336_/A3 9.270e+00
R18 net10:119 _184_/A2 1.368e+01
R19 net10:32 output10/I 2.196e+01
C1 _184_/A2 0 1.566e-15
C2 _198_/A1 0 1.326e-16
C3 _311_/Z 0 2.138e-16
C4 _312_/A3 0 6.882e-16
C5 _335_/A3 0 1.514e-15
C6 _336_/A3 0 1.474e-16
C7 _356_/A2 0 8.924e-16
C8 _357_/A2 0 1.108e-16
C9 net10:102 0 9.212e-16
C10 net10:119 0 5.225e-16
C11 net10:17 0 1.490e-16
C12 net10:32 0 2.674e-15
C13 net10:34 0 1.414e-15
C14 net10:6 0 8.893e-16
C15 net10:63 0 8.037e-15
C16 net10:76 0 1.786e-15
C17 net10:93 0 1.638e-15
C18 output10/I 0 3.891e-15
.ends

.subckt stage9 output10/I output10/Z busy
* Gate output10 I -> Z
xoutput10 output10/I output10/Z output10/VDD output10/VNW output10/VPW output10/VSS gf180mcu_fd_sc_mcu7t5v0__buf_1
v1 output10/VDD 0 5.000
v2 output10/VNW 0 5.000
v3 output10/VPW 0 0.000
v4 output10/VSS 0 0.000

* Load pins
* Net busy
R1 output10/Z busy 1.291e+01
C1 busy 0 6.055e-16
C2 output10/Z 0 5.345e-16
.ends

.control
set filetype=ascii
run
wrdata /work/spice/p1.wave v(clk) v(clkbuf_0_clk/Z) v(clkbuf_2_0__f_clk/Z) v(_389_/CLK) v(_389_/Q) v(_204_/Z) v(_307_/ZN) v(_310_/ZN) v(_311_/Z) v(output10/Z) v(busy)
.endc
.end
